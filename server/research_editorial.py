# -*- coding: utf-8 -*-
"""3-Stage Magazine-Grade Editorial Synthesis Engine for Deep Research (v3).

Stage 1 (`synthesize_executive_brief`):
  - Balances evidence sampling across ALL active L1 modules.
  - Locks `canonical_facts` (single source of truth for conflicting numbers & verdicts)
    and produces a mutually exclusive `chapter_plan` so NO event is repeated 3-6 times
    and unrelated domains are NEVER mashed into the same chapter.

Stage 2 (`synthesize_report_chapters`):
  - Writes 1 focused chapter per LLM call with `<= 10` concise T1/T2 evidences (`<= 180` chars)
    so 35B-class models NEVER hit JSON truncation.
  - Feeds `canonical_facts` + other chapters' forbidden-repeat boundaries into every call.
  - Enforces plain Chinese journalism (gloss foreign acronyms on first use, 4-part narrative arc,
    short 2-4 sentence paragraphs, NO bullet parroting).

Stage 3 (`_run_editor_qa_pass`):
  - Fast Chief Editor QA pass auditing headline vs body consistency, canonical-fact
    violations in chapter leads/pull-quotes, truncated fragments, and jargon leaks.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Callable


def _safe_num_val(v: Any) -> float | int | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        if math.isnan(v) or math.isinf(v):
            return None
        return int(v) if isinstance(v, int) or (float(v).is_integer() and abs(v) < 1e9) else round(float(v), 3)
    s = str(v).strip().replace(",", "").replace("¥", "").replace("$", "").replace("%", "")
    if not s:
        return None
    try:
        n = float(s)
        if math.isnan(n) or math.isinf(n):
            return None
        return int(n) if n.is_integer() and abs(n) < 1e9 else round(n, 3)
    except Exception:
        return None


_MIXED_UNIT_PAT = re.compile(r"独立单位|不同单位|各指标|混合单位|多量纲", re.I)
_LABEL_UNIT_RE = re.compile(r"[（(]\s*([\$￥¥%]|USD|RMB|CNY|万元|亿元|元|美元|倍|小时|时|天|周|月|年|人|点|次|x|X|GB|TB|ms|s|K|M|B)\s*[）)]")


def _norm_unit_tok(tok: str) -> str:
    t = str(tok or "").strip()
    if t in ("$", "美元", "USD"):
        return "USD"
    if t in ("￥", "¥", "元", "RMB", "CNY"):
        return "CNY"
    if t in ("时", "小时"):
        return "HR"
    if t in ("倍", "x", "X"):
        return "MULT"
    return t.upper()


def _sanitize_chart_spec(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or raw.get("chart_type") or "bar").strip().lower()
    if kind not in ("line", "bar"):
        kind = "bar"
    title = str(raw.get("title") or "").strip()[:100]
    unit = str(raw.get("unit") or "").strip()[:24]
    labels = [str(x)[:32] for x in (raw.get("labels") or []) if x is not None][:24]
    if not title or len(labels) < 2:
        return None
    # Reject explicit mixed-unit labels or subtitles
    if _MIXED_UNIT_PAT.search(unit):
        return None
    lbl_units = {_norm_unit_tok(u) for lbl in labels for u in _LABEL_UNIT_RE.findall(lbl)}
    if len(lbl_units) >= 2:
        return None
    clean_series = []
    for s in (raw.get("series") or [])[:4]:
        if not isinstance(s, dict):
            continue
        vals = [_safe_num_val(v) for v in (s.get("values") or [])[:len(labels)]]
        while len(vals) < len(labels):
            vals.append(None)
        if sum(1 for x in vals if x is not None) < 2:
            continue
        clean_series.append({
            "name": str(s.get("name") or f"系列{len(clean_series)+1}")[:32],
            "values": vals,
        })
    if not clean_series:
        return None
    # Reject bar charts where extreme dynamic range crushes smaller bars to zero (>250x)
    if kind == "bar":
        pos = [abs(float(v)) for s in clean_series for v in s["values"] if v is not None and v != 0]
        if len(pos) >= 3 and (max(pos) / max(min(pos), 1e-12)) > 250.0:
            return None
    return {
        "kind": kind,
        "title": title,
        "subtitle": str(raw.get("subtitle") or "")[:140],
        "unit": unit[:16],
        "labels": labels,
        "series": clean_series,
    }


def _strip_think_tags(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.S | re.I)
    if "<think>" in s.lower():
        s = re.sub(r"<think>.*$", "", s, flags=re.S | re.I)
    return s.strip()


def _escape_control_chars_in_strings(blob: str) -> str:
    """Replace raw CR/LF/TAB only inside JSON string literals."""
    out: list[str] = []
    in_str = False
    esc = False
    for ch in blob:
        if esc:
            out.append(ch)
            esc = False
            continue
        if ch == "\\":
            out.append(ch)
            if in_str:
                esc = True
            continue
        if ch == '"':
            in_str = not in_str
            out.append(ch)
            continue
        if in_str and ch == "\n":
            out.append("\\n")
        elif in_str and ch == "\r":
            out.append("\\r")
        elif in_str and ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    return "".join(out)


def _extract_json_fallback(text: str) -> dict[str, Any] | None:
    s = _strip_think_tags(text)
    if not s:
        return None
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s).strip()
    for cand in (s, _escape_control_chars_in_strings(s)):
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
            if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
                return obj[0]
        except Exception:
            pass
    i = s.find("{")
    j = s.rfind("}")
    if i != -1 and j > i:
        blob = s[i:j + 1]
        esc_blob = _escape_control_chars_in_strings(blob)
        for attempt_txt in (
            blob,
            re.sub(r",\s*([}\]])", r"\1", blob),
            esc_blob,
            re.sub(r",\s*([}\]])", r"\1", esc_blob),
        ):
            try:
                obj = json.loads(attempt_txt)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
    return None


def _decode_json_str_fragment(raw: str) -> str:
    try:
        return json.loads('"' + raw + '"')
    except Exception:
        return raw.replace('\\"', '"').replace("\\n", "\n").replace("\\t", " ").strip()


def _paragraph_looks_truncated(p: str) -> bool:
    """Detect mid-sentence cutoffs like 'Amazon官方将Rufus定义为' or '通过规模直谈拿到'."""
    s = str(p or "").strip()
    if len(s) < 8:
        return True
    # Strip trailing citation tags like [E1] before checking sentence punctuation
    s_core = re.sub(r"(?:\s*\[E\d+\])+$", "", s).strip()
    if not s_core:
        return True
    if s_core[-1] not in "。！？.!?）)」』”’]%…；：:":
        return True
    if re.search(r"(?:定义为|建立在|拿到|仍被|包括|通过|导致|在于|属于)$", s_core):
        return True
    return False


def _extract_json_str_list_after(seg: str, key: str = "paragraphs") -> list[str]:
    """Scan a JSON string array after `"key": [` respecting unescaped quotes inside Chinese prose."""
    m = re.search(rf'"{re.escape(key)}"\s*:\s*\[', seg)
    if not m:
        return []
    pos = m.end()
    n = len(seg)
    items: list[str] = []
    while pos < n:
        while pos < n and seg[pos] in " \t\r\n,":
            pos += 1
        if pos >= n or seg[pos] == "]":
            break
        if seg[pos] != '"':
            break
        pos += 1
        buf: list[str] = []
        closed = False
        while pos < n:
            ch = seg[pos]
            if ch == "\\" and pos + 1 < n:
                buf.append(ch)
                buf.append(seg[pos + 1])
                pos += 2
                continue
            if ch == '"':
                # Only treat quote as closing the JSON element when followed by whitespace + ',' or ']' or EOF
                look = pos + 1
                while look < n and seg[look] in " \t\r\n":
                    look += 1
                if look >= n or seg[look] in ",]":
                    closed = True
                    pos += 1
                    break
                # Inner unescaped quote inside prose — preserve it safely
                buf.append('\\"')
                pos += 1
                continue
            buf.append(ch)
            pos += 1
        raw_s = "".join(buf)
        val = _decode_json_str_fragment(raw_s).strip()
        if len(val) >= 12 and not val.startswith(("{", "[")):
            items.append(val[:480])
        if not closed:
            break
    return items


def _rescue_chapter_from_prose(raw_text: str, cluster: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Recover a clean, LLM-authored chapter from malformed/truncated JSON or plain Markdown prose."""
    cleaned = _strip_think_tags(raw_text)
    cleaned = re.sub(r"^```(?:json|markdown|md)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    if len(cleaned) < 80:
        return None

    default_title = ""
    default_kicker = "专题解读"
    if isinstance(cluster, dict):
        default_kicker = str(cluster.get("kicker") or "专题解读").strip()[:40]
        default_title = str(cluster.get("title") or "").strip()
        if not default_title and cluster.get("dirs"):
            default_title = _trim_to_boundary(
                "；".join(_strip_module_prefix(str(d.get("title") or d.get("id") or "")) for d in cluster["dirs"][:2]),
                52,
            )

    # Case 1: Half-truncated JSON containing readable title/lead/heading/paragraphs values
    if cleaned.lstrip().startswith("{") and ('"paragraphs"' in cleaned or '"subsections"' in cleaned or '"lead"' in cleaned):
        m_title = re.search(r'"title"\s*:\s*"((?:\\.|[^"\\]){2,140})"', cleaned)
        m_kicker = re.search(r'"kicker"\s*:\s*"((?:\\.|[^"\\]){1,40})"', cleaned)
        m_lead = re.search(r'"lead"\s*:\s*"((?:\\.|[^"\\]){8,520})"', cleaned)
        m_pq = re.search(r'"pull_quote"\s*:\s*"((?:\\.|[^"\\]){6,300})"', cleaned)
        title = _decode_json_str_fragment(m_title.group(1)).strip() if m_title else default_title
        kicker = _decode_json_str_fragment(m_kicker.group(1)).strip() if m_kicker else default_kicker
        lead = _decode_json_str_fragment(m_lead.group(1)).strip() if m_lead else ""
        pull_quote = _decode_json_str_fragment(m_pq.group(1)).strip() if m_pq else ""

        subs: list[dict[str, Any]] = []
        head_matches = list(re.finditer(r'"heading"\s*:\s*"((?:\\.|[^"\\]){2,120})"', cleaned))
        for idx, hm in enumerate(head_matches[:4]):
            heading = _decode_json_str_fragment(hm.group(1)).strip()
            end_pos = head_matches[idx + 1].start() if idx + 1 < len(head_matches) else len(cleaned)
            seg = cleaned[hm.end():end_pos]
            paras = _extract_json_str_list_after(seg, "paragraphs")
            if heading or paras:
                subs.append({"heading": heading or "核心观察", "paragraphs": paras[:4], "bullets": []})
        if not subs:
            paras = _extract_json_str_list_after(cleaned, "paragraphs")
            if paras:
                subs.append({"heading": "核心观察", "paragraphs": paras[:4], "bullets": []})
        total_prose = len(lead) + sum(len(p) for s in subs for p in s["paragraphs"])
        # Reject half-cut JSON rescues so caller falls through to Plain-Markdown Rescue Call
        all_paras = [p for s in subs for p in s["paragraphs"]]
        if not all_paras or any(_paragraph_looks_truncated(p) or len(p) < 20 for p in all_paras):
            return None
        if subs and total_prose >= 80:
            return _sanitize_chapter({
                "kicker": kicker or default_kicker,
                "title": title or default_title or "专题深度解析",
                "lead": lead,
                "subsections": subs,
                "pull_quote": pull_quote,
            }, llm_authored=True)
        return None

    # Case 2: Plain Markdown / structured prose (# Title, > Lead, ## Heading, paragraphs)
    title = default_title
    kicker = default_kicker
    lead_lines: list[str] = []
    pull_quote = ""
    subs_md: list[dict[str, Any]] = []
    cur_sub: dict[str, Any] | None = None
    cur_para: list[str] = []

    def _flush_para() -> None:
        nonlocal cur_para, cur_sub
        if not cur_para:
            return
        txt = " ".join(x.strip() for x in cur_para if x.strip()).strip()
        cur_para = []
        if not txt or re.fullmatch(r"[\{\}\[\],:;\s]+", txt):
            return
        if cur_sub is None:
            if not lead_lines and len(txt) <= 220 and not subs_md:
                lead_lines.append(txt)
                return
            cur_sub = {"heading": "核心观察", "paragraphs": [], "bullets": []}
        cur_sub["paragraphs"].extend(_split_paragraphs(txt, max_paras=4))

    for raw_ln in cleaned.splitlines():
        ln = raw_ln.strip()
        if not ln:
            _flush_para()
            continue
        if ln.startswith("### ") or ln.startswith("## "):
            _flush_para()
            if cur_sub and (cur_sub["paragraphs"] or cur_sub["bullets"]):
                subs_md.append(cur_sub)
            h_txt = re.sub(r"^#{2,3}\s+", "", ln).strip()
            h_txt = re.sub(r"^\*\*|\*\*$", "", h_txt).strip()[:80]
            cur_sub = {"heading": h_txt or "核心观察", "paragraphs": [], "bullets": []}
            continue
        if ln.startswith("# "):
            _flush_para()
            t_cand = re.sub(r"^#\s+", "", ln).strip()
            if t_cand:
                title = t_cand[:100]
            continue
        if ln.startswith("> "):
            _flush_para()
            q_txt = re.sub(r"^>\s*", "", ln).strip()
            if q_txt:
                if not lead_lines and not subs_md and cur_sub is None:
                    lead_lines.append(q_txt[:380])
                elif not pull_quote:
                    pull_quote = q_txt[:240]
            continue
        if re.match(r"^[-*•]\s+", ln):
            _flush_para()
            b_txt = re.sub(r"^[-*•]\s+", "", ln).strip()
            if b_txt:
                if cur_sub is None:
                    cur_sub = {"heading": "要点梳理", "paragraphs": [], "bullets": []}
                cur_sub["bullets"].append(b_txt[:280])
            continue
        if re.match(r"^金句[:：]\s*", ln):
            _flush_para()
            pull_quote = re.sub(r"^金句[:：]\s*", "", ln).strip()[:240]
            continue
        cur_para.append(ln)
    _flush_para()
    if cur_sub and (cur_sub["paragraphs"] or cur_sub["bullets"]):
        subs_md.append(cur_sub)

    # Keep bullets only on subsections that have no paragraphs (avoid repetition)
    for s in subs_md:
        if s["paragraphs"]:
            s["bullets"] = []
        else:
            s["bullets"] = s["bullets"][:6]
        s["paragraphs"] = s["paragraphs"][:4]

    lead = " ".join(lead_lines)[:420].strip()
    total_prose = len(lead) + sum(len(p) for s in subs_md for p in s["paragraphs"]) + sum(len(b) for s in subs_md for b in s["bullets"])
    if not subs_md and lead and len(lead) >= 80:
        subs_md = [{"heading": "核心观察", "paragraphs": _split_paragraphs(lead, max_paras=3), "bullets": []}]
        lead = subs_md[0]["paragraphs"][0][:220]
    if subs_md and total_prose >= 80:
        return _sanitize_chapter({
            "kicker": kicker,
            "title": title or default_title or "专题深度解析",
            "lead": lead,
            "subsections": subs_md[:4],
            "pull_quote": pull_quote,
        }, llm_authored=True)
    return None


def _trim_to_boundary(text: str, max_len: int = 180) -> str:
    """Trim cleanly on sentence/punctuation boundary without cutting words or leaving open brackets."""
    s = str(text or "").strip()
    if not s:
        return ""
    if len(s) <= max_len:
        out = s
        for op, cl in (("（", "）"), ("(", ")"), ("【", "】"), ("「", "」"), ("『", "』")):
            if out.count(op) > out.count(cl):
                idx_op = out.rfind(op)
                if idx_op > 6:
                    out = out[:idx_op].rstrip("、，, ；;—-:：")
        return out
    cut = s[:max_len]
    out = ""
    for sep in ("。", "！", "？", "；", ".", "!", "?", "，", " "):
        idx = cut.rfind(sep)
        if idx >= int(max_len * 0.45):
            out = cut[:idx + (1 if sep in "。！？.!?" else 0)].strip()
            break
    if not out:
        out = cut.rstrip("（(【[「『—-、，, ")
    # Strip any trailing unclosed parenthetical or quote fragment
    out = re.sub(r"[（(\[【「『][^）)\]】」』]*$", "", out).rstrip("、，, ；;—-:：")
    for op, cl in (("（", "）"), ("(", ")"), ("【", "】"), ("「", "」"), ("『", "』")):
        if out.count(op) > out.count(cl):
            idx_op = out.rfind(op)
            if idx_op > 6:
                out = out[:idx_op].rstrip("、，, ；;—-:：")
    return out + ("" if not out or out.endswith(("。", "！", "？", ".", "!", "?", "…")) else "…")


def clean_thesis_text(text: Any) -> str:
    """Remove internal scratchpad markers and trim trailing hard-cut fragments cleanly."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = re.sub(r"【[^】]*(?:红队第|本波第|第\s*\d+\s*轮红队|红队修正|终审补强|二次实读坐实)[^】]*】", "", s)
    s = re.sub(r"[（(][^）)]*(?:红队第\s*\d+\s*轮|本波\s*[A-Za-z0-9/]+\s*闭合|第\s*\d+\s*轮\s*\+\s*本波)[^）)]*[）)]", "", s)
    s = re.sub(r"——但需[一二三四五六七八九十\d]+重修正[:：]?", "：", s)
    s = re.sub(r"但需[一二三四五六七八九十\d]+重修正[:：]?", "核心边界如下：", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    # If text looks hard-truncated (long, missing terminal punctuation), trim to last clean sentence
    if len(s) > 140 and not s.endswith(("。", "！", "？", ".", "!", "?", "）", ")", "」", "』", "%", "…")):
        last_stop = max(s.rfind("。"), s.rfind("；"), s.rfind("！"), s.rfind("？"))
        if last_stop >= 80:
            s = s[:last_stop].strip()
            if not s.endswith(("。", "！", "？")):
                s += "。"
    return s


def _strip_module_prefix(title: str) -> str:
    s = str(title or "").strip()
    s = re.sub(r"^M\d+(?:-L\d+[a-z]?)?\s*[:：\-]?\s*", "", s, flags=re.I)
    return s.strip()


def _dir_root_map(dirs: list[dict[str, Any]]) -> dict[str, str]:
    by_id = {str(d.get("id") or ""): d for d in dirs if d.get("id")}
    cache: dict[str, str] = {}

    def _root(did: str) -> str:
        if did in cache:
            return cache[did]
        seen = set()
        cur = did
        while cur and cur in by_id and cur not in seen:
            seen.add(cur)
            pid = str(by_id[cur].get("parent_id") or "").strip()
            if pid and pid in by_id:
                cur = pid
            else:
                break
        cache[did] = cur or did
        return cache[did]

    for did in by_id:
        _root(did)
    return cache


def group_evidence_by_l1(brain: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Return active L1 directions and dict mapping root L1 id -> sorted evidence list."""
    dirs = brain.get("directions") or []
    evs = brain.get("evidence") or []
    rmap = _dir_root_map(dirs)
    l1_dirs = [
        d for d in dirs
        if not str(d.get("parent_id") or "").strip() and int(d.get("depth") or 1) < 2 and d.get("status") != "pruned"
    ]
    if not l1_dirs:
        l1_dirs = [d for d in dirs if d.get("status") != "pruned"]
    l1_ids = {str(d.get("id") or "") for d in l1_dirs}
    tier_rank = {"T1": 0, "T2": 1, "T3": 2}
    grouped: dict[str, list[dict[str, Any]]] = {str(d.get("id") or ""): [] for d in l1_dirs}
    other: list[dict[str, Any]] = []
    for e in evs:
        did = str(e.get("direction_id") or "").strip()
        root = rmap.get(did, did)
        if root in l1_ids:
            grouped[root].append(e)
        else:
            other.append(e)
    for k in grouped:
        grouped[k].sort(key=lambda x: (tier_rank.get(str(x.get("tier") or "T3"), 2), 0 if x.get("provenance_verified", True) else 1))
    if other:
        grouped["_other"] = sorted(other, key=lambda x: tier_rank.get(str(x.get("tier") or "T3"), 2))
    l1_dirs.sort(key=lambda x: (-len(grouped.get(str(x.get("id") or ""), [])), -float(x.get("uct_score") or 0), str(x.get("id") or "")))
    return l1_dirs, grouped


def _balanced_evidence_sample(brain: dict[str, Any], max_total: int = 42) -> list[dict[str, Any]]:
    l1_dirs, grouped = group_evidence_by_l1(brain)
    if not grouped:
        return (brain.get("evidence") or [])[:max_total]
    picked: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    keys = [str(d.get("id") or "") for d in l1_dirs if grouped.get(str(d.get("id") or ""))]
    if grouped.get("_other"):
        keys.append("_other")
    if not keys:
        return (brain.get("evidence") or [])[:max_total]
    idx = 0
    while len(picked) < max_total:
        progressed = False
        for k in keys:
            bucket = grouped.get(k) or []
            if idx < len(bucket):
                ev = bucket[idx]
                eid = str(ev.get("id") or "")
                if eid not in seen_ids:
                    seen_ids.add(eid)
                    picked.append(ev)
                    progressed = True
                    if len(picked) >= max_total:
                        break
        if not progressed:
            break
        idx += 1
    return picked


def _split_paragraphs(raw: Any, max_paras: int = 4) -> list[str]:
    if isinstance(raw, list):
        out = [str(x).strip()[:480] for x in raw if str(x).strip()]
        return out[:max_paras]
    txt = str(raw or "").strip()
    if not txt:
        return []
    parts = [p.strip() for p in re.split(r"\n{2,}", txt) if p.strip()]
    if len(parts) == 1 and len(parts[0]) > 220:
        sents = re.split(r"(?<=[。！？])", parts[0])
        cur = ""
        chunked: list[str] = []
        for s in sents:
            if not s:
                continue
            if cur and len(cur) + len(s) > 170:
                chunked.append(cur.strip())
                cur = s
            else:
                cur += s
        if cur.strip():
            chunked.append(cur.strip())
        if len(chunked) > 1:
            parts = chunked
    return [p[:480] for p in parts[:max_paras]]


def _fallback_executive_brief(brain: dict[str, Any]) -> dict[str, Any]:
    goal = str(brain.get("goal") or "深度调研报告").strip()
    hyps = brain.get("hypotheses") or []
    evs = brain.get("evidence") or []
    t1_n = sum(1 for e in evs if e.get("tier") == "T1")
    sup = [h for h in hyps if h.get("status") == "supported"]
    cond = [h for h in hyps if h.get("status") == "conditional"]
    cont = [h for h in hyps if h.get("status") in ("contested", "refuted")]
    first_line = next((ln.strip().lstrip("# ").strip() for ln in goal.splitlines() if ln.strip()), goal)
    headline = _trim_to_boundary(first_line, 44)

    paras = [f"本次调研共核实 {len(evs)} 条资料来源（其中一手实证 {t1_n} 条）并检验了 {len(hyps)} 项核心判断。"]
    if sup:
        paras.append(f"获得充分支撑的判断：{sup[0].get('id')}（可信度 {int(sup[0].get('confidence') or 0)}%）。")
    if cond:
        paras.append(f"共有 {len(cond)} 项判断判定为附条件成立，落地前需逐项核对限定边界与前提条件。")
    if cont:
        paras.append(f"另有 {len(cont)} 项判断尚存争议或已被证伪，建议暂勿直接作为决策前提。")

    key_findings = []
    for h in (sup + cond + cont)[:4]:
        stmt = clean_thesis_text(h.get("statement") or "")
        st_lbl = {"supported": "已支撑", "conditional": "附条件成立", "contested": "存在争议", "refuted": "已证伪"}.get(str(h.get("status") or ""), "待核验")
        key_findings.append({
            "tag": str(h.get("direction_id") or h.get("id") or "核心发现"),
            "title": f"{h.get('id')} · {st_lbl}（{int(h.get('confidence') or 0)}%）",
            "detail": _trim_to_boundary(stmt, 200),
        })

    steps = []
    for h in (sup + cond)[:3]:
        crux = str(h.get("crux") or "").strip()
        stmt = _trim_to_boundary(clean_thesis_text(h.get("statement") or ""), 85)
        steps.append(f"围绕 {h.get('id')} 开展实测验证：{crux[:90] if crux else stmt}")
    if not steps:
        steps = ["优先复核一手实证来源并补充关键定量压测。"]

    pitfalls = []
    for h in (cont + cond):
        for rb in (h.get("risk_boundaries") or [])[:2]:
            pitfalls.append({
                "title": f"{h.get('id')} 适用边界预警",
                "why": _trim_to_boundary(str(rb), 240),
                "fix": "落地前以实际业务数据做小范围验证后再推广。",
            })
            if len(pitfalls) >= 3:
                break
        if len(pitfalls) >= 3:
            break

    return {
        "headline": headline,
        "executive_summary": "\n\n".join(paras),
        "executive_paragraphs": paras,
        "canonical_facts": [],
        "chapter_plan": [],
        "key_findings": key_findings,
        "recommendation": {
            "title": "推荐决策与分步验证路径",
            "summary": "优先依据已获充分支撑的结论推进，同时为附条件成立的判断保留口径与成本核对预案。",
            "steps": steps,
        },
        "decision_matrix": {"title": "", "columns": [], "rows": []},
        "pitfalls": pitfalls[:4],
        "charts": [],
        "chapters": [],
        "strategic_playbook": _fallback_strategic_playbook(brain, None),
        "_source": "fallback",
    }


def synthesize_executive_brief(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    extract_json_fn: Callable[[str], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Stage 1: balanced brief + canonical_facts + exclusive chapter_plan + matrix + charts."""
    fallback = _fallback_executive_brief(brain)
    if not callable(llm_call_fn):
        fallback["chapters"] = _fallback_chapters(brain)
        brain["executive_brief"] = fallback
        return fallback

    extract_fn = extract_json_fn or _extract_json_fallback
    goal = str(brain.get("goal") or "").strip()
    hyps = brain.get("hypotheses") or []
    evs = brain.get("evidence") or []
    calcs = brain.get("calc_logs") or []
    l1_dirs, grouped = group_evidence_by_l1(brain)
    picked_evs = _balanced_evidence_sample(brain, max_total=40)

    lines = [f"研究目标：{goal[:1200]}"]
    try:
        import research_profiles as _rp
        _prof = _rp.match_profile(goal, str(brain.get("profile_id") or ""))
        lines.append("\n" + _rp.format_profile_guidance(_prof))
    except Exception:
        pass
    lines.append("\n### 活跃一级议题清单（供编排互不重叠的 chapter_plan）")
    for d in l1_dirs[:14]:
        did = str(d.get("id") or "")
        n_ev = len(grouped.get(did) or [])
        lines.append(f"- {did}（{n_ev}条证据）：{_strip_module_prefix(str(d.get('title') or ''))[:80]}")

    lines.append("\n### 核心判断与最终核验结论")
    for h in hyps[:12]:
        rbs = "；".join(str(x)[:140] for x in (h.get("risk_boundaries") or [])[:2])
        lines.append(
            f"- [{h.get('id')}|{h.get('direction_id') or '-'}] 状态={h.get('status')} 可信度={int(h.get('confidence') or 0)}% "
            f"核心判断={clean_thesis_text(h.get('statement') or '')[:260]}"
            + (f" | 边界={rbs}" if rbs else "")
        )

    lines.append(f"\n### 跨议题均衡抽样证据（共选 {len(picked_evs)} / {len(evs)} 条）")
    for e in picked_evs:
        lines.append(f"- [{e.get('id')}|{e.get('direction_id') or '-'}|{e.get('tier')}] {str(e.get('claim') or '')[:200]}")

    if calcs:
        lines.append("\n### 定量验算记录（必须同时看 result 和 stdout；最终修正版为全篇唯一权威口径！）")
        for idx_c, c in enumerate(calcs[-6:]):
            is_last = (idx_c == len(calcs[-6:]) - 1)
            tag_c = "【最终权威定量口径（最新一轮修正版：大标题、30秒拍板卡、对比表、章节正文与方案必须 100% 与此口径一致，严禁混用更早版本旧数字！）】" if is_last else "【历史迭代参考（若与最终版冲突，一律以最终版为准）】"
            res_txt = ""
            if c.get("result") is not None:
                try:
                    res_txt = json.dumps(c.get("result"), ensure_ascii=False)[:620 if is_last else 360]
                except Exception:
                    res_txt = str(c.get("result"))[:620 if is_last else 360]
            out_txt = str(c.get("stdout") or "").strip()[:380 if is_last else 220]
            lines.append(
                f"- {tag_c} {str(c.get('label') or '验算')[:70]}\n"
                + (f"  result: {res_txt}\n" if res_txt else "")
                + (f"  stdout: {out_txt}\n" if out_txt else "")
            )

    sys_msg = (
        "你是面向企业管理者与非技术读者的顶级商业研究总编。请基于材料输出一份**高密度、零重复、前后 100% 一致**的**总编简报 JSON**。\n"
        "核心铁律（MECE 单次归位 · Zero-Repetition）：\n"
        "1. **大标题必须与最终权威定量口径 100% 同向**（绝不能标题写『高53%』而最新算账表写『低15%』！）。\n"
        "2. **canonical_facts（全篇统一事实红线）**：列出 3~6 条唯一采用的口径，明确指出哪些有争议/被证伪的数据或旧版算账禁止在后文引用！\n"
        "3. **chapter_plan（严禁复读的独占分工）**：规划 4~5 章。**每个核心案例/公司/研究（如 Midjourney、Klarna、Ford、Uber、胖东来）只能分配给唯一 1 个章节的 `exclusive_cases`，严禁跨章反复讲同一个案例！**\n"
        "4. **电报式极简压缩**：\n"
        "   - `executive_summary` 最多 1~2 句（≤120 字），不要写长段落复读；\n"
        "   - `key_findings` 最多 4 条，每条 `detail` ≤65 字（一句话 + 一个硬数字）；\n"
        "   - `pitfalls` 最多 3 条，每条 `why` ≤75 字、`fix` ≤55 字（短促对比，禁止写小作文）。\n"
        "5. **全人话写作**：首次出现英文缩写附中文说明。禁止出现 UCT、MCTS、T1/T2、红队第N轮、本波次、研究大脑、销项、deep_dive 等内部术语。\n"
        "6. **charts 输出 3~5 张单一物理单位/量纲的高密度图表**（严禁把美元/百分比/倍数/小时混画在同一根 Y 轴！不同量纲的指标放表格/预警卡）。禁止把不相关的假设 H1/H2/H3 串成折线图。\n"
        "7. 严禁编造未出现在证据中的数字、日期或引用 ID！严格只输出一个合法 JSON 对象：\n"
        '{"headline":"42字内锋利且与正文同向的总结论",'
        '"executive_summary":["1-2句总纲（≤120字）"],'
        '"canonical_facts":["【口径名】唯一采用事实；禁止把某不可靠数字当正面事实引用"],'
        '"chapter_plan":[{"kicker":"2-6字板块名","title":"结论型章标题","focus":"本章独占主题边界（其他章勿重复）","exclusive_cases":["唯一归属本章的核心案例"],"dir_ids":["D1","D5"]}],'
        '"key_findings":[{"tag":"主题标签","title":"一句话结论","detail":"≤65字：硬数字+核心结论[E#]"}],'
        '"recommendation":{"title":"推荐方案标题","summary":"≤60字推荐理由","steps":["步骤1","步骤2","步骤3"]},'
        '"decision_matrix":{"title":"核心对比矩阵","columns":["维度","方案A","方案B"],"rows":[["行1","值A","值B"]]},'
        '"pitfalls":[{"title":"误区标题","why":"≤75字：原因与证据[E#]","fix":"≤55字：规避动作"}],'
        '"charts":[{"kind":"bar|line","title":"图标题","subtitle":"口径","unit":"单位","labels":["A","B"],"series":[{"name":"系列1","values":[10,20]}]}]}'
    )
    msgs = [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n".join(lines)[:18000]},
    ]
    parsed = None
    last_raw = ""
    for attempt in range(2):
        try:
            call_msgs = msgs if attempt == 0 else msgs + [
                {"role": "assistant", "content": last_raw[:400] or "（未返回有效 JSON）"},
                {"role": "user", "content": "请严格只输出一个合法 JSON 对象，不要附加解释或 markdown。"},
            ]
            resp = llm_call_fn(call_msgs, False)
            last_raw = str(((resp or {}).get("message") or {}).get("content") or "").strip()
            obj = extract_fn(last_raw) or _extract_json_fallback(last_raw)
            if isinstance(obj, dict) and (obj.get("headline") or obj.get("executive_summary")):
                parsed = obj
                break
        except Exception:
            break

    if not parsed:
        fallback["chapters"] = _fallback_chapters(brain)
        brain["executive_brief"] = fallback
        return fallback

    exec_paras = _split_paragraphs(parsed.get("executive_summary") or fallback["executive_summary"], max_paras=4) or fallback["executive_paragraphs"]
    canonical_facts = [str(x).strip()[:240] for x in (parsed.get("canonical_facts") or []) if str(x).strip()][:8]
    chapter_plan = []
    for cp in (parsed.get("chapter_plan") or [])[:6]:
        if isinstance(cp, dict) and cp.get("title"):
            chapter_plan.append({
                "kicker": str(cp.get("kicker") or "专题解读").strip()[:28],
                "title": str(cp.get("title") or "").strip()[:90],
                "focus": str(cp.get("focus") or "").strip()[:200],
                "exclusive_cases": [str(x).strip()[:40] for x in (cp.get("exclusive_cases") or []) if str(x).strip()][:8],
                "dir_ids": [str(x).strip() for x in (cp.get("dir_ids") or []) if str(x).strip()][:8],
            })

    key_findings = []
    for kf in (parsed.get("key_findings") or [])[:6]:
        if isinstance(kf, dict) and (kf.get("title") or kf.get("detail")):
            key_findings.append({
                "tag": str(kf.get("tag") or "核心发现").strip()[:28],
                "title": str(kf.get("title") or "").strip()[:90],
                "detail": str(kf.get("detail") or "").strip()[:360],
            })

    rec_raw = parsed.get("recommendation") if isinstance(parsed.get("recommendation"), dict) else {}
    rec_steps = [str(x).strip()[:240] for x in (rec_raw.get("steps") or []) if str(x).strip()][:8]
    rec = {
        "title": str(rec_raw.get("title") or fallback["recommendation"]["title"]).strip()[:100],
        "summary": str(rec_raw.get("summary") or fallback["recommendation"]["summary"]).strip()[:600],
        "steps": rec_steps or fallback["recommendation"]["steps"],
    }

    dm_raw = parsed.get("decision_matrix") if isinstance(parsed.get("decision_matrix"), dict) else {}
    dm_cols = [str(x).strip()[:48] for x in (dm_raw.get("columns") or []) if x is not None][:8]
    dm_rows = []
    if len(dm_cols) >= 2:
        for r in (dm_raw.get("rows") or [])[:16]:
            if isinstance(r, list) and r:
                dm_rows.append([str(c)[:160] for c in r[:len(dm_cols)]])

    pitfalls = []
    for pf in (parsed.get("pitfalls") or [])[:6]:
        if isinstance(pf, dict) and (pf.get("title") or pf.get("why")):
            pitfalls.append({
                "title": str(pf.get("title") or "关键风险").strip()[:90],
                "why": str(pf.get("why") or "").strip()[:500],
                "fix": str(pf.get("fix") or "").strip()[:300],
            })

    charts = []
    for ch in (parsed.get("charts") or [])[:5]:
        spec = _sanitize_chart_spec(ch)
        if spec:
            charts.append(spec)

    brief = {
        "headline": str(parsed.get("headline") or fallback["headline"]).strip()[:80],
        "executive_summary": "\n\n".join(exec_paras),
        "executive_paragraphs": exec_paras,
        "canonical_facts": canonical_facts,
        "chapter_plan": chapter_plan,
        "key_findings": key_findings or fallback["key_findings"],
        "recommendation": rec,
        "decision_matrix": {
            "title": str(dm_raw.get("title") or "核心方案定量对比矩阵").strip()[:80],
            "columns": dm_cols,
            "rows": dm_rows,
        } if dm_rows else {"title": "", "columns": [], "rows": []},
        "pitfalls": pitfalls or fallback["pitfalls"],
        "charts": charts,
        "chapters": [],
        "_source": "llm",
    }
    # Stage 2: non-overlapping per-chapter columnist writing
    brief["chapters"] = synthesize_report_chapters(
        brain, genome, brief, llm_call_fn=llm_call_fn, extract_json_fn=extract_fn,
    )
    # Stage 2.5: Dual-Loop Pyramid BLUF + Strategic Playbook (How / Benchmarks / Stress Test / White Space / Scenarios)
    brief["strategic_playbook"] = synthesize_strategic_playbook(
        brain, genome, brief, llm_call_fn=llm_call_fn, extract_json_fn=extract_fn,
    )
    # Stage 3: Chief Editor consistency & calc-matrix QA pass
    _run_editor_qa_pass(brief, brain=brain, llm_call_fn=llm_call_fn, extract_json_fn=extract_fn)
    brain["executive_brief"] = brief
    return brief


def _build_chapter_clusters(brain: dict[str, Any], brief: dict[str, Any] | None = None, max_chapters: int = 5) -> list[dict[str, Any]]:
    """Build mutually exclusive chapter clusters using Stage-1 `chapter_plan` when valid."""
    l1_dirs, grouped = group_evidence_by_l1(brain)
    hyps = brain.get("hypotheses") or []
    dirs = brain.get("directions") or []
    rmap = _dir_root_map(dirs)
    dir_by_id = {str(d.get("id") or ""): d for d in dirs if d.get("id")}
    non_empty = [d for d in l1_dirs if grouped.get(str(d.get("id") or ""))]
    if not non_empty:
        return []

    plan = (brief or {}).get("chapter_plan") or []
    clusters: list[dict[str, Any]] = []
    used_roots: set[str] = set()

    if isinstance(plan, list) and len(plan) >= 2:
        for cp in plan[:max_chapters]:
            c_roots: list[str] = []
            for raw_id in (cp.get("dir_ids") or []):
                rid = rmap.get(raw_id, raw_id)
                if rid in grouped and rid not in used_roots and rid not in c_roots:
                    c_roots.append(rid)
                    used_roots.add(rid)
            if not c_roots:
                continue
            c_dirs = [dir_by_id[r] for r in c_roots if r in dir_by_id]
            c_evs: list[dict[str, Any]] = []
            # Balanced pick inside cluster up to 10 concise evidences
            idx = 0
            while len(c_evs) < 10:
                moved = False
                for r in c_roots:
                    bkt = grouped.get(r) or []
                    if idx < len(bkt):
                        c_evs.append(bkt[idx])
                        moved = True
                        if len(c_evs) >= 10:
                            break
                if not moved:
                    break
                idx += 1
            clusters.append({
                "kicker": str(cp.get("kicker") or "专题解读"),
                "title": str(cp.get("title") or ""),
                "focus": str(cp.get("focus") or ""),
                "exclusive_cases": list(cp.get("exclusive_cases") or []),
                "dirs": c_dirs,
                "roots": set(c_roots),
                "evs": c_evs,
            })

    # Assign any remaining substantial uncovered L1 module if clusters has room or fold into last
    leftovers = [d for d in non_empty if str(d.get("id") or "") not in used_roots]
    if not clusters:
        if len(non_empty) <= max_chapters:
            for d in non_empty:
                did = str(d.get("id") or "")
                clusters.append({"kicker": "", "title": "", "focus": "", "dirs": [d], "roots": {did}, "evs": grouped.get(did, [])[:10]})
        else:
            for d in non_empty[:max_chapters - 1]:
                did = str(d.get("id") or "")
                clusters.append({"kicker": "", "title": "", "focus": "", "dirs": [d], "roots": {did}, "evs": grouped.get(did, [])[:10]})
            tail = non_empty[max_chapters - 1:]
            tail_evs: list[dict[str, Any]] = []
            for d in tail:
                tail_evs.extend(grouped.get(str(d.get("id") or ""), [])[:3])
            clusters.append({"kicker": "延伸议题", "title": "", "focus": "", "dirs": tail, "roots": {str(d.get("id") or "") for d in tail}, "evs": tail_evs[:10]})
    elif leftovers and len(clusters) < 6:
        # Only create an extra chapter if leftover modules actually have >= 3 evidences
        sig_left = [d for d in leftovers if len(grouped.get(str(d.get("id") or ""), [])) >= 3][:3]
        if sig_left:
            l_evs: list[dict[str, Any]] = []
            for d in sig_left:
                l_evs.extend(grouped.get(str(d.get("id") or ""), [])[:4])
            clusters.append({
                "kicker": "其他发现",
                "title": "",
                "focus": "；".join(_strip_module_prefix(str(d.get("title") or ""))[:36] for d in sig_left),
                "dirs": sig_left,
                "roots": {str(d.get("id") or "") for d in sig_left},
                "evs": l_evs[:10],
            })

    for cl in clusters:
        c_roots = cl.get("roots") or {str(d.get("id") or "") for d in cl["dirs"]}
        cl["hyps"] = [
            h for h in hyps
            if rmap.get(str(h.get("direction_id") or ""), str(h.get("direction_id") or "")) in c_roots
        ]
    return clusters


def _sanitize_chapter(raw: Any, llm_authored: bool = True) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title") or "").strip()[:100]
    if not title:
        return None
    kicker = str(raw.get("kicker") or "专题解读").strip()[:40]
    lead = str(raw.get("lead") or "").strip()[:420]
    pull_quote = str(raw.get("pull_quote") or "").strip()[:260]
    subs = []
    for sub in (raw.get("subsections") or [])[:4]:
        if not isinstance(sub, dict):
            continue
        heading = str(sub.get("heading") or "").strip()[:80]
        paras = _split_paragraphs(sub.get("paragraphs") or [], max_paras=4)
        bullets = [str(b).strip()[:280] for b in (sub.get("bullets") or []) if str(b).strip()][:6]
        if heading or paras or bullets:
            subs.append({"heading": heading or "核心观察", "paragraphs": paras, "bullets": bullets})
    if not subs and not lead:
        return None
    return {
        "kicker": kicker,
        "title": title,
        "lead": lead,
        "subsections": subs,
        "pull_quote": pull_quote,
        "_llm": llm_authored,
    }


def _fallback_chapters(brain: dict[str, Any], brief: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    clusters = _build_chapter_clusters(brain, brief=brief, max_chapters=5)
    chapters: list[dict[str, Any]] = []
    for idx, cl in enumerate(clusters, 1):
        clean_title = cl.get("title") or _trim_to_boundary(
            "；".join(_strip_module_prefix(str(d.get("title") or d.get("id") or "")) for d in cl["dirs"][:2]),
            52,
        )
        lead = f"本章梳理了 {len(cl['evs'])} 条已核实的一手资料，提炼该议题的关键事实与判断边界。"
        bullets = []
        for e in cl["evs"][:6]:
            eid = str(e.get("id") or "")
            bullets.append(f"[{eid}] {_trim_to_boundary(str(e.get('claim') or ''), 160)}")
        subs = [{"heading": "核实资料要点", "paragraphs": [], "bullets": bullets}]
        if cl["hyps"]:
            h_paras = [_trim_to_boundary(clean_thesis_text(h.get("statement") or ""), 280) for h in cl["hyps"][:2] if h.get("statement")]
            if h_paras:
                subs.append({"heading": "核心判断与边界", "paragraphs": h_paras, "bullets": []})
        chapters.append({
            "kicker": cl.get("kicker") or f"专题 {idx:02d}",
            "title": clean_title or f"核心专题 {idx}",
            "lead": lead,
            "subsections": subs,
            "pull_quote": "",
            "_llm": False,
        })
    return chapters


def synthesize_report_chapters(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    brief: dict[str, Any] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    extract_json_fn: Callable[[str], dict[str, Any] | None] | None = None,
) -> list[dict[str, Any]]:
    """Stage 2: 1 focused LLM call per chapter with canonical facts & non-overlap guardrails."""
    clusters = _build_chapter_clusters(brain, brief=brief, max_chapters=5)
    if not clusters:
        return []
    if not callable(llm_call_fn):
        return _fallback_chapters(brain, brief=brief)

    extract_fn = extract_json_fn or _extract_json_fallback
    goal = str(brain.get("goal") or "").strip()[:400]
    headline = str((brief or {}).get("headline") or "")[:120]
    canon = (brief or {}).get("canonical_facts") or []
    fallback_chs = _fallback_chapters(brain, brief=brief)
    all_chapters: list[dict[str, Any]] = []

    sys_msg = (
        "你是面向企业管理者的顶级商业专栏主笔（《经济学人》× 麦肯锡极简风格）。"
        "请只根据【本章独占专题】一手资料，写出**零废话、零复读、高信息密度**的 1 章 JSON。\n"
        "写作铁律：\n"
        "1. **严格控字（拒绝糊墙）**：严格 **2 个小节（subsections）**，每节 **1~2 个短自然段（每段 60~110 字）**，全章正文控制在 **400~650 字**！只写**新的机制、反直觉因果与可操作判断**，禁止铺陈背景废话。\n"
        "2. **零复读纪律**：凡【前文已写完的内容与案例】或【核心定量对比矩阵】里已经讲过的数据/故事，**严禁重复展开或换词复述**（最多 6 字点一下名字）；标杆企业的完整正反拆解留给第 04 章矩阵，本章最多用半句话引它的单一数字！\n"
        "3. **禁止 bullets 复读正文**：正文已写过的内容绝不抄进 bullets，bullets 默认留空 `[]`。\n"
        "4. **全人话 + 解释缩写**：首次出现英文缩写加中文说明。禁止出现 `UCT`、`MCTS`、`T1/T2`、`红队第N轮`、`本波次`、`research_brain`、`deep_dive` 等黑话。\n"
        "5. **事实一致性**：严格遵守【全篇统一事实红线】；中文引语用「…」，**严禁在 JSON 字符串正文内出现未转义英文双引号 \"**；引用严格写成 `[E数字]`。\n"
        '{"kicker":"2-6字板块名","title":"结论型章标题","lead":"1句本章独占判断[E1]（≤55字）",'
        '"subsections":[{"heading":"清晰小标题","paragraphs":["短自然段1（60-110字）[E1]"],"bullets":[]}],'
        '"pull_quote":"一句高信息密度洞见[E2]（≤50字）"}'
    )

    covered_summary: list[str] = []
    for c_i, cl in enumerate(clusters):
        d_desc = " / ".join(_strip_module_prefix(str(d.get("title") or ""))[:45] for d in cl["dirs"][:4])
        other_titles = [
            f"- {oc.get('title') or oc.get('focus') or _strip_module_prefix(str(oc['dirs'][0].get('title') or ''))[:35]}"
            for j, oc in enumerate(clusters) if j != c_i and oc.get("dirs")
        ]
        lines = [
            f"报告总主题：{goal}",
            f"报告总标题（务必保持结论一致）：{headline}",
        ]
        if canon:
            lines.append("【全篇统一事实红线（严禁违背！）】")
            for cf in canon[:6]:
                lines.append(f"- {cf}")
        if covered_summary:
            lines.append("【前文已写完的内容与案例（本章严禁再次复述或换个说法重复讲！若必须关联，最多 6 字带过）】")
            lines.extend(f"- {cs}" for cs in covered_summary)
        if other_titles:
            lines.append("【其他章节独占范围（本章严禁重复展开！标杆完整拆解留给第 04 章矩阵）】")
            lines.extend(other_titles[:5])
        if cl.get("exclusive_cases"):
            lines.append(f"【本章独占案例】：{', '.join(cl['exclusive_cases'])}")
        lines.append(f"\n=== 本章独占专题（第 {c_i + 1} 章）：{cl.get('title') or d_desc} ===")
        if cl.get("focus"):
            lines.append(f"写作边界：{cl['focus']}")
        if cl["hyps"]:
            lines.append("相关已核验判断：")
            for h in cl["hyps"][:2]:
                lines.append(f"- {h.get('id')}: {clean_thesis_text(h.get('statement') or '')[:190]}")
        lines.append("本章一手资料（最多 10 条，仅限引用下列 ID）：")
        for e in cl["evs"][:10]:
            lines.append(f"- [{e.get('id')}] {_trim_to_boundary(str(e.get('claim') or ''), 180)}")

        parsed_ch = None
        last_raw = ""
        for attempt in range(2):
            try:
                call_msgs = [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": "\n".join(lines)[:12000]},
                ]
                if attempt == 1:
                    call_msgs.extend([
                        {"role": "assistant", "content": last_raw[:300] or "（未返回有效 JSON）"},
                        {"role": "user", "content": "请严格只输出 1 个紧凑合法 JSON 对象（含 kicker/title/lead/subsections），不要超过 1200 字，不要 markdown 代码块。"},
                    ])
                resp = llm_call_fn(call_msgs, False)
                last_raw = str(((resp or {}).get("message") or {}).get("content") or "").strip()
                obj = extract_fn(last_raw) or _extract_json_fallback(last_raw)
                if isinstance(obj, dict):
                    if isinstance(obj.get("chapters"), list) and obj["chapters"]:
                        parsed_ch = _sanitize_chapter(obj["chapters"][0], llm_authored=True)
                    else:
                        parsed_ch = _sanitize_chapter(obj, llm_authored=True)
                    if parsed_ch:
                        break
            except Exception:
                break
        if not parsed_ch and len(last_raw) >= 120:
            parsed_ch = _rescue_chapter_from_prose(last_raw, cl)
        if not parsed_ch:
            # Attempt 2: Plain-Markdown Rescue Call (no JSON escaping — 35B models reliably format this!)
            try:
                md_sys = (
                    "你是中文商业专栏主笔。请**直接用纯 Markdown**（严禁输出 JSON、大括号或代码块）写 1 章通俗易读的深度分析：\n"
                    "格式严格如下：\n"
                    "# 结论型章标题\n"
                    "> 1-2句本章核心判断[E1]\n"
                    "## 小节标题1\n"
                    "2段短自然段（每段70~140字，关键数字后标注 [E#]）\n"
                    "## 小节标题2\n"
                    "2段短自然段\n"
                    "严禁出现 UCT、MCTS、T1/T2、红队第N轮、本波次、deep_dive 等内部术语；严禁编造数字或引用 ID。"
                )
                md_resp = llm_call_fn([
                    {"role": "system", "content": md_sys},
                    {"role": "user", "content": "\n".join(lines)[:10000]},
                ], False)
                md_raw = str(((md_resp or {}).get("message") or {}).get("content") or "").strip()
                if md_raw:
                    parsed_ch = _rescue_chapter_from_prose(md_raw, cl)
            except Exception:
                pass
        if parsed_ch:
            all_chapters.append(parsed_ch)
            ex_c = ", ".join(cl.get("exclusive_cases") or []) or str(parsed_ch.get("lead") or "")[:48]
            covered_summary.append(f"第{c_i + 1}章已独占写完：{parsed_ch.get('title') or ''}（已覆盖案例/重点：{ex_c}）")
        elif c_i < len(fallback_chs):
            all_chapters.append(fallback_chs[c_i])

    return all_chapters if all_chapters else fallback_chs


def _fallback_strategic_playbook(brain: dict[str, Any], brief: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a safe fallback pyramid BLUF + playbook from verified hypotheses & recommendations."""
    b = brief or {}
    rec = b.get("recommendation") if isinstance(b.get("recommendation"), dict) else {}
    hyps = brain.get("hypotheses") or []
    sup = [h for h in hyps if h.get("status") == "supported"]
    cond = [h for h in hyps if h.get("status") in ("conditional", "contested")]
    verdict = str(b.get("headline") or rec.get("title") or "围绕已核验核心判断推进分步落地。").strip()[:120]
    hard_proofs = [
        _trim_to_boundary(str(kf.get("title") or kf.get("detail") or ""), 90)
        for kf in (b.get("key_findings") or [])[:3] if kf.get("title") or kf.get("detail")
    ]
    do_now = [str(x).strip()[:120] for x in (rec.get("steps") or [])[:2] if str(x).strip()]
    cut_now = [
        _trim_to_boundary(str(pf.get("title") or ""), 70)
        for pf in (b.get("pitfalls") or [])[:2] if pf.get("title")
    ]
    stress = []
    for h in (sup + cond)[:4]:
        st = str(h.get("status") or "")
        rbs = "；".join(str(x)[:110] for x in (h.get("risk_boundaries") or [])[:2])
        stress.append({
            "moat_or_lever": _trim_to_boundary(clean_thesis_text(h.get("statement") or str(h.get("id") or "")), 64),
            "verdict": "真壁垒" if st == "supported" and int(h.get("confidence") or 0) >= 70 else "阶段性窗口",
            "why_it_holds": f"当前综合置信度 {int(h.get('confidence') or 0)}%，已通过多轮核验。",
            "how_it_breaks": rbs or "需持续监测关键外生变量与成本前提变化。",
        })
    return {
        "bluf_card": {
            "verdict": verdict,
            "hard_proofs": hard_proofs,
            "do_now": do_now or ["优先验证核心一手证据并启动小范围试点。"],
            "cut_now": cut_now or ["砍掉缺乏复利沉淀的低壁垒重复投入。"],
            "asymmetric_bet": "",
        },
        "how_to_execute": [],
        "benchmark_teardowns": [],
        "solution_stress_test": stress,
        "white_space_plays": [],
        "future_scenarios": {"scenarios": [], "no_regret_moves": [], "early_warnings": []},
        "_source": "fallback",
    }


def _slist(val: Any, limit: int, max_len: int = 240) -> list[str]:
    if not isinstance(val, list):
        return []
    out = []
    for x in val:
        txt = _trim_to_boundary(str(x or "").strip(), max_len)
        if txt:
            out.append(txt)
        if len(out) >= limit:
            break
    return out


def synthesize_strategic_playbook(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    brief: dict[str, Any] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    extract_json_fn: Callable[[str], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Stage 2.5: Turn diagnosis into an actionable, self-stress-tested Strategic Playbook + BLUF card."""
    fb = _fallback_strategic_playbook(brain, brief)
    if not callable(llm_call_fn):
        return fb
    extract_fn = extract_json_fn or _extract_json_fallback
    b = brief or {}
    goal = str(brain.get("goal") or "").strip()[:900]
    hyps = brain.get("hypotheses") or []
    picked_evs = _balanced_evidence_sample(brain, max_total=36)
    calcs = brain.get("calc_logs") or []

    lines = [
        f"研究主题：{goal}",
        f"已确认总标题：{str(b.get('headline') or '')[:140]}",
        "已确认核心摘要：" + " ".join(str(x)[:200] for x in (b.get("executive_paragraphs") or [])[:3]),
    ]
    if b.get("canonical_facts"):
        lines.append("\n### 全篇统一事实红线（严禁违背！）")
        for cf in (b.get("canonical_facts") or [])[:6]:
            lines.append(f"- {cf}")
    if b.get("chapters"):
        lines.append("\n### 正文已展开专题（方案请与其呼应且升维，不要简单复读）")
        for idx, ch in enumerate(b["chapters"][:6], 1):
            lines.append(f"- 第{idx}章：{str(ch.get('title') or '')[:70]} — {str(ch.get('lead') or '')[:120]}")
    lines.append("\n### 全部核心假设与风险边界")
    for h in hyps[:10]:
        rbs = "；".join(str(x)[:130] for x in (h.get("risk_boundaries") or [])[:2])
        lines.append(f"- [{h.get('id')}|{h.get('status')}|{int(h.get('confidence') or 0)}%] {clean_thesis_text(h.get('statement') or '')[:180]}" + (f" | 边界={rbs}" if rbs else ""))
    lines.append("\n### 跨模块抽样证据（仅限引用下列真实 ID）")
    for e in picked_evs:
        lines.append(f"- [{e.get('id')}] {_trim_to_boundary(str(e.get('claim') or ''), 160)}")
    if calcs:
        lines.append("\n### 定量验算结果摘要（最终修正版为全篇唯一权威口径）")
        tail_calcs = calcs[-4:]
        for idx_c, c in enumerate(tail_calcs):
            is_last = (idx_c == len(tail_calcs) - 1)
            tag_c = "【最终权威定量口径】" if is_last else "【历史迭代参考】"
            rs = ""
            if c.get("result") is not None:
                try:
                    rs = json.dumps(c.get("result"), ensure_ascii=False)[:560 if is_last else 260]
                except Exception:
                    rs = str(c.get("result"))[:560 if is_last else 260]
            lines.append(f"- {tag_c} {str(c.get('label') or '')[:70]}: {rs}")

    sys_msg = (
        "你是麦肯锡全球高级合伙人 × 桥水首席策略师。请**针对本选题本身**输出一份**电报式、极简高密度、零重复**的"
        "『30秒拍板卡 + 落地蓝图 + 标杆对比表 + 自毁审计 + 白地打法 + 未来情景』JSON。\n"
        "核心铁律（字数纪律 · 拒绝复读）：\n"
        "1. **短促有力（扫一眼全懂）**：\n"
        "   - `bluf_card`: `verdict` ≤42字；每条 `hard_proofs`/`do_now`/`cut_now` ≤38字（一行一动作，零废话）；\n"
        "   - `how_to_execute`: 每阶段最多 3 条动作（每条 ≤55字），`threshold` ≤50字，`kpi` ≤75字；\n"
        "   - `benchmark_teardowns`: **紧凑表格单元格（每格 ≤75字，禁止写长段落！）**；\n"
        "   - `solution_stress_test`: `why_it_holds` 与 `how_it_breaks` 各 1~2 句（≤110字），绝不重复讲 4.2 已写过的案例故事；\n"
        "   - `white_space_plays`: 2~3 个全新非共识打法，每字段 ≤120字；\n"
        "   - `future_scenarios`: 3 个情景，每字段 ≤100字；`early_warnings`: `signal` ≤30字、`threshold` ≤40字、`action` ≤70字。\n"
        "2. **拿枪口对准自己（solution_stress_test）**：verdict 只能选 `真壁垒`、`阶段性窗口` 或 `易被击穿`。\n"
        "3. **严禁编造数字/公司/引用 ID**（引用写成 `[E数字]`）；中文引语用「…」，**严禁在 JSON 字符串正文内出现未转义英文双引号 \"**；禁止出现 UCT/MCTS/T1/T2/红队第N轮/deep_dive 等内部黑话。\n"
        "严格只输出一个合法 JSON 对象：\n"
        '{"bluf_card":{"verdict":"≤42字终极结论","hard_proofs":["≤38字证据1[E#]","证据2[E#]","证据3[E#]"],"do_now":["≤38字推进1","推进2"],"cut_now":["≤38字砍掉1","砍掉2"],"asymmetric_bet":"≤60字非共识押注"},'
        '"how_to_execute":[{"phase":"第1阶段（0-6个月）","objective":"≤35字目标","actions":["≤55字动作1","动作2"],"threshold":"≤50字预算/门槛","kpi":"≤75字验收指标"}],'
        '"benchmark_teardowns":[{"entity":"标杆名","what_they_built":"≤60字做法","outcome":"≤60字结果[E#]","transferable":"≤70字可抄","non_transferable":"≤70字不可抄","cite":"[E#]"}],'
        '"solution_stress_test":[{"moat_or_lever":"方案/壁垒名","verdict":"真壁垒|阶段性窗口|易被击穿","why_it_holds":"≤110字成立依据[E#]","how_it_breaks":"≤110字击穿路径"}],'
        '"white_space_plays":[{"title":"打法标题","consensus_blindspot":"≤80字主流盲区","play":"≤120字具体打法","early_signal":"≤90字早期信号[E#]","risk":"≤90字风险与验证法"}],'
        '"future_scenarios":{"scenarios":[{"name":"情景名","probability":"权重%","trigger":"≤90字变量","winners_losers":"≤90字输赢","response":"≤90字策略"}],"no_regret_moves":["≤45字无悔动作1","动作2","动作3"],"early_warnings":[{"signal":"≤30字指标","threshold":"≤40字阈值","action":"≤70字转向动作"}]}}'
    )

    msgs = [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n".join(lines)[:16000]},
    ]
    parsed = None
    last_raw = ""
    for attempt in range(2):
        try:
            call_msgs = msgs if attempt == 0 else msgs + [
                {"role": "assistant", "content": last_raw[:400] or "（未返回有效 JSON）"},
                {"role": "user", "content": "请严格只输出 1 个完整合法的 JSON 对象，中文引号用「…」，不要 markdown 代码块或额外说明。"},
            ]
            resp = llm_call_fn(call_msgs, False)
            last_raw = str(((resp or {}).get("message") or {}).get("content") or "").strip()
            obj = extract_fn(last_raw) or _extract_json_fallback(last_raw)
            if isinstance(obj, dict) and (obj.get("how_to_execute") or obj.get("benchmark_teardowns") or obj.get("solution_stress_test")):
                parsed = obj
                break
        except Exception:
            break

    if not parsed:
        return fb

    bc_raw = parsed.get("bluf_card") if isinstance(parsed.get("bluf_card"), dict) else {}
    bluf_card = {
        "verdict": _trim_to_boundary(str(bc_raw.get("verdict") or fb["bluf_card"]["verdict"]).strip(), 200),
        "hard_proofs": _slist(bc_raw.get("hard_proofs"), 3, 220) or fb["bluf_card"]["hard_proofs"],
        "do_now": _slist(bc_raw.get("do_now"), 3, 240) or fb["bluf_card"]["do_now"],
        "cut_now": _slist(bc_raw.get("cut_now"), 3, 240) or fb["bluf_card"]["cut_now"],
        "asymmetric_bet": _trim_to_boundary(str(bc_raw.get("asymmetric_bet") or "").strip(), 320),
    }

    how_list = []
    for it in (parsed.get("how_to_execute") or [])[:4]:
        if isinstance(it, dict) and (it.get("phase") or it.get("objective")):
            how_list.append({
                "phase": _trim_to_boundary(str(it.get("phase") or "执行阶段").strip(), 80),
                "objective": _trim_to_boundary(str(it.get("objective") or "").strip(), 240),
                "actions": _slist(it.get("actions"), 4, 360),
                "threshold": _trim_to_boundary(str(it.get("threshold") or "").strip(), 300),
                "kpi": _trim_to_boundary(str(it.get("kpi") or "").strip(), 360),
            })

    bench_list = []
    for it in (parsed.get("benchmark_teardowns") or [])[:6]:
        if isinstance(it, dict) and it.get("entity"):
            bench_list.append({
                "entity": _trim_to_boundary(str(it.get("entity") or "").strip(), 90),
                "what_they_built": _trim_to_boundary(str(it.get("what_they_built") or "").strip(), 320),
                "outcome": _trim_to_boundary(str(it.get("outcome") or "").strip(), 320),
                "transferable": _trim_to_boundary(str(it.get("transferable") or "").strip(), 360),
                "non_transferable": _trim_to_boundary(str(it.get("non_transferable") or "").strip(), 360),
                "cite": str(it.get("cite") or "").strip()[:64],
            })

    stress_list = []
    for it in (parsed.get("solution_stress_test") or [])[:5]:
        if isinstance(it, dict) and it.get("moat_or_lever"):
            vd = str(it.get("verdict") or "阶段性窗口").strip()
            if vd not in ("真壁垒", "阶段性窗口", "易被击穿"):
                vd = "阶段性窗口"
            stress_list.append({
                "moat_or_lever": _trim_to_boundary(str(it.get("moat_or_lever") or "").strip(), 160),
                "verdict": vd,
                "why_it_holds": _trim_to_boundary(str(it.get("why_it_holds") or "").strip(), 420),
                "how_it_breaks": _trim_to_boundary(str(it.get("how_it_breaks") or "").strip(), 420),
            })

    ws_list = []
    for it in (parsed.get("white_space_plays") or [])[:4]:
        if isinstance(it, dict) and it.get("title"):
            ws_list.append({
                "title": _trim_to_boundary(str(it.get("title") or "").strip(), 120),
                "consensus_blindspot": _trim_to_boundary(str(it.get("consensus_blindspot") or "").strip(), 340),
                "play": _trim_to_boundary(str(it.get("play") or "").strip(), 440),
                "early_signal": _trim_to_boundary(str(it.get("early_signal") or "").strip(), 360),
                "risk": _trim_to_boundary(str(it.get("risk") or "").strip(), 360),
            })

    fs_raw = parsed.get("future_scenarios") if isinstance(parsed.get("future_scenarios"), dict) else {}
    scen_list = []
    for it in (fs_raw.get("scenarios") or [])[:3]:
        if isinstance(it, dict) and it.get("name"):
            scen_list.append({
                "name": _trim_to_boundary(str(it.get("name") or "").strip(), 80),
                "probability": str(it.get("probability") or "").strip()[:36],
                "trigger": _trim_to_boundary(str(it.get("trigger") or "").strip(), 320),
                "winners_losers": _trim_to_boundary(str(it.get("winners_losers") or "").strip(), 360),
                "response": _trim_to_boundary(str(it.get("response") or "").strip(), 360),
            })
    ew_list = []
    for it in (fs_raw.get("early_warnings") or [])[:5]:
        if isinstance(it, dict) and it.get("signal"):
            ew_list.append({
                "signal": _trim_to_boundary(str(it.get("signal") or "").strip(), 180),
                "threshold": _trim_to_boundary(str(it.get("threshold") or "").strip(), 240),
                "action": _trim_to_boundary(str(it.get("action") or "").strip(), 320),
            })

    return {
        "bluf_card": bluf_card,
        "how_to_execute": how_list,
        "benchmark_teardowns": bench_list,
        "solution_stress_test": stress_list or fb["solution_stress_test"],
        "white_space_plays": ws_list,
        "future_scenarios": {
            "scenarios": scen_list,
            "no_regret_moves": _slist(fs_raw.get("no_regret_moves"), 4, 260),
            "early_warnings": ew_list,
        },
        "_source": "llm",
    }


def _run_editor_qa_pass(
    brief: dict[str, Any],
    brain: dict[str, Any] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    extract_json_fn: Callable[[str], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Stage 3: Chief Editor QA auditing headline, decision_matrix vs calc_logs, chapters, and truncations."""
    chapters = brief.get("chapters") or []
    if not callable(llm_call_fn) or brief.get("_source") != "llm":
        return {"ok": False, "skipped": True}
    llm_chs = [c for c in chapters if c.get("_llm")]
    if len(llm_chs) < 1:
        return {"ok": False, "skipped": True}

    extract_fn = extract_json_fn or _extract_json_fallback
    raw_calcs = [c for c in ((brain or {}).get("calc_logs") or []) if isinstance(c, dict)]

    def _pack_calc(c: dict[str, Any], limit_res: int, limit_out: int) -> dict[str, str]:
        res_s = ""
        if c.get("result") is not None:
            try:
                res_s = json.dumps(c.get("result"), ensure_ascii=False)[:limit_res]
            except Exception:
                res_s = str(c.get("result"))[:limit_res]
        return {
            "label": str(c.get("label") or "")[:90],
            "result": res_s,
            "stdout": str(c.get("stdout") or "")[:limit_out],
        }

    latest_calc = _pack_calc(raw_calcs[-1], 900, 350) if raw_calcs else None
    earlier_calcs = [_pack_calc(c, 360, 140) for c in raw_calcs[-5:-1]]
    pb = brief.get("strategic_playbook") if isinstance(brief.get("strategic_playbook"), dict) else {}
    bluf_v = str(((pb.get("bluf_card") or {}).get("verdict")) or "")

    charts_compact = [
        {
            "index": idx,
            "title": ch.get("title"),
            "subtitle": ch.get("subtitle"),
            "unit": ch.get("unit"),
            "labels": ch.get("labels"),
            "series": ch.get("series"),
        }
        for idx, ch in enumerate(brief.get("charts") or [])
    ]
    ch_payload = []
    for idx, ch in enumerate(chapters, 1):
        p_refs = []
        for si, sub in enumerate(ch.get("subsections") or []):
            for pi, pr in enumerate(sub.get("paragraphs") or []):
                if str(pr).strip():
                    p_refs.append({"sub_idx": si, "p_idx": pi, "text": str(pr)[:320]})
        ch_payload.append({
            "index": idx,
            "title": ch.get("title"),
            "lead": ch.get("lead"),
            "pull_quote": ch.get("pull_quote"),
            "paragraphs": p_refs[:12],
        })

    payload = {
        "headline": brief.get("headline"),
        "bluf_verdict": bluf_v,
        "executive_summary": brief.get("executive_paragraphs") or [],
        "canonical_facts": brief.get("canonical_facts") or [],
        "decision_matrix": brief.get("decision_matrix") or {},
        "charts": charts_compact,
        "latest_calc_log": latest_calc,
        "earlier_calc_logs": earlier_calcs,
        "chapters": ch_payload,
    }
    sys_msg = (
        "你是出版前的总编终审（QA）。请逐项严格核查五件事：\n"
        "1. **headline 与 bluf_verdict 必须 100% 与 latest_calc_log（最终修正版定量口径）和 executive_summary 完全一致**！严禁大标题写『高53%』而 latest_calc_log 与表格写『低15%』！若不一致，必须在 `fixed_headline` / `fixed_bluf_verdict` 中修正。\n"
        "2. **decision_matrix 中的每个数字和百分比必须与 latest_calc_log 完全一致**！严防把 14.1% 错写成 1.4%、或混拼两套口径；如有误必须在 `fixed_decision_matrix` 中重算修正。\n"
        "3. **charts 审计**：若某张图把不同量纲指标混在一根 Y 轴、把团队总预算误标成人均月成本、或数值与 latest_calc_log/正文矛盾，把该图的 0-based 序号放进 `drop_chart_indices` 删除。\n"
        "4. **章节正文（含 paragraphs）逐段核查**：检查各章 title/lead/pull_quote/paragraphs 是否混用了 earlier_calc_logs 旧数字、违背 canonical_facts、或出现公司/人名笔误（例如把 Luis von Ahn 写错）。发现就在 `chapter_fixes` 中用 `paragraph_fixes: [{\"sub_idx\":0,\"p_idx\":0,\"text\":\"修正后的完整自然段\"}]` 精准修复！\n"
        "5. 是否存在截断残句或内部黑话（如 UCT/MCTS/红队第N轮/本波次/deep_dive/T1/T2）。\n"
        "只输出需要修改的项；完全正确时 `fixed_decision_matrix` 置为 null，`drop_chart_indices` 置为 []。\n"
        "严格只输出一个合法 JSON 对象：\n"
        '{"fixed_headline":"","fixed_bluf_verdict":"","fixed_decision_matrix":null,"drop_chart_indices":[],"chapter_fixes":[{"index":1,"title":"","lead":"","pull_quote":"","paragraph_fixes":[{"sub_idx":0,"p_idx":0,"text":""}]}]}'
    )
    try:
        resp = llm_call_fn(
            [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)[:18000]},
            ],
            False,
        )
        raw = str(((resp or {}).get("message") or {}).get("content") or "").strip()
        obj = extract_fn(raw) or _extract_json_fallback(raw)
        if not isinstance(obj, dict):
            return {"ok": False}
        fixed_n = 0
        fh = str(obj.get("fixed_headline") or "").strip()
        if fh and len(fh) <= 90:
            brief["headline"] = fh
            fixed_n += 1
        fbv = str(obj.get("fixed_bluf_verdict") or "").strip()
        if fbv and isinstance(pb.get("bluf_card"), dict):
            pb["bluf_card"]["verdict"] = _trim_to_boundary(fbv, 200)
            fixed_n += 1
        fdm = obj.get("fixed_decision_matrix")
        if isinstance(fdm, dict):
            f_cols = [str(x).strip()[:48] for x in (fdm.get("columns") or []) if x is not None][:8]
            f_rows = [[str(c)[:160] for c in r[:len(f_cols)]] for r in (fdm.get("rows") or [])[:16] if isinstance(r, list) and r]
            if len(f_cols) >= 2 and f_rows:
                brief["decision_matrix"] = {
                    "title": str(fdm.get("title") or (brief.get("decision_matrix") or {}).get("title") or "核心方案定量对比矩阵").strip()[:80],
                    "columns": f_cols,
                    "rows": f_rows,
                }
                fixed_n += 1
        drop_idxs = obj.get("drop_chart_indices")
        if isinstance(drop_idxs, list) and drop_idxs and isinstance(brief.get("charts"), list):
            drop_set = set()
            for di in drop_idxs:
                try:
                    drop_set.add(int(di))
                except Exception:
                    continue
            if drop_set:
                old_len = len(brief["charts"])
                brief["charts"] = [c for i, c in enumerate(brief["charts"]) if i not in drop_set]
                fixed_n += max(0, old_len - len(brief["charts"]))
        for fx in (obj.get("chapter_fixes") or [])[:6]:
            if not isinstance(fx, dict):
                continue
            try:
                ci = int(fx.get("index") or 0) - 1
            except Exception:
                continue
            if 0 <= ci < len(chapters):
                for fld in ("title", "lead", "pull_quote"):
                    val = str(fx.get(fld) or "").strip()
                    if val:
                        chapters[ci][fld] = val[:420]
                        fixed_n += 1
                subs = chapters[ci].get("subsections") or []
                for pf in (fx.get("paragraph_fixes") or [])[:8]:
                    if not isinstance(pf, dict):
                        continue
                    try:
                        si = int(pf.get("sub_idx"))
                        pi = int(pf.get("p_idx"))
                    except Exception:
                        continue
                    ntxt = str(pf.get("text") or "").strip()
                    if ntxt and 0 <= si < len(subs):
                        paras = subs[si].get("paragraphs") or []
                        if 0 <= pi < len(paras):
                            paras[pi] = _trim_to_boundary(ntxt, 480)
                            fixed_n += 1
        return {"ok": True, "fixed": fixed_n}
    except Exception:
        return {"ok": False}
