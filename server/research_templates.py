# -*- coding: utf-8 -*-
"""HTML/CSS/JS presentation templates for Deep Research (v0.53.0).

Extracted cleanly from `research_engine.py` so the core state machine / MCTS / red-team / RSI
engine stays decoupled from presentation markup and styles.
"""
from __future__ import annotations

import html as _html
import json
import re
from pathlib import Path
from typing import Any


def _esc(x: Any) -> str:
    return _html.escape(str(x if x is not None else ""))


def _effective_hyp_status(h: dict[str, Any]) -> str:
    st = str(h.get("status") or "untested")
    if st == "supported" and (int(h.get("confidence") or 0) < 60 or bool(h.get("risk_boundaries"))):
        return "conditional"
    return st


def _clean_thesis_text(text: Any) -> str:
    """Strip internal scratchpad prefixes from displayed hypothesis statements."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = re.sub(r"【[^】]*(?:红队第|本波第|第\s*\d+\s*轮红队|红队修正|终审补强|二次实读坐实)[^】]*】", "", s)
    s = re.sub(r"[（(][^）)]*(?:红队第\s*\d+\s*轮|本波\s*[A-Za-z0-9/]+\s*闭合|第\s*\d+\s*轮\s*\+\s*本波)[^）)]*[）)]", "", s)
    s = re.sub(r"——但需[一二三四五六七八九十\d]+重修正[:：]?", "：", s)
    s = re.sub(r"但需[一二三四五六七八九十\d]+重修正[:：]?", "核心边界如下：", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if len(s) > 140 and not s.endswith(("。", "！", "？", ".", "!", "?", "）", ")", "」", "』", "%", "…")):
        last_stop = max(s.rfind("。"), s.rfind("；"), s.rfind("！"), s.rfind("？"))
        if last_stop >= 80:
            s = s[:last_stop].strip()
            if not s.endswith(("。", "！", "？")):
                s += "。"
    return s


def _clean_reader_label(text: Any) -> str:
    """Strip internal research jargon (T1/红队第N轮/UCT/MCTS/deep_dive) from visible subtitles & calc titles."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = re.sub(r"[（(]\s*(?:回应)?红队第\s*\d+\s*轮[^）)]*[）)]", "", s)
    s = re.sub(r"红队第\s*\d+\s*轮(?:盲点)?", "交叉质疑", s)
    s = re.sub(r"红队缺口修复", "交叉质疑补证", s)
    s = re.sub(r"红队证伪", "反方核验", s)
    s = re.sub(r"红队对抗|红队审稿", "独立交叉质疑", s)
    s = re.sub(r"\bT1\s*[:：]\s*(\d+)", r"一手实证 \1", s)
    s = re.sub(r"\bT2\s*[:：]\s*(\d+)", r"二级参考 \1", s)
    s = re.sub(r"\bT1\s*[:：]", "一手实证：", s)
    s = re.sub(r"\bT2\s*[:：]", "二级参考：", s)
    s = re.sub(r"\bT1\s*(\d+%)", r"一手实证 \1", s)
    s = re.sub(r"\bT1\b", "一手实证", s)
    s = re.sub(r"\bT2\b", "二级参考", s)
    s = re.sub(r"\bT3\b", "背景线索", s)
    s = re.sub(r"\bdeep_dive\b", "重点深挖", s)
    s = re.sub(r"\b(?:UCT|MCTS)\b", "优先级评估", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _extract_chapter_stat_chips(ch: dict[str, Any], limit: int = 4) -> list[str]:
    """Pull up to 4 crisp quantitative fragments from a chapter so skimmers catch numbers immediately."""
    pool = [str(ch.get("lead") or "")]
    for sub in (ch.get("subsections") or []):
        pool.extend(str(x) for x in (sub.get("paragraphs") or []))
    joined = " ".join(pool)
    pat = re.compile(
        r"([A-Za-z\u4e00-\u9fa5]{1,10}\s*[+\-−±]?\s*[$¥￥]?\d+(?:\.\d+)?\s*(?:%|个百分点|万元|亿元|亿美元|万美元|美元|元|倍|人|家|起|份|小时|天|个月|年))"
    )
    out: list[str] = []
    seen: set[str] = set()
    for m in pat.finditer(joined):
        tok = re.sub(r"\s+", " ", m.group(1)).strip()
        if len(tok) < 3 or len(tok) > 22:
            continue
        if re.match(r"^(?:第|202\d年|203\d年|199\d年|0\s*年)", tok):
            continue
        key = re.sub(r"\s+", "", tok).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(tok)
        if len(out) >= limit:
            break
    return out


def _parse_prob_pct(raw: Any) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", str(raw or ""))
    if not m:
        return None
    try:
        v = float(m.group(1))
        return max(0.0, min(100.0, v))
    except ValueError:
        return None


def _render_inline_md(text: Any, known_eids: set[str] | None = None) -> str:
    """Safely HTML-escape text then render **bold**, `code`, and clickable [E#] citations (0 raw ** leaks)."""
    s = _esc(text)
    if not s:
        return ""
    code_slots: list[str] = []

    def _stash_code(m: re.Match[str]) -> str:
        code_slots.append(f"<code>{m.group(1)}</code>")
        return f"\x00CODE{len(code_slots) - 1}\x00"

    s = re.sub(r"`([^`\n]{1,160})`", _stash_code, s)
    s = re.sub(r"\*\*([^*\n]{1,600}?)\*\*", r"<strong>\1</strong>", s)
    # Remove any stray unbalanced ** markers outside code spans
    s = s.replace("**", "")

    # Normalize multi-cite [E1, E2] or [E1、E2] -> [E1] [E2]
    def _expand_multi_cite(m: re.Match[str]) -> str:
        ids = re.findall(r"E\d+", m.group(1))
        if ids and (known_eids is None or all(i in known_eids for i in ids)):
            return " ".join(f"[{i}]" for i in ids)
        return m.group(0)

    s = re.sub(r"\[(E\d+(?:\s*[,，、;；]\s*E\d+)+)\]", _expand_multi_cite, s)

    # Normalize malformed citations like [E24章节口径] -> [E24]
    def _norm_malformed_cite(m: re.Match[str]) -> str:
        eid = f"E{m.group(1)}"
        if known_eids is None or eid in known_eids:
            return f"[{eid}]"
        return m.group(0)

    s = re.sub(r"\[E(\d+)[^\]\d]{1,16}\]", _norm_malformed_cite, s)

    def _link_cite(m: re.Match[str]) -> str:
        eid = m.group(1)
        if known_eids is not None and eid not in known_eids:
            return m.group(0)
        return f'<a class="cite" href="#ev-{eid}" data-eid="{eid}">[{eid}]</a>'

    s = re.sub(r"\[(E\d+)\]", _link_cite, s)
    for idx, snippet in enumerate(code_slots):
        s = s.replace(f"\x00CODE{idx}\x00", snippet)
    return s


def _format_structured_blocks(text: Any, known_eids: set[str] | None = None, clean_scratchpad: bool = False) -> str:
    """Turn dense inline ①②③ chains or long semicolon walls into clean ordered HTML lists."""
    raw = _clean_thesis_text(text) if clean_scratchpad else str(text or "").strip()
    if not raw:
        return ""
    if re.search(r"[①②③④⑤⑥⑦⑧⑨]", raw):
        parts = re.split(r"(?=[①②③④⑤⑥⑦⑧⑨])", raw)
        lead = parts[0].strip().rstrip("：:；;—-")
        items = [re.sub(r"^[①②③④⑤⑥⑦⑧⑨]\s*", "", p).strip().rstrip("；;") for p in parts[1:] if p.strip()]
        if items:
            out = f'<p class="blk-lead">{_render_inline_md(lead, known_eids)}</p>' if lead else ""
            li_html = "".join(f"<li>{_render_inline_md(it, known_eids)}</li>" for it in items)
            return out + f'<ul class="fmt-list">{li_html}</ul>'
    if len(raw) > 190 and raw.count("；") >= 2:
        items = [p.strip() for p in raw.split("；") if p.strip()]
        if len(items) >= 3:
            li_html = "".join(f"<li>{_render_inline_md(it, known_eids)}</li>" for it in items)
            return f'<ul class="fmt-list">{li_html}</ul>'
    return f'<p class="blk-lead">{_render_inline_md(raw, known_eids)}</p>'


def _hyp_confidence_meter_html(hyps: list[dict[str, Any]]) -> str:
    """Horizontal confidence bars per hypothesis (never connects unrelated categories with a line)."""
    if not hyps:
        return ""
    rows = []
    for hp in hyps:
        st = _effective_hyp_status(hp)
        cf = max(0, min(100, int(hp.get("confidence") or 0)))
        col = "#0f766e" if st == "supported" else ("#dc2626" if st in ("refuted", "contested") else ("#d97706" if st == "conditional" else "#64748b"))
        lbl_map = {"supported": "已支撑", "conditional": "附条件", "refuted": "已推翻", "contested": "有争议", "untested": "待核验"}
        st_lbl = lbl_map.get(st, st)
        _cm_txt = _clean_thesis_text(hp.get("statement") or "").replace("**", "")
        rows.append(
            f'<div class="cm-row">'
            f'<div class="cm-id">{_esc(hp.get("id"))}</div>'
            f'<div class="cm-stmt">{_esc(_cm_txt[:72])}</div>'
            f'<div class="cm-track"><div class="cm-fill" style="width:{cf}%;background:{col}"></div></div>'
            f'<div class="cm-val" style="color:{col}">{cf}% <span>{st_lbl}</span></div>'
            f'</div>'
        )
    return f'<div class="cm-box"><div class="cm-hd">各假设红队校准后置信度（独立横向标尺 · 非时序折线）</div>{"".join(rows)}</div>'


def _render_quant_charts_html(charts: list[dict[str, Any]]) -> str:
    if not charts:
        return ""
    try:
        import artifact_studio  # local import avoids any circular dependency
    except Exception:
        return ""
    blocks = []
    for ch in charts[:5]:
        try:
            kind = str(ch.get("kind") or "bar")
            svg = artifact_studio.render_svg_chart(
                kind,
                str(ch.get("title") or "定量对比"),
                ch.get("labels") or [],
                ch.get("series") or [],
                unit=str(ch.get("unit") or ""),
                subtitle=str(ch.get("subtitle") or ""),
                width=780,
                height=360,
                show_values=True,
                show_peak=(kind == "line"),
            )
            blocks.append(f'<div class="chart-card"><div class="svg-wrap">{svg}</div></div>')
        except Exception:
            continue
    return "".join(blocks)


def _format_calc_pretty(c: dict[str, Any]) -> str:
    parts = []
    res = c.get("result")
    if res is not None:
        try:
            parts.append("# result\n" + json.dumps(res, ensure_ascii=False, indent=2))
        except Exception:
            parts.append("# result\n" + str(res))
    out = str(c.get("stdout") or "").strip()
    if out:
        parts.append("# stdout\n" + out)
    err = str(c.get("error") or "").strip()
    if err and not parts:
        parts.append("# error\n" + err)
    return "\n\n".join(parts) or "（无输出）"


_STAGE_HTML_CACHE: dict[str, Any] = {"sig": None, "text": ""}
_STAGE_HTML_PATH = Path(__file__).with_name("research_stage.html")


def _load_stage_html_template() -> str:
    """Hot-reload `research_stage.html` whenever its (mtime_ns, size) changes on disk."""
    st = _STAGE_HTML_PATH.stat()
    sig = (st.st_mtime_ns, st.st_size)
    if _STAGE_HTML_CACHE["sig"] != sig:
        _STAGE_HTML_CACHE["text"] = _STAGE_HTML_PATH.read_text(encoding="utf-8")
        _STAGE_HTML_CACHE["sig"] = sig
    return _STAGE_HTML_CACHE["text"]


def render_live_stage_html(cid: str = "", run_id: str = "") -> str:
    """Live Cognitive Instrument stage loaded via hot-reloadable `research_stage.html`."""
    cid_json = json.dumps(str(cid or "").strip(), ensure_ascii=False).replace("</", "<\\/")
    rid_json = json.dumps(str(run_id or "").strip(), ensure_ascii=False).replace("</", "<\\/")
    tpl = _load_stage_html_template()
    return tpl.replace("__CID_JSON__", cid_json).replace("__RUN_ID_JSON__", rid_json)


def render_editorial_report_html(
    brain: dict[str, Any],
    genome: dict[str, Any],
    ev_eval: dict[str, Any],
    brief: dict[str, Any],
    rpt_title: str,
    rpt_sub: str,
) -> str:
    """Render magazine-grade Editorial HTML report with dual theme, TOC, SVG charts, and citation popovers."""
    dirs = brain.get("directions") or []
    hyps = brain.get("hypotheses") or []
    evs = brain.get("evidence") or []
    calcs = brain.get("calc_logs") or []
    qs = brain.get("questions") or []
    known_eids = {str(e.get("id") or "") for e in evs if e.get("id")}
    verified_t1_n = sum(1 for e in evs if e.get("tier") == "T1" and e.get("provenance_verified", True))

    status_badge = {
        "supported": ("已支撑", "#0f766e", "rgba(15,118,110,.12)"),
        "conditional": ("附条件成立", "#b45309", "rgba(217,119,6,.13)"),
        "refuted": ("已证伪", "#b91c1c", "rgba(220,38,38,.11)"),
        "contested": ("存在争议", "#b91c1c", "rgba(220,38,38,.11)"),
        "untested": ("待核验", "#64748b", "rgba(100,116,139,.12)"),
    }
    dir_status_zh = {
        "deep_dive": "重点深挖",
        "done": "已深挖完",
        "candidate": "备选方向",
        "light_scan": "浅层扫描",
        "pruned": "已放弃",
    }
    q_status_zh = {"answered": "已核实", "open": "待补充"}
    verdict_zh = {
        "accept": "通过",
        "conditional_accept": "附条件通过",
        "settled_conditional": "保留边界结案",
        "major_revision": "待复核",
        "reject": "存疑打回",
        "refuted": "已证伪",
        "pending": "待核验",
    }
    tier_zh = {"T1": "一手实证", "T2": "二级参考", "T3": "背景线索"}
    st_zh = {k: v[0] for k, v in status_badge.items()}

    def _prio_zh(score: float) -> str:
        if score >= 2.8:
            return "高"
        if score >= 1.8:
            return "中"
        return "低"

    rec = brief.get("recommendation") or {}
    rec_steps_html = "".join(
        f"<li>{_render_inline_md(st, known_eids)}</li>"
        for st in (rec.get("steps") or [])
    )
    pitfalls_html = ""
    if brief.get("pitfalls"):
        pf_rows = "".join(
            f'<tr><td class="pf-t"><b>误区 {idx}：{_render_inline_md(pf.get("title"), known_eids)}</b></td>'
            f'<td>{_render_inline_md(pf.get("why"), known_eids)}</td>'
            f'<td class="pb-ok">{_render_inline_md(pf.get("fix") or "—", known_eids)}</td></tr>'
            for idx, pf in enumerate(brief["pitfalls"][:4], 1)
        )
        pitfalls_html = (
            f'<div class="sub-hd">最容易踩的坑（误区 → 实证原因 → 规避动作）</div>'
            f'<div class="panel tbl-panel"><div class="tbl-scroll"><table>'
            f'<thead><tr><th>常见误区</th><th>为什么错 / 实证锚点</th><th>立刻规避</th></tr></thead>'
            f'<tbody>{pf_rows}</tbody></table></div></div>'
        )

    kfs_html = ""
    if brief.get("key_findings"):
        kf_cards = "".join(
            f'<div class="kf-pill-row">'
            f'<span class="kf-tag">{_esc(kf.get("tag") or "洞察")}</span>'
            f'<div class="kf-line"><b>{_render_inline_md(kf.get("title") or "", known_eids)}</b>'
            + (f'<span class="kf-d"> — {_render_inline_md(kf.get("detail") or "", known_eids)}</span>' if kf.get("detail") else "")
            + f'</div></div>'
            for kf in (brief.get("key_findings") or [])[:4]
        )
        kfs_html = f'<div class="kf-compact">{kf_cards}</div>'

    pb = brief.get("strategic_playbook") if isinstance(brief.get("strategic_playbook"), dict) else {}
    bc = pb.get("bluf_card") if isinstance(pb.get("bluf_card"), dict) else {}
    has_pb_how = bool(pb.get("how_to_execute"))
    has_playbook = bool(
        pb.get("how_to_execute") or pb.get("benchmark_teardowns")
        or pb.get("solution_stress_test") or pb.get("white_space_plays")
        or ((pb.get("future_scenarios") or {}).get("scenarios"))
    )

    bluf_html = ""
    if bc and (bc.get("verdict") or bc.get("do_now") or bc.get("cut_now")):
        proofs_li = "".join(f'<span class="bluf-proof">{_render_inline_md(x, known_eids)}</span>' for x in (bc.get("hard_proofs") or [])[:3])
        do_li = "".join(f'<li>{_render_inline_md(x, known_eids)}</li>' for x in (bc.get("do_now") or [])[:3])
        cut_li = "".join(f'<li>{_render_inline_md(x, known_eids)}</li>' for x in (bc.get("cut_now") or [])[:3])
        bet_txt = _render_inline_md(bc.get("asymmetric_bet") or "详见第四部分非共识白地打法。", known_eids)
        bluf_html = (
            f'<section id="sec-bluf" class="bluf-card">'
            f'<div class="bluf-eyebrow">30 秒核心拍板 · BOTTOM LINE UP FRONT</div>'
            f'<div class="bluf-verdict">{_render_inline_md(bc.get("verdict") or brief.get("headline") or rpt_title, known_eids)}</div>'
            + (f'<div class="bluf-proofs">{proofs_li}</div>' if proofs_li else "")
            + f'<div class="bluf-grid">'
            f'<div class="bluf-col bluf-do"><div class="bluf-cl">立刻推进</div><ul>{do_li}</ul></div>'
            f'<div class="bluf-col bluf-cut"><div class="bluf-cl">立刻砍掉</div><ul>{cut_li}</ul></div>'
            f'<div class="bluf-col bluf-bet"><div class="bluf-cl">非共识押注</div><p>{bet_txt}</p></div>'
            f'</div></section>'
        )

    visual_map_html = ""
    vm_truths = [str(kf.get("title") or "").strip() for kf in (brief.get("key_findings") or [])[:3] if str(kf.get("title") or "").strip()]
    vm_pits = [str(pf.get("title") or "").strip() for pf in (brief.get("pitfalls") or [])[:3] if str(pf.get("title") or "").strip()]
    vm_steps = [
        (str(it.get("phase") or f"阶段{i+1}").strip(), str(it.get("objective") or "").strip()[:34])
        for i, it in enumerate((pb.get("how_to_execute") or [])[:3])
        if isinstance(it, dict)
    ]
    vm_scens_raw = [it for it in ((pb.get("future_scenarios") or {}).get("scenarios") or [])[:3] if isinstance(it, dict) and it.get("name")]
    if vm_truths or vm_pits or vm_steps or vm_scens_raw:
        sc_probs = [_parse_prob_pct(it.get("probability")) for it in vm_scens_raw]
        if vm_scens_raw and all(p is None for p in sc_probs):
            sc_probs = [round(100.0 / len(vm_scens_raw), 1)] * len(vm_scens_raw)
        sc_cols_map = ["#0f766e", "#c96442", "#b91c1c"]
        vm_sc_html = "".join(
            f'<div class="vm-prob-row"><span class="vm-pl">{_esc(str(it.get("name") or "")[:14])}</span>'
            f'<span class="vm-pt"><i style="width:{max(6, min(100, int(round(sc_probs[i] or 0))))}%;background:{sc_cols_map[i % 3]}"></i></span>'
            f'<span class="vm-pv">{int(round(sc_probs[i] or 0))}%</span></div>'
            for i, it in enumerate(vm_scens_raw)
        ) if vm_scens_raw else '<div class="vm-empty">见后续章节情景分析</div>'
        vm_cols = [
            ("01 核心真相", "#sec-exec", "<ul>" + "".join(f"<li>{_esc(x[:36])}</li>" for x in vm_truths) + "</ul>" if vm_truths else '<div class="vm-empty">见核心洞察</div>', "ok"),
            ("02 核心避坑", "#sec-exec", "<ul>" + "".join(f"<li>{_esc(x[:36])}</li>" for x in vm_pits) + "</ul>" if vm_pits else '<div class="vm-empty">见常见误区</div>', "bad"),
            ("03 三步落地", "#pb-how" if vm_steps else "#sec-exec", "".join(f'<div class="vm-st"><b>{_esc(ph[:14])}</b><span>{_esc(ob)}</span></div>' for ph, ob in vm_steps) if vm_steps else '<div class="vm-empty">见执行路径</div>', "acc"),
            ("04 情景权重", "#pb-future" if vm_scens_raw else "#sec-quant", vm_sc_html, "mut"),
        ]
        vm_nodes = '<div class="vm-arrow" aria-hidden="true">→</div>'.join(
            f'<a class="vm-node vm-{cls}" href="{href}"><div class="vm-nh">{_esc(lbl)}</div><div class="vm-nb">{body}</div></a>'
            for lbl, href, body, cls in vm_cols
        )
        visual_map_html = (
            f'<section id="sec-visual-map" class="vm-wrap" aria-label="一图看懂全篇决策地图">'
            f'<div class="vm-hd"><span>一图看懂全篇决策地图</span><small>点击任意卡片直达对应章节 · 按键盘 D 切换速览/精读</small></div>'
            f'<div class="vm-flow">{vm_nodes}</div></section>'
        )

    rec_card_html = ""
    if not has_pb_how:
        rec_card_html = (
            f'<div class="rec-card">'
            f'<div class="rec-eyebrow">RECOMMENDED ACTION</div>'
            f'<div class="rec-title">{_render_inline_md(rec.get("title") or "推荐落地路径", known_eids)}</div>'
            f'<p class="rec-sum">{_render_inline_md(rec.get("summary") or "", known_eids)}</p>'
            + (f'<ol class="rec-steps">{rec_steps_html}</ol>' if rec_steps_html else "")
            + f'</div>'
        )

    exec_sec_html = (
        f'<section id="sec-exec" class="sec">'
        f'<h2><span class="sec-no">02</span>认知纠偏与避坑对照</h2>'
        f'{kfs_html}'
        f'{rec_card_html}'
        + pitfalls_html
        + f'</section>'
    )

    chapters = brief.get("chapters") or []
    chapters_html = ""
    chapter_toc_items = []
    if chapters:
        ch_blocks = []
        for idx, ch in enumerate(chapters, 1):
            ch_id = f"ch-{idx}"
            ch_title = str(ch.get("title") or f"核心专题 {idx}")
            chapter_toc_items.append((ch_id, f"{idx:02d}. {ch_title[:16]}{'…' if len(ch_title) > 16 else ''}"))
            sub_html_parts = []
            ch_char_cnt = 0
            for sub in (ch.get("subsections") or []):
                p_list = [pr for pr in (sub.get("paragraphs") or []) if str(pr).strip()]
                b_list = [bl for bl in (sub.get("bullets") or []) if str(bl).strip()]
                ch_char_cnt += sum(len(str(pr)) for pr in p_list) + sum(len(str(bl)) for bl in b_list)
                ps = "".join(f'<p class="ch-p">{_render_inline_md(pr, known_eids)}</p>' for pr in p_list)
                bs = "".join(f'<li>{_render_inline_md(bl, known_eids)}</li>' for bl in b_list)
                sub_html_parts.append(
                    f'<div class="ch-sub">'
                    f'<h3>{_render_inline_md(sub.get("heading") or "核心观察", known_eids)}</h3>'
                    f'{ps}'
                    + (f'<ul class="ch-bullets">{bs}</ul>' if bs else "")
                    + f'</div>'
                )
            chips = _extract_chapter_stat_chips(ch, limit=4)
            chips_html = (
                '<div class="ch-chips">' + "".join(f'<span class="ch-chip">{_esc(c)}</span>' for c in chips) + '</div>'
                if chips else ""
            )
            pq_html = (
                f'<blockquote class="pull-quote">{_render_inline_md(ch.get("pull_quote"), known_eids)}</blockquote>'
                if str(ch.get("pull_quote") or "").strip() else ""
            )
            sub_cnt = len(sub_html_parts)
            body_wrap = (
                f'<button type="button" class="ch-toggle-btn" data-ch-toggle="1">展开本章精读（约 {ch_char_cnt} 字 · {sub_cnt} 小节）▾</button>'
                f'<div class="ch-body-wrap">{"".join(sub_html_parts)}{pq_html}</div>'
                if sub_html_parts else pq_html
            )
            ch_blocks.append(
                f'<article class="chapter" id="{ch_id}">'
                f'<div class="ch-hd"><span class="ch-kicker">CHAPTER {idx:02d} · {_esc(ch.get("kicker") or "专题深剖")}</span></div>'
                f'<h3 class="ch-title">{_render_inline_md(ch_title, known_eids)}</h3>'
                + (f'<div class="ch-lead">{_render_inline_md(ch.get("lead"), known_eids)}</div>' if str(ch.get("lead") or "").strip() else "")
                + chips_html
                + body_wrap
                + f'</article>'
            )
        chapters_html = (
            f'<section id="sec-chapters" class="sec">'
            f'<h2><span class="sec-no">03</span>深度专题拆解（零重复 · 按需展开）</h2>'
            + "".join(ch_blocks)
            + f'</section>'
        )

    dm = brief.get("decision_matrix") or {}
    dm_html = ""
    if dm.get("columns") and dm.get("rows"):
        dm_ths = "".join(f"<th>{_esc(c)}</th>" for c in dm["columns"])
        dm_trs = "".join(
            "<tr>" + "".join(f"<td>{_render_inline_md(cell, known_eids)}</td>" for cell in row) + "</tr>"
            for row in dm["rows"]
        )
        dm_html = (
            f'<div class="panel"><div class="panel-hd">{_esc(dm.get("title") or "定量对比矩阵")}</div>'
            f'<div class="tbl-scroll"><table><thead><tr>{dm_ths}</tr></thead><tbody>{dm_trs}</tbody></table></div></div>'
        )
    quant_charts_html = _render_quant_charts_html(brief.get("charts") or [])
    calc_logs_html = ""
    if calcs:
        calc_items = "".join(
            f'<details class="calc-acc"><summary>'
            f'<span class="calc-tag">{"✓" if c.get("ok", True) else "!"}</span>'
            f'<b>{_esc(_clean_reader_label(c.get("label") or "定量验算"))}</b>'
            f'<span class="acc-hint">展开原始结果</span></summary>'
            f'<pre>{_esc(_format_calc_pretty(c))}</pre></details>'
            for c in calcs[-10:]
        )
        calc_logs_html = f'<div class="sub-hd">Python 沙盒原始验算记录（{len(calcs)} 次）</div>{calc_items}'

    quant_sec_html = ""
    if dm_html or quant_charts_html or calc_logs_html:
        quant_sec_html = (
            f'<section id="sec-quant" class="sec">'
            f'<h2><span class="sec-no">01</span>数据图表与定量对比</h2>'
            f'{quant_charts_html}{dm_html}{calc_logs_html}'
            f'</section>'
        )

    def _render_ai_visual_card(v: dict[str, Any], badge_txt: str) -> str:
        du = str(v.get("data_uri") or "")
        if not du.startswith("data:image/"):
            return ""
        v_title = str(v.get("title") or badge_txt).strip()
        ext = "jpg" if "jpeg" in du[:32].lower() else "png"
        safe_fn = re.sub(r'[\\/:*?"<>|\s]+', "_", v_title).strip("_")[:36] or "infographic"
        fname = f"{safe_fn}.{ext}"
        tags_html = "".join(f'<span class="ai-vis-tag">{_esc(t)}</span>' for t in (v.get("tags") or [])[:3] if str(t).strip())
        return (
            f'<figure class="ai-vis-card">'
            f'<div class="ai-vis-media"><img src="{_esc(du)}" alt="{_esc(v_title)}" data-zoomable="1"></div>'
            f'<figcaption class="ai-vis-cap">'
            f'<div class="ai-vis-hd"><span class="ai-vis-badge">{_esc(badge_txt)}</span><b>{_esc(v.get("title") or "")}</b>'
            f'<div class="ai-vis-tools">'
            f'<button type="button" class="ai-vis-btn" data-zoom-trigger="1">🔍 全屏放大</button>'
            f'<a class="ai-vis-dl" href="{_esc(du)}" download="{_esc(fname)}">⬇ 下载高清图</a>'
            f'</div></div>'
            + (f'<p>{_esc(v.get("caption"))}</p>' if v.get("caption") else "")
            + (f'<div class="ai-vis-tags">{tags_html}</div>' if tags_html else "")
            + f'</figcaption></figure>'
        )

    ai_visuals = [v for v in (brief.get("ai_visuals") or []) if isinstance(v, dict) and str(v.get("data_uri") or "").startswith("data:image/")]
    hero_visual_html = "".join(_render_ai_visual_card(v, "⚡ 一图吃透 · 核心信息图") for v in ai_visuals if v.get("slot") in ("onepager", "hero"))
    arch_visual_html = "".join(_render_ai_visual_card(v, "🧭 落地架构与决策信息图") for v in ai_visuals if v.get("slot") not in ("onepager", "hero"))

    playbook_sec_html = ""
    pb_toc_items = []
    if has_playbook:
        pb_parts = []
        if pb.get("how_to_execute"):
            pb_toc_items.append(("pb-how", "4.1 落地执行蓝图"))
            tl_items = pb["how_to_execute"][:4]
            tl_strip = '<div class="pb-tl-arrow" aria-hidden="true">→</div>'.join(
                f'<div class="pb-tl-node"><div class="pb-tl-num">{i}</div>'
                f'<div class="pb-tl-ph">{_esc(it.get("phase") or f"阶段 {i}")}</div>'
                f'<div class="pb-tl-obj">{_esc(str(it.get("objective") or "")[:38])}</div>'
                + (f'<div class="pb-tl-bud">{_esc(str(it.get("threshold") or "")[:48])}</div>' if it.get("threshold") else "")
                + f'</div>'
                for i, it in enumerate(tl_items, 1)
            )
            tl_html = f'<div class="pb-timeline" aria-label="阶段实施时间轴">{tl_strip}</div>'
            h_cards = "".join(
                f'<div class="pb-phase">'
                f'<div class="pb-ph-tag">{_esc(it.get("phase") or "阶段")}</div>'
                f'<div class="pb-ph-obj">{_render_inline_md(it.get("objective") or "", known_eids)}</div>'
                + (f'<ul class="pb-list">{"".join(f"<li>{_render_inline_md(a, known_eids)}</li>" for a in (it.get("actions") or []))}</ul>' if it.get("actions") else "")
                + f'<div class="pb-ph-meta">'
                + (f'<div><b>门槛/预算：</b>{_render_inline_md(it.get("threshold"), known_eids)}</div>' if it.get("threshold") else "")
                + (f'<div><b>验收指标：</b>{_render_inline_md(it.get("kpi"), known_eids)}</div>' if it.get("kpi") else "")
                + f'</div></div>'
                for it in tl_items
            )
            pb_parts.append(f'<div id="pb-how" class="pb-block"><h3 class="pb-h3">4.1 可落地执行蓝图（从战略到底层动作）</h3>{tl_html}<div class="pb-phase-grid">{h_cards}</div></div>')

        if pb.get("benchmark_teardowns"):
            pb_toc_items.append(("pb-bench", "4.2 标杆正反拆解"))
            b_rows = "".join(
                f'<tr><td class="pb-ent"><b>{_esc(it.get("entity"))}</b>'
                + (f' {_render_inline_md(it.get("cite"), known_eids)}' if it.get("cite") else "")
                + f'</td><td>{_render_inline_md(it.get("what_they_built") or "", known_eids)}</td>'
                f'<td>{_render_inline_md(it.get("outcome") or "", known_eids)}</td>'
                f'<td class="pb-ok">{_render_inline_md(it.get("transferable") or "", known_eids)}</td>'
                f'<td class="pb-no">{_render_inline_md(it.get("non_transferable") or "", known_eids)}</td></tr>'
                for it in pb["benchmark_teardowns"][:6]
            )
            pb_parts.append(
                f'<div id="pb-bench" class="pb-block"><h3 class="pb-h3">4.2 市场标杆正反拆解矩阵（可抄 vs 不可抄）</h3>'
                f'<div class="panel tbl-panel"><div class="tbl-scroll"><table>'
                f'<thead><tr><th>标杆案例</th><th>建了什么</th><th>真实结果</th><th>可复制机制</th><th>不可复制基因 / 陷阱</th></tr></thead>'
                f'<tbody>{b_rows}</tbody></table></div></div></div>'
            )

        if pb.get("solution_stress_test"):
            pb_toc_items.append(("pb-stress", "4.3 方案自毁审计"))
            st_cls = {"真壁垒": "ok", "阶段性窗口": "warn", "易被击穿": "bad"}
            st_items = pb["solution_stress_test"][:5]
            c_ok = sum(1 for x in st_items if str(x.get("verdict") or "") == "真壁垒")
            c_bad = sum(1 for x in st_items if str(x.get("verdict") or "") == "易被击穿")
            c_warn = max(0, len(st_items) - c_ok - c_bad)
            tot_st = max(1, len(st_items))
            dur_bar_html = (
                f'<div class="pb-dur-box">'
                f'<div class="pb-dur-hd"><span>护城河耐久性分布（共 {len(st_items)} 项关键杠杆）</span>'
                f'<span class="pb-dur-leg"><i class="ok"></i>真壁垒 {c_ok} · <i class="warn"></i>阶段性窗口 {c_warn} · <i class="bad"></i>易被击穿 {c_bad}</span></div>'
                f'<div class="pb-dur-bar">'
                + (f'<span class="dur-seg ok" style="width:{c_ok / tot_st * 100:.1f}%">{c_ok}</span>' if c_ok else "")
                + (f'<span class="dur-seg warn" style="width:{c_warn / tot_st * 100:.1f}%">{c_warn}</span>' if c_warn else "")
                + (f'<span class="dur-seg bad" style="width:{c_bad / tot_st * 100:.1f}%">{c_bad}</span>' if c_bad else "")
                + f'</div></div>'
            )
            s_cards = "".join(
                f'<div class="pb-stress">'
                f'<div class="pb-st-hd"><b>{_render_inline_md(it.get("moat_or_lever") or "", known_eids)}</b>'
                f'<span class="pb-pill pb-pill-{st_cls.get(str(it.get("verdict") or ""), "warn")}">{_esc(it.get("verdict") or "阶段性窗口")}</span></div>'
                f'<div class="pb-st-cols">'
                f'<div><span class="pb-mini ok">成立依据</span><p>{_render_inline_md(it.get("why_it_holds") or "", known_eids)}</p></div>'
                f'<div><span class="pb-mini bad">击穿路径（自毁检验）</span><p>{_render_inline_md(it.get("how_it_breaks") or "", known_eids)}</p></div>'
                f'</div></div>'
                for it in st_items
            )
            pb_parts.append(f'<div id="pb-stress" class="pb-block"><h3 class="pb-h3">4.3 方案自毁审计（凭什么它是真护城河 / 最优解？）</h3>{dur_bar_html}<div class="pb-stress-list">{s_cards}</div></div>')

        if pb.get("white_space_plays"):
            pb_toc_items.append(("pb-ws", "4.4 非共识白地打法"))
            w_cards = "".join(
                f'<div class="pb-ws">'
                f'<div class="pb-ws-t">{_render_inline_md(it.get("title") or "", known_eids)}</div>'
                f'<div class="pb-ws-r"><b>主流盲区：</b>{_render_inline_md(it.get("consensus_blindspot") or "", known_eids)}</div>'
                f'<div class="pb-ws-r"><b>具体打法：</b>{_render_inline_md(it.get("play") or "", known_eids)}</div>'
                f'<div class="pb-ws-r"><b>早期信号：</b>{_render_inline_md(it.get("early_signal") or "", known_eids)}</div>'
                + (f'<div class="pb-ws-risk"><b>关键风险：</b>{_render_inline_md(it.get("risk") or "", known_eids)}</div>' if it.get("risk") else "")
                + f'</div>'
                for it in pb["white_space_plays"][:4]
            )
            pb_parts.append(f'<div id="pb-ws" class="pb-block"><h3 class="pb-h3">4.4 非共识白地打法（市场尚未充分定价的机会）</h3><div class="pb-ws-grid">{w_cards}</div></div>')

        fs = pb.get("future_scenarios") if isinstance(pb.get("future_scenarios"), dict) else {}
        if fs.get("scenarios") or fs.get("no_regret_moves") or fs.get("early_warnings"):
            pb_toc_items.append(("pb-future", "4.5 未来情景与哨兵"))
            sc_items = [it for it in (fs.get("scenarios") or [])[:3] if isinstance(it, dict)]
            prob_bar_html = ""
            if sc_items:
                p_vals = [_parse_prob_pct(it.get("probability")) for it in sc_items]
                if all(v is None for v in p_vals):
                    p_vals = [100.0 / len(sc_items)] * len(sc_items)
                else:
                    known_sum = sum(v for v in p_vals if v is not None)
                    miss_n = sum(1 for v in p_vals if v is None)
                    fill_v = max(5.0, (100.0 - known_sum) / miss_n) if miss_n else 0.0
                    p_vals = [fill_v if v is None else v for v in p_vals]
                p_tot = max(1.0, sum(p_vals))
                p_cls = ("sc-a", "sc-b", "sc-c")
                segs = "".join(
                    f'<span class="prob-seg {p_cls[i % 3]}" style="width:{p_vals[i] / p_tot * 100:.1f}%">{int(round(p_vals[i]))}%</span>'
                    for i in range(len(sc_items))
                )
                legs = "".join(
                    f'<span><i class="{p_cls[i % 3]}"></i>{_esc(str(sc_items[i].get("name") or "")[:18])} ({int(round(p_vals[i]))}%)</span>'
                    for i in range(len(sc_items))
                )
                prob_bar_html = f'<div class="pb-prob-box"><div class="pb-prob-bar">{segs}</div><div class="pb-prob-leg">{legs}</div></div>'
            sc_cards = "".join(
                f'<div class="pb-sc">'
                f'<div class="pb-sc-hd"><b>{_esc(it.get("name"))}</b>'
                + (f'<span class="pb-prob">{_esc(it.get("probability"))}</span>' if it.get("probability") else "")
                + f'</div>'
                f'<div class="pb-ws-r"><b>触发变量：</b>{_render_inline_md(it.get("trigger") or "", known_eids)}</div>'
                f'<div class="pb-ws-r"><b>格局演化：</b>{_render_inline_md(it.get("winners_losers") or "", known_eids)}</div>'
                f'<div class="pb-ws-r"><b>应对策略：</b>{_render_inline_md(it.get("response") or "", known_eids)}</div>'
                f'</div>'
                for it in sc_items
            )
            nr_html = (
                f'<div class="pb-nr"><b>全情景无悔动作：</b>'
                f'<ul>{"".join(f"<li>{_render_inline_md(x, known_eids)}</li>" for x in (fs.get("no_regret_moves") or [])[:4])}</ul></div>'
                if fs.get("no_regret_moves") else ""
            )
            ew_items = [w for w in (fs.get("early_warnings") or [])[:5] if isinstance(w, dict) and w.get("signal")]
            ew_cards = "".join(
                f'<div class="ew-card">'
                f'<div class="ew-sig"><span class="ew-dot"></span><b>{_render_inline_md(w.get("signal") or "", known_eids)}</b></div>'
                f'<div class="ew-thr"><span>红线阈值</span>{_render_inline_md(w.get("threshold") or "", known_eids)}</div>'
                f'<div class="ew-act"><b>转向动作：</b>{_render_inline_md(w.get("action") or "", known_eids)}</div>'
                f'</div>'
                for w in ew_items
            )
            ew_html = (
                f'<div class="ew-wrap"><div class="panel-hd" style="padding:4px 0 10px">可公开盯盘的早期预警哨兵（红线仪表卡）</div>'
                f'<div class="ew-grid">{ew_cards}</div></div>'
                if ew_cards else ""
            )
            pb_parts.append(
                f'<div id="pb-future" class="pb-block"><h3 class="pb-h3">4.5 未来 2–5 年多情景推演与预警哨兵</h3>'
                + prob_bar_html
                + (f'<div class="pb-sc-grid">{sc_cards}</div>' if sc_cards else "")
                + nr_html + ew_html + f'</div>'
            )

        playbook_sec_html = (
            f'<section id="sec-playbook" class="sec pb-sec">'
            f'<h2><span class="sec-no">04</span>深度解决方案、标杆拆解与未来推演</h2>'
            + arch_visual_html
            + "".join(pb_parts)
            + f'</section>'
        )

    hyp_meter = _hyp_confidence_meter_html(hyps)
    hyp_cards = []
    for h in hyps:
        lb, fg, bg = status_badge.get(_effective_hyp_status(h), ("待核验", "#64748b", "rgba(100,116,139,.12)"))
        sup_links = " ".join(_render_inline_md(f"[{x}]", known_eids) for x in (h.get("supporting") or [])) or "无"
        ref_links = " ".join(_render_inline_md(f"[{x}]", known_eids) for x in (h.get("refuting") or [])) or "无"
        revs_html = ""
        if h.get("revisions"):
            revs_list = "".join(
                f"<li><b>第{r.get('round')}轮</b>：{_esc(st_zh.get(str(r.get('prev_status') or ''), r.get('prev_status')))}({r.get('prev_conf')}%) → "
                f"<b>{_esc(st_zh.get(str(r.get('new_status') or ''), r.get('new_status')))}({r.get('new_conf')}%)</b> — {_render_inline_md(_clean_reader_label(r.get('reason')), known_eids)}</li>"
                for r in h["revisions"]
            )
            revs_html = (
                f'<details class="rev-acc"><summary>'
                f'判断修正与核验记录（共 {len(h["revisions"])} 轮 · 点击展开）'
                f'</summary><ul>{revs_list}</ul></details>'
            )
        rb_html = ""
        if h.get("risk_boundaries"):
            if len(h["risk_boundaries"]) == 1:
                rb_body = _format_structured_blocks(h["risk_boundaries"][0], known_eids)
            else:
                rb_body = '<ul class="fmt-list">' + "".join(f"<li>{_render_inline_md(x, known_eids)}</li>" for x in h["risk_boundaries"]) + "</ul>"
            rb_html = f'<div class="rb-box"><b>风险边界：</b>{rb_body}</div>'
        hyp_cards.append(
            f'<div class="h-card">'
            f'<div class="h-hd"><span class="hid">{_esc(h.get("id"))}</span>'
            f'<span class="pill" style="color:{fg};background:{bg}">{lb} · {int(h.get("confidence") or 0)}%</span>'
            f'<span class="meta">独立质疑：{int(h.get("red_team_rounds") or 0)} 轮 · 核验结果：{_esc(verdict_zh.get(str(h.get("verdict") or "pending"), h.get("verdict")))}</span></div>'
            f'<div class="stmt">{_format_structured_blocks(h.get("statement"), known_eids, clean_scratchpad=True)}</div>'
            f'<div class="h-sub"><b>决胜观测点：</b>{_render_inline_md(h.get("crux") or "—", known_eids)}</div>'
            f'<div class="h-sub"><b>支撑证据：</b>{sup_links} &nbsp;|&nbsp; <b>反方证据：</b>{ref_links}</div>'
            f'{rb_html}{revs_html}</div>'
        )
    hyp_sec_html = (
        f'<section id="sec-hyps" class="sec">'
        f'<h2><span class="sec-no">附录 A</span>核心判断与争议核验</h2>'
        f'<details class="app-acc" id="acc-hyps"><summary>展开查看全部 {len(hyps)} 条核心判断的置信度标尺与核验演进（默认折叠，正文已提炼全部结论）</summary>'
        f'<div style="margin-top:12px">{hyp_meter}{"".join(hyp_cards) or "<div class=\"panel\">暂无假设记录。</div>"}</div>'
        f'</details></section>'
    )

    sorted_dirs = sorted(
        dirs,
        key=lambda x: (str(x.get("parent_id") or x.get("id") or ""), int(x.get("depth") or 1), -float(x.get("uct_score") or 0)),
    )
    dir_rows = "".join(
        f"<tr><td class='mono'>{_esc(d.get('id'))}</td>"
        f"<td>{'<span class=\"tree-br\">↳ [L' + str(int(d.get('depth') or 2)) + ']</span> ' if int(d.get('depth') or 1) >= 2 or d.get('parent_id') else ''}{_esc(re.sub(r'^M\d+(?:-L\d+[a-z]?)?\s*[:：\-]?\s*', '', str(d.get('title') or ''), flags=re.I))}"
        + (f" <span class='muted'>(隶属 {_esc(d.get('parent_id'))})</span>" if d.get("parent_id") else "")
        + f"</td>"
        f"<td><span class='dst dst-{_esc(d.get('status'))}'>{_esc(dir_status_zh.get(str(d.get('status') or ''), d.get('status')))}</span></td>"
        f"<td><div class='uct-cell'><div class='uct-bar'><i style='width:{min(100, int(round(float(d.get('uct_score') or 0) / 3.2 * 100)))}%'></i></div><span>{_prio_zh(float(d.get('uct_score') or 0))}</span></div></td>"
        f"<td class='num'>{int(d.get('t1_hits') or 0)}</td><td class='num'>{int(d.get('contradictions_found') or 0)}</td>"
        f"<td>{_render_inline_md(d.get('rationale') or '—', known_eids)}</td></tr>"
        for d in sorted_dirs
    )
    dir_sec_html = (
        f'<section id="sec-dirs" class="sec">'
        f'<h2><span class="sec-no">附录 B</span>调研范围与议题取舍</h2>'
        f'<details class="app-acc"><summary>展开查看全部 {len(sorted_dirs)} 个调研议题的覆盖范围与取舍说明</summary>'
        f'<div class="panel tbl-panel" style="margin:10px 0 0"><div class="tbl-scroll">'
        f'<table><thead><tr><th>编号</th><th>调研议题</th><th>状态</th><th>深入优先级</th><th>一手实证</th><th>争议点</th><th>取舍说明</th></tr></thead>'
        f'<tbody>{dir_rows or "<tr><td colspan=\"7\">暂无议题记录</td></tr>"}</tbody></table></div></div>'
        f'</details></section>'
    )

    ev_rows = "".join(
        f"<tr id='ev-{_esc(e.get('id'))}' data-tier='{_esc(e.get('tier'))}'>"
        f"<td class='mono'>[{_esc(e.get('id'))}]</td>"
        f"<td><span class='tier tier-{_esc(e.get('tier'))}'>{_esc(tier_zh.get(str(e.get('tier') or ''), e.get('tier')))}</span></td>"
        f"<td>{_render_inline_md(e.get('claim'), known_eids)}" + (f"<div class='quote'>“{_esc(e.get('quote'))}”</div>" if e.get("quote") else "") + "</td>"
        f"<td class='muted nowrap'>{_esc(e.get('published_at') or '—')}</td>"
        f"<td>" + (f"<a class='src-link' href='{_esc(e.get('url'))}' target='_blank' rel='noopener'>{_esc(e.get('title') or e.get('host'))}</a>" if str(e.get("url") or "").startswith("http") else _esc(e.get("title") or "—")) + "</td></tr>"
        for e in evs
    )
    ev_sec_html = (
        f'<section id="sec-ev" class="sec">'
        f'<h2><span class="sec-no">附录 C</span>完整来源资料库（点击标题直达原文）</h2>'
        f'<details class="app-acc" id="acc-ev"><summary>展开检索全部 {len(evs)} 条完整来源资料库（点击正文 [E#] 引用会自动展开并定位）</summary>'
        f'<div style="margin-top:12px">'
        f'<div class="ev-filter">'
        f'<button type="button" class="rbtn on" data-ft="ALL">全部 ({len(evs)})</button>'
        f'<button type="button" class="rbtn" data-ft="T1">一手实证 ({sum(1 for e in evs if e.get("tier")=="T1")})</button>'
        f'<button type="button" class="rbtn" data-ft="T2">二级参考 ({sum(1 for e in evs if e.get("tier")=="T2")})</button>'
        f'<button type="button" class="rbtn" data-ft="T3">背景线索 ({sum(1 for e in evs if e.get("tier")=="T3")})</button>'
        f'<input type="search" class="ev-search" id="ev-q" placeholder="检索证据关键词 / 域名 / E#…">'
        f'</div>'
        f'<div class="panel tbl-panel"><div class="tbl-scroll">'
        f'<table id="ev-table"><thead><tr><th>编号</th><th>可信等级</th><th>核心事实与摘录</th><th>时间</th><th>来源</th></tr></thead>'
        f'<tbody>{ev_rows or "<tr><td colspan=\"5\">暂无证据记录</td></tr>"}</tbody></table></div></div>'
        f'</div></details></section>'
    )

    q_row_list = []
    for q in sorted(qs, key=lambda x: (0 if x.get("status") == "open" else 1, -int(x.get("priority") or 0))):
        q_cls = "deep_dive" if q.get("status") == "answered" else "candidate"
        q_eids = " ".join(_render_inline_md("[" + str(eid) + "]", known_eids) for eid in (q.get("evidence_ids") or []))
        q_prio_lbl = "高" if int(q.get("priority") or 5) >= 8 else ("中" if int(q.get("priority") or 5) >= 6 else "低")
        q_row_list.append(
            f"<tr><td class='mono'>{_esc(q.get('id'))}</td><td>{q_prio_lbl}</td>"
            f"<td><span class='dst dst-{q_cls}'>{_esc(q_status_zh.get(str(q.get('status') or ''), q.get('status')))}</span></td>"
            f"<td>{_render_inline_md(q.get('question'), known_eids)}</td>"
            f"<td>{_render_inline_md(_clean_reader_label(q.get('answer_summary') or '—'), known_eids)}"
            + (f"<div class='quote'>来源：{q_eids}</div>" if q_eids else "")
            + f"</td></tr>"
        )
    q_rows = "".join(q_row_list)
    no_q_row = '<tr><td colspan="5">暂无追问记录</td></tr>'
    q_inner = (
        f'<div class="panel tbl-panel" style="margin:10px 0 0"><div class="tbl-scroll">'
        f'<table><thead><tr><th>编号</th><th>重要度</th><th>状态</th><th>追问事项</th><th>核实结论</th></tr></thead>'
        f'<tbody>{q_rows or no_q_row}</tbody></table></div></div>'
    )
    risks_html = (
        f'<section id="sec-q" class="sec">'
        f'<h2><span class="sec-no">附录 D</span>追问核实记录</h2>'
        + (f'<details class="app-acc"><summary>展开查看全部 {len(q_row_list)} 条追问与核实结论</summary>{q_inner}</details>' if q_row_list else q_inner)
        + f'</section>'
    )

    ev_map = {
        str(e.get("id")): {
            "id": str(e.get("id")),
            "tier": str(e.get("tier") or ""),
            "title": str(e.get("title") or e.get("host") or "")[:120],
            "claim": str(e.get("claim") or "")[:280],
            "url": str(e.get("url") or "")[:400],
            "host": str(e.get("host") or "")[:80],
        }
        for e in evs if e.get("id")
    }
    ev_map_json = json.dumps(ev_map, ensure_ascii=False).replace("</", "<\\/")

    md_lines = [
        f"# {rpt_title}",
        f"> **{brief.get('headline') or rpt_title}**",
        f"> {brief.get('executive_summary') or _clean_reader_label(rpt_sub)}",
        f"> 可信度：{ev_eval['fitness_score']}/100 ｜ 一手实证：{verified_t1_n}/{ev_eval['evidence_total']} ｜ 第 {int(brain.get('phase') or 1)} 阶段 · 共 {int(brain.get('wave_index') or 1)} 轮 ｜ 独立交叉质疑：{ev_eval['red_team_runs']} 轮",
        "",
        "## 推荐落地路径",
        f"**{rec.get('title') or ''}**：{rec.get('summary') or ''}",
    ]
    for idx, st in enumerate(rec.get("steps") or [], 1):
        md_lines.append(f"{idx}. {st}")
    if brief.get("pitfalls"):
        md_lines.extend(["", "## 最容易踩的坑"])
        for pf in brief["pitfalls"][:4]:
            md_lines.append(f"- **{pf.get('title')}**：{pf.get('why')}（规避：{pf.get('fix')}）")
    md_lines.extend(["", "## 核心假设与裁决"])
    for h in hyps:
        md_lines.append(f"- **{h.get('id')}** [{h.get('status')} · {int(h.get('confidence') or 0)}% · RT {int(h.get('red_team_rounds') or 0)} 轮/{h.get('verdict')}]：{h.get('statement')}")
    md_lines.extend(["", "## 关键 T1 一手证据（Top 15）"])
    for e in [x for x in evs if x.get("tier") == "T1"][:15]:
        u = str(e.get("url") or "")
        link = f"[{e.get('title') or e.get('host') or '来源'}]({u})" if u.startswith("http") else (e.get("title") or "内部来源")
        md_lines.append(f"- [{e.get('id')}] {e.get('claim')} — {link}")
    if brief.get("key_findings"):
        md_lines.extend(["", "## 关键洞察速览"])
        for kf in brief["key_findings"][:6]:
            md_lines.append(f"- **[{kf.get('tag')}] {kf.get('title')}**：{kf.get('detail')}")
    if chapters:
        md_lines.extend(["", "## 深度专题分析"])
        for idx, ch in enumerate(chapters, 1):
            md_lines.append(f"\n### {idx:02d}. {ch.get('title')}")
            if ch.get("lead"):
                md_lines.append(f"> {ch.get('lead')}")
            for sub in (ch.get("subsections") or []):
                md_lines.append(f"\n#### {sub.get('heading')}")
                for pr in (sub.get("paragraphs") or []):
                    md_lines.append(pr)
                for bl in (sub.get("bullets") or []):
                    md_lines.append(f"- {bl}")
            if ch.get("pull_quote"):
                md_lines.append(f"\n> 💡 {ch.get('pull_quote')}")
    if has_playbook:
        md_lines.extend(["", "## 04 深度解决方案、标杆拆解与未来推演"])
        if pb.get("how_to_execute"):
            md_lines.append("### 4.1 可落地执行蓝图")
            for it in pb["how_to_execute"][:4]:
                md_lines.append(f"- **{it.get('phase')} · {it.get('objective')}**（门槛：{it.get('threshold')}｜KPI：{it.get('kpi')}）")
                for a in (it.get("actions") or []):
                    md_lines.append(f"  - {a}")
        if pb.get("benchmark_teardowns"):
            md_lines.append("\n### 4.2 标杆正反拆解")
            for it in pb["benchmark_teardowns"][:6]:
                md_lines.append(f"- **{it.get('entity')}**：{it.get('what_they_built')} → {it.get('outcome')} ｜ 可抄：{it.get('transferable')} ｜ 不可抄：{it.get('non_transferable')}")
        if pb.get("solution_stress_test"):
            md_lines.append("\n### 4.3 方案自毁审计")
            for it in pb["solution_stress_test"][:5]:
                md_lines.append(f"- **[{it.get('verdict')}] {it.get('moat_or_lever')}**：成立：{it.get('why_it_holds')} ｜ 击穿：{it.get('how_it_breaks')}")
        if pb.get("white_space_plays"):
            md_lines.append("\n### 4.4 非共识白地打法")
            for it in pb["white_space_plays"][:4]:
                md_lines.append(f"- **{it.get('title')}**：盲区={it.get('consensus_blindspot')} ｜ 打法={it.get('play')} ｜ 锚点={it.get('early_signal')}")
        fs_md = pb.get("future_scenarios") or {}
        if fs_md.get("scenarios"):
            md_lines.append("\n### 4.5 未来情景推演")
            for it in fs_md["scenarios"][:3]:
                md_lines.append(f"- **{it.get('name')}**（{it.get('probability')}）：{it.get('trigger')} → {it.get('response')}")
    md_export_json = json.dumps("\n".join(md_lines), ensure_ascii=False).replace("</", "<\\/")

    toc_links = []
    if bluf_html:
        toc_links.append(("sec-bluf", "00 30秒拍板", False))
    if visual_map_html:
        toc_links.append(("sec-visual-map", "一图看懂全篇", False))
    if quant_sec_html:
        toc_links.append(("sec-quant", "01 图表与定量", False))
    toc_links.append(("sec-exec", "02 认知纠偏", False))
    if chapters_html:
        toc_links.append(("sec-chapters", f"03 深度专题 ({len(chapters)})", False))
        for cid_t, clbl in chapter_toc_items:
            toc_links.append((cid_t, clbl, True))
    if playbook_sec_html:
        toc_links.append(("sec-playbook", "04 落地与推演", False))
        for pid_t, plbl in pb_toc_items:
            toc_links.append((pid_t, plbl, True))
    toc_links.extend([
        ("sec-hyps", "附录 A · 判断核验", False),
        ("sec-dirs", "附录 B · 议题取舍", False),
        ("sec-ev", f"附录 C · 来源资料 ({len(evs)})", False),
        ("sec-q", f"附录 D · 追问核实 ({len(qs)})", False),
    ])
    toc_html = "".join(
        f'<a class="toc-a{" toc-sub" if is_sub else ""}" href="#{sid}" data-sec="{sid}">{_esc(lbl)}</a>'
        for sid, lbl, is_sub in toc_links
    )
    exec_paras = brief.get("executive_paragraphs") or ([str(brief.get("executive_summary") or "")] if brief.get("executive_summary") else [])
    hero_sum_html = "" if bluf_html else "".join(f'<p class="hero-sum">{_render_inline_md(pr, known_eids)}</p>' for pr in exec_paras if str(pr).strip())
    brief_badge = "AI 主编综合" if brief.get("_source") == "llm" else "结构化摘要"
    default_density = "skim" if len(chapters) >= 3 else "full"

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-density="{default_density}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(rpt_title)}</title>
<style>
:root{{--bg:#faf9f5;--surface:#ffffff;--surface2:#f4f2ec;--ink:#1f1e1c;--ink2:#4d4a44;--mut:#78736a;--bd:#e7e3db;--bd2:#d6d0c4;--acc:#c96442;--acc-soft:rgba(201,100,66,.10);--ok:#0f766e;--ok-soft:rgba(15,118,110,.10);--warn:#b45309;--warn-soft:rgba(217,119,6,.11);--bad:#b91c1c;--bad-soft:rgba(220,38,38,.09);--shadow:0 1px 2px rgba(31,30,28,.04),0 8px 24px rgba(31,30,28,.04);--code-bg:#1b1a17;--code-fg:#f1eee8}}
[data-theme="dark"]{{--bg:#141413;--surface:#1e1e1c;--surface2:#262623;--ink:#f3f1ec;--ink2:#cfcbc2;--mut:#9e998f;--bd:#302f2b;--bd2:#3f3d37;--acc:#e07a56;--acc-soft:rgba(224,122,86,.16);--ok:#2dd4bf;--ok-soft:rgba(45,212,191,.13);--warn:#fbbf24;--warn-soft:rgba(251,191,36,.13);--bad:#f87171;--bad-soft:rgba(248,113,113,.14);--shadow:0 10px 28px rgba(0,0,0,.35);--code-bg:#0d0d0c;--code-fg:#ebe7de}}
*{{box-sizing:border-box}}
html{{scroll-behavior:smooth}}
body{{margin:0;font:15px/1.68 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink);-webkit-font-smoothing:antialiased}}
#read-progress{{position:fixed;top:0;left:0;height:3px;width:0;background:linear-gradient(90deg,var(--acc),var(--ok));z-index:100;transition:width .08s linear}}
.shell{{max-width:1280px;margin:0 auto;padding:28px 24px 80px;display:grid;grid-template-columns:208px minmax(0,1fr);gap:32px;align-items:start}}
.toc{{position:sticky;top:24px;background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:14px 12px;box-shadow:var(--shadow)}}
.toc-hd{{font-size:11px;font-weight:700;letter-spacing:.08em;color:var(--mut);padding:0 8px 8px;text-transform:uppercase}}
.toc-a{{display:block;padding:6px 10px;border-radius:8px;font-size:12.5px;color:var(--ink2);text-decoration:none;border-left:2px solid transparent;margin:2px 0;transition:all .15s}}
.toc-a:hover{{background:var(--surface2);color:var(--ink)}}
.toc-a.on{{background:var(--acc-soft);color:var(--acc);border-left-color:var(--acc);font-weight:650}}
.toc-meta{{margin-top:12px;padding:10px 8px 2px;border-top:1px solid var(--bd);font-size:11.5px;color:var(--mut);line-height:1.5}}
main{{min-width:0}}
.hero{{background:var(--surface);border:1px solid var(--bd);border-radius:18px;padding:28px 30px;box-shadow:var(--shadow);margin-bottom:20px;position:relative;overflow:hidden}}
.hero::before{{content:"";position:absolute;top:0;left:0;right:0;height:4px;background:linear-gradient(90deg,var(--acc),#d97706,var(--ok))}}
.eyebrow{{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px}}
.tag{{display:inline-flex;align-items:center;padding:3px 9px;border-radius:999px;font-size:11.5px;font-weight:700;background:var(--acc-soft);color:var(--acc)}}
.tag.ok{{background:var(--ok-soft);color:var(--ok)}}
.tag.mut{{background:var(--surface2);color:var(--mut)}}
h1{{margin:0;font-size:28px;line-height:1.28;letter-spacing:-.02em;font-weight:800;font-family:Georgia,"Songti SC","STSong",serif}}
.hero-title-sub{{margin:8px 0 0;font-size:13.5px;color:var(--mut)}}
.hero-sum{{margin:14px 0 0;font-size:15.5px;line-height:1.72;color:var(--ink2);max-width:74ch}}
.rpt-actions{{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:18px}}
.rbtn{{padding:7px 13px;border-radius:9px;border:1px solid var(--bd2);background:var(--surface);color:var(--ink);font-size:12.5px;font-weight:600;cursor:pointer;transition:all .15s}}
.rbtn:hover{{border-color:var(--acc);color:var(--acc)}}
.rbtn.on{{background:var(--acc);border-color:var(--acc);color:#fff}}
.kpis{{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin-bottom:26px}}
.kpi{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:15px 16px;box-shadow:var(--shadow)}}
.kpi .k{{font-size:11.5px;color:var(--mut);font-weight:600}}
.kpi .v{{font-size:23px;font-weight:800;margin-top:5px;letter-spacing:-.02em;font-variant-numeric:tabular-nums;color:var(--ink)}}
.kpi .v.acc{{color:var(--acc)}}
.sec{{margin-bottom:34px;scroll-margin-top:20px}}
h2{{margin:0 0 14px;font-size:19px;font-weight:800;display:flex;align-items:center;gap:10px;letter-spacing:-.01em}}
.sec-no{{font-size:12px;font-weight:800;color:var(--acc);background:var(--acc-soft);padding:2px 8px;border-radius:7px;font-variant-numeric:tabular-nums}}
.sub-hd{{font-size:14px;font-weight:750;color:var(--ink2);margin:18px 0 10px}}
.rec-card{{background:linear-gradient(135deg,var(--surface),var(--surface2));border:1px solid var(--bd2);border-left:4px solid var(--ok);border-radius:16px;padding:20px 22px;box-shadow:var(--shadow)}}
.rec-eyebrow{{font-size:11px;font-weight:800;letter-spacing:.1em;color:var(--ok);margin-bottom:6px}}
.rec-title{{font-size:18px;font-weight:800;margin-bottom:6px}}
.rec-sum{{margin:0;color:var(--ink2);font-size:14.5px}}
.rec-steps{{margin:14px 0 0;padding-left:20px;display:grid;gap:7px;font-size:14px}}
.pf-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}}
.pf-card{{background:var(--surface);border:1px solid var(--bd);border-top:3px solid var(--warn);border-radius:14px;padding:15px 16px;box-shadow:var(--shadow)}}
.pf-num{{font-size:11px;font-weight:800;color:var(--warn);text-transform:uppercase;letter-spacing:.05em}}
.pf-title{{font-weight:750;font-size:14.5px;margin:4px 0 6px}}
.pf-why{{font-size:13px;color:var(--ink2);line-height:1.6}}
.pf-fix{{margin-top:8px;padding-top:8px;border-top:1px dashed var(--bd);font-size:12.5px;color:var(--ok)}}
.panel{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:16px 18px;margin-bottom:14px;box-shadow:var(--shadow)}}
.tbl-panel{{padding:0;overflow:hidden}}
.panel-hd{{font-size:14px;font-weight:750;margin-bottom:12px}}
.tbl-scroll{{overflow-x:auto}}
.chart-card{{background:#ffffff;border:1px solid var(--bd);border-radius:14px;padding:12px;margin-bottom:14px;box-shadow:var(--shadow)}}
[data-theme="dark"] .chart-card{{background:#f8fafc}}
.svg-wrap{{overflow-x:auto}}.svg-wrap svg{{max-width:100%;height:auto;display:block;margin:0 auto}}
.cm-box{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:16px 18px;margin-bottom:14px;box-shadow:var(--shadow)}}
.cm-hd{{font-size:12.5px;font-weight:700;color:var(--mut);margin-bottom:12px}}
.cm-row{{display:grid;grid-template-columns:46px minmax(120px,1.2fr) minmax(120px,1fr) 92px;gap:12px;align-items:center;padding:6px 0;border-bottom:1px solid var(--bd)}}
.cm-row:last-child{{border-bottom:0}}
.cm-id{{font-weight:800;font-size:12.5px;color:var(--ink)}}
.cm-stmt{{font-size:12.5px;color:var(--ink2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.cm-track{{height:8px;background:var(--surface2);border-radius:999px;overflow:hidden}}
.cm-fill{{height:100%;border-radius:999px}}
.cm-val{{font-size:12.5px;font-weight:750;text-align:right;font-variant-numeric:tabular-nums}}
.cm-val span{{font-size:11px;font-weight:600;opacity:.85;margin-left:3px}}
.h-card{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:18px 20px;margin-bottom:12px;box-shadow:var(--shadow)}}
.h-hd{{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px}}
.hid{{font-weight:800;font-size:14px}}
.pill{{font-size:12px;font-weight:700;padding:2px 9px;border-radius:999px}}
.meta{{font-size:12px;color:var(--mut);margin-left:auto}}
.stmt{{font-weight:700;font-size:15.5px;margin:4px 0 8px;line-height:1.5}}
.h-sub{{font-size:13px;color:var(--ink2);margin-top:5px}}
.rb-box{{margin-top:10px;background:var(--warn-soft);border-left:3px solid var(--warn);border-radius:8px;padding:10px 12px;font-size:13px;color:var(--ink);line-height:1.62}}
.rev-acc,.calc-acc{{margin-top:10px;background:var(--surface2);border:1px solid var(--bd);border-radius:10px;padding:8px 12px;font-size:12.5px}}
.rev-acc summary,.calc-acc summary{{cursor:pointer;font-weight:650;color:var(--ink2);list-style:none;display:flex;align-items:center;gap:8px}}
.rev-acc summary::-webkit-details-marker,.calc-acc summary::-webkit-details-marker{{display:none}}
.rev-acc summary::before,.calc-acc summary::before{{content:"▸";color:var(--acc);transition:transform .15s}}
.rev-acc[open] summary::before,.calc-acc[open] summary::before{{transform:rotate(90deg)}}
.rev-acc ul{{margin:8px 0 2px;padding-left:18px;display:grid;gap:5px;color:var(--ink2)}}
.calc-tag{{display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;border-radius:50%;background:var(--ok-soft);color:var(--ok);font-size:11px;font-weight:800}}
.acc-hint{{margin-left:auto;font-size:11.5px;color:var(--mut);font-weight:500}}
pre{{margin:10px 0 2px;background:var(--code-bg);color:var(--code-fg);padding:12px 14px;border-radius:9px;overflow:auto;font:12px/1.55 ui-monospace,SFMono-Regular,Consolas,monospace;max-height:360px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{padding:10px 12px;border-bottom:1px solid var(--bd);text-align:left;vertical-align:top}}
th{{background:var(--surface2);font-weight:700;font-size:12px;color:var(--ink2);white-space:nowrap}}
tr:last-child td{{border-bottom:0}}
.mono{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;white-space:nowrap}}
.num{{font-variant-numeric:tabular-nums;text-align:right}}
.muted{{color:var(--mut)}}.nowrap{{white-space:nowrap}}
.tree-br{{display:inline-block;padding:1px 6px;border-radius:5px;background:var(--surface2);color:var(--mut);font-size:11px;font-weight:700}}
.uct-cell{{display:flex;align-items:center;gap:8px;min-width:96px;font-variant-numeric:tabular-nums;font-size:12px}}
.uct-bar{{flex:1;height:5px;background:var(--surface2);border-radius:999px;overflow:hidden}}
.uct-bar i{{display:block;height:100%;background:linear-gradient(90deg,var(--ok),var(--acc))}}
.tier,.dst{{display:inline-block;padding:2px 7px;border-radius:6px;font-size:11px;font-weight:700;white-space:nowrap}}
.tier-T1{{background:var(--ok-soft);color:var(--ok)}}
.tier-T2{{background:var(--warn-soft);color:var(--warn)}}
.tier-T3{{background:var(--surface2);color:var(--mut)}}
.dst-deep_dive{{background:var(--ok-soft);color:var(--ok)}}
.dst-pruned{{background:var(--bad-soft);color:var(--bad)}}
.dst-light_scan,.dst-candidate{{background:var(--surface2);color:var(--ink2)}}
.quote{{font-size:12px;color:var(--mut);margin-top:4px;font-style:italic;border-left:2px solid var(--bd2);padding-left:8px}}
code{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.9em;background:var(--surface2);padding:1px 5px;border-radius:5px;color:var(--acc)}}
a.src-link{{color:var(--acc);text-decoration:none;font-weight:500}}
a.src-link:hover{{text-decoration:underline}}
a.cite{{display:inline-block;padding:0 5px;margin:0 1px;border-radius:5px;background:var(--acc-soft);color:var(--acc);font-size:11.5px;font-weight:700;text-decoration:none;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;vertical-align:baseline}}
a.cite:hover{{background:var(--acc);color:#fff}}
tr.ev-flash{{animation:evflash 2s ease}}
@keyframes evflash{{0%,20%{{background:var(--acc-soft)}}100%{{background:transparent}}}}
.ev-filter{{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 12px}}
.ev-search{{flex:1;min-width:190px;max-width:340px;padding:7px 11px;border-radius:9px;border:1px solid var(--bd2);background:var(--surface);color:var(--ink);font-size:12.5px;outline:none}}
.ev-search:focus{{border-color:var(--acc)}}
#cite-pop{{position:fixed;display:none;max-width:360px;z-index:200;background:var(--surface);border:1px solid var(--bd2);border-radius:12px;padding:12px 14px;box-shadow:0 14px 36px rgba(0,0,0,.22);font-size:12.5px;line-height:1.55}}
#cite-pop .cp-hd{{display:flex;align-items:center;gap:6px;margin-bottom:5px;font-weight:750}}
#cite-pop .cp-t{{font-size:11.5px;color:var(--mut);margin-top:6px}}
@media(max-width:980px){{.shell{{grid-template-columns:1fr;padding:18px 14px 64px}}.toc{{position:static;display:flex;flex-wrap:wrap;gap:4px;align-items:center}}.toc-hd,.toc-meta{{display:none}}.toc-a{{border-left:0;margin:0}}.kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}}.cm-row{{grid-template-columns:44px 1fr 78px}}.cm-track{{display:none}}}}
.toc-sub{{padding-left:20px;font-size:11.5px;color:var(--mut)}}
.kf-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-bottom:16px}}
.kf-card{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:16px 18px;box-shadow:var(--shadow);display:flex;flex-direction:column;gap:6px}}
.kf-tag{{font-size:11px;font-weight:750;color:var(--acc);letter-spacing:.04em;text-transform:uppercase}}
.kf-title{{font-size:15px;font-weight:750;line-height:1.4;color:var(--ink)}}
.kf-detail{{font-size:13.5px;line-height:1.68;color:var(--ink2)}}
.chapter{{background:var(--surface);border:1px solid var(--bd);border-radius:18px;padding:26px 30px;margin-bottom:18px;box-shadow:var(--shadow);scroll-margin-top:20px}}
.ch-hd{{margin-bottom:8px}}
.ch-kicker{{display:inline-block;padding:3px 9px;border-radius:999px;font-size:11px;font-weight:800;letter-spacing:.07em;background:var(--acc-soft);color:var(--acc);text-transform:uppercase}}
.ch-title{{margin:0 0 12px;font-size:21px;line-height:1.35;font-weight:800;color:var(--ink);font-family:Georgia,"Songti SC","STSong",serif;letter-spacing:-.015em}}
.ch-lead{{padding:12px 16px;border-left:3px solid var(--ok);background:var(--ok-soft);border-radius:0 10px 10px 0;font-size:14.5px;line-height:1.72;color:var(--ink);margin-bottom:18px;max-width:74ch}}
.ch-sub{{margin-top:18px}}
.ch-sub h3{{margin:0 0 9px;font-size:15.5px;font-weight:760;color:var(--ink);padding-bottom:5px;border-bottom:1px dashed var(--bd2)}}
.ch-p{{margin:0 0 13px;font-size:14.8px;line-height:1.86;color:var(--ink2);max-width:72ch;text-align:justify}}
.ch-bullets,.fmt-list{{margin:8px 0 12px;padding-left:20px;display:grid;gap:7px;font-size:14px;line-height:1.7;color:var(--ink2);max-width:72ch}}
.blk-lead{{margin:0 0 8px}}
.pull-quote{{margin:18px 0 4px;padding:14px 20px;border-left:4px solid var(--acc);background:var(--acc-soft);border-radius:0 12px 12px 0;font-size:15.5px;font-weight:650;line-height:1.68;color:var(--ink);font-family:Georgia,"Songti SC","STSong",serif}}
@media(max-width:980px){{.chapter{{padding:20px 18px}}}}
.app-divider{{margin:42px 0 22px;padding:14px 18px;border-radius:12px;border:1px solid var(--bd2);background:var(--surface2);display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap}}
.app-divider span{{font-size:14px;font-weight:800;color:var(--ink);letter-spacing:.02em}}
.app-divider small{{font-size:12px;color:var(--mut)}}
.app-acc{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:11px 16px;box-shadow:var(--shadow)}}
.app-acc summary{{cursor:pointer;font-size:13.5px;font-weight:700;color:var(--ink2);list-style:none;display:flex;align-items:center;gap:8px}}
.app-acc summary::-webkit-details-marker{{display:none}}
.app-acc summary::before{{content:"▸";color:var(--acc);transition:transform .15s}}
.app-acc[open] summary::before{{transform:rotate(90deg)}}
.bluf-card{{margin:18px 0 20px;background:var(--surface);border:1.5px solid var(--acc);border-radius:18px;padding:20px 24px;box-shadow:var(--shadow);scroll-margin-top:20px}}
.bluf-eyebrow{{font-size:11px;font-weight:800;letter-spacing:.09em;color:var(--acc);text-transform:uppercase;margin-bottom:6px}}
.bluf-verdict{{font-size:19px;font-weight:800;line-height:1.42;color:var(--ink);font-family:Georgia,"Songti SC","STSong",serif}}
.bluf-proofs{{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}}
.bluf-proof{{padding:4px 10px;border-radius:999px;font-size:12px;font-weight:600;background:var(--surface2);color:var(--ink2);border:1px solid var(--bd)}}
.bluf-grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:14px}}
.bluf-col{{border-radius:12px;padding:12px 14px;border:1px solid var(--bd);font-size:13px;line-height:1.6}}
.bluf-col ul{{margin:6px 0 0;padding-left:18px;display:grid;gap:4px}}
.bluf-col p{{margin:6px 0 0;color:var(--ink2)}}
.bluf-do{{background:var(--ok-soft)}}.bluf-cut{{background:var(--bad-soft)}}.bluf-bet{{background:var(--acc-soft)}}
.bluf-cl{{font-size:11.5px;font-weight:800;letter-spacing:.04em;color:var(--ink)}}
.pb-block{{margin-top:24px;scroll-margin-top:20px}}
.pb-h3{{margin:0 0 12px;font-size:16.5px;font-weight:780;color:var(--ink);display:flex;align-items:center;gap:8px}}
.pb-phase-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}}
.pb-phase{{background:var(--surface);border:1px solid var(--bd);border-top:3px solid var(--acc);border-radius:14px;padding:16px 18px;box-shadow:var(--shadow);display:flex;flex-direction:column;gap:8px}}
.pb-ph-tag{{font-size:11px;font-weight:800;color:var(--acc);letter-spacing:.04em;text-transform:uppercase}}
.pb-ph-obj{{font-size:14.5px;font-weight:750;color:var(--ink);line-height:1.45}}
.pb-list{{margin:0;padding-left:18px;font-size:13px;line-height:1.62;color:var(--ink2);display:grid;gap:5px}}
.pb-ph-meta{{margin-top:auto;padding-top:8px;border-top:1px dashed var(--bd2);font-size:12px;color:var(--mut);display:grid;gap:3px}}
.pb-ent{{white-space:nowrap}}.pb-ok{{color:var(--ok)}}.pb-no{{color:var(--ink2)}}
.pb-stress-list{{display:grid;gap:12px}}
.pb-stress{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:15px 18px;box-shadow:var(--shadow)}}
.pb-st-hd{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;font-size:14.5px;color:var(--ink)}}
.pb-pill{{padding:3px 10px;border-radius:999px;font-size:11.5px;font-weight:800;white-space:nowrap}}
.pb-pill-ok{{background:var(--ok-soft);color:var(--ok)}}.pb-pill-warn{{background:var(--warn-soft);color:var(--warn)}}.pb-pill-bad{{background:var(--bad-soft);color:var(--bad)}}
.pb-st-cols{{display:grid;grid-template-columns:1fr 1fr;gap:12px;font-size:13px;line-height:1.65;color:var(--ink2)}}
.pb-st-cols p{{margin:4px 0 0}}
.pb-mini{{font-size:11px;font-weight:800;letter-spacing:.04em;text-transform:uppercase}}
.pb-mini.ok{{color:var(--ok)}}.pb-mini.bad{{color:var(--bad)}}
.pb-ws-grid,.pb-sc-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}}
.pb-ws,.pb-sc{{background:var(--surface);border:1px solid var(--bd);border-radius:14px;padding:16px 18px;box-shadow:var(--shadow);display:flex;flex-direction:column;gap:7px;font-size:13px;line-height:1.62;color:var(--ink2)}}
.pb-ws-t{{font-size:15px;font-weight:780;color:var(--ink);line-height:1.4}}
.pb-ws-risk{{margin-top:auto;padding-top:6px;border-top:1px dashed var(--bd2);font-size:12px;color:var(--warn)}}
.pb-sc-hd{{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:14.5px;color:var(--ink)}}
.pb-prob{{padding:2px 8px;border-radius:999px;font-size:11px;font-weight:750;background:var(--acc-soft);color:var(--acc);font-variant-numeric:tabular-nums}}
.pb-nr{{margin-top:12px;background:var(--ok-soft);border:1px solid var(--bd);border-left:4px solid var(--ok);border-radius:12px;padding:12px 16px;font-size:13px;line-height:1.65}}
.pb-nr ul{{margin:6px 0 0;padding-left:18px;display:grid;gap:4px}}
.density-seg{{display:inline-flex;border:1px solid var(--bd2);border-radius:10px;overflow:hidden;background:var(--surface2);padding:2px;gap:2px}}
.dseg-btn{{border:0;background:transparent;color:var(--ink2);font-size:12.5px;font-weight:650;padding:5px 11px;border-radius:8px;cursor:pointer;transition:all .14s;white-space:nowrap}}
.dseg-btn.on{{background:var(--surface);color:var(--acc);box-shadow:0 1px 2px rgba(0,0,0,.08)}}
.vm-wrap{{margin:16px 0 22px;background:var(--surface);border:1px solid var(--bd);border-radius:16px;padding:16px 18px;box-shadow:var(--shadow);scroll-margin-top:20px}}
.vm-hd{{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:12px}}
.vm-hd span{{font-size:14.5px;font-weight:800;color:var(--ink)}}
.vm-hd small{{font-size:11.5px;color:var(--mut)}}
.vm-flow{{display:grid;grid-template-columns:1fr auto 1fr auto 1fr auto 1fr;gap:8px;align-items:stretch}}
.vm-arrow{{display:flex;align-items:center;justify-content:center;color:var(--mut);font-size:18px;font-weight:700}}
.vm-node{{display:flex;flex-direction:column;gap:8px;padding:12px 13px;border-radius:12px;border:1px solid var(--bd);text-decoration:none;color:var(--ink2);background:var(--surface2);transition:transform .12s,border-color .12s;min-width:0}}
.vm-node:hover{{transform:translateY(-1px);border-color:var(--acc)}}
.vm-nh{{font-size:12px;font-weight:800;letter-spacing:.03em}}
.vm-ok{{border-top:3px solid var(--ok)}}.vm-ok .vm-nh{{color:var(--ok)}}
.vm-bad{{border-top:3px solid var(--bad)}}.vm-bad .vm-nh{{color:var(--bad)}}
.vm-acc{{border-top:3px solid var(--acc)}}.vm-acc .vm-nh{{color:var(--acc)}}
.vm-mut{{border-top:3px solid var(--warn)}}.vm-mut .vm-nh{{color:var(--warn)}}
.vm-nb ul{{margin:0;padding-left:15px;display:grid;gap:4px;font-size:12px;line-height:1.45}}
.vm-st{{font-size:12px;line-height:1.4;margin-bottom:5px;display:grid;gap:1px}}
.vm-st b{{color:var(--ink);font-size:11.5px}}
.vm-st span{{color:var(--ink2)}}
.vm-prob-row{{display:grid;grid-template-columns:minmax(0,1fr) 56px 32px;gap:6px;align-items:center;font-size:11.5px;margin-bottom:5px}}
.vm-pl{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--ink)}}
.vm-pt{{height:7px;background:var(--bd);border-radius:999px;overflow:hidden;display:block}}
.vm-pt i{{display:block;height:100%;border-radius:999px}}
.vm-pv{{text-align:right;font-weight:750;font-variant-numeric:tabular-nums;color:var(--ink2)}}
.vm-empty{{font-size:12px;color:var(--mut)}}
.ch-chips{{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 6px}}
.ch-chip{{padding:3px 9px;border-radius:999px;font-size:11.5px;font-weight:650;background:var(--surface2);border:1px solid var(--bd);color:var(--ink);font-variant-numeric:tabular-nums}}
.ch-toggle-btn{{display:none;margin-top:8px;padding:6px 12px;border-radius:9px;border:1px solid var(--bd2);background:var(--surface2);color:var(--ink2);font-size:12.5px;font-weight:650;cursor:pointer}}
.ch-toggle-btn:hover{{border-color:var(--acc);color:var(--acc)}}
html[data-density="skim"] .chapter:not(.ch-open) .ch-body-wrap{{display:none}}
html[data-density="skim"] .ch-toggle-btn{{display:inline-flex;align-items:center;gap:4px}}
.pb-timeline{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-bottom:14px}}
.pb-timeline:has(.pb-tl-node:nth-child(5)){{display:flex;align-items:stretch;gap:6px;overflow-x:auto}}
.pb-tl-arrow{{display:flex;align-items:center;color:var(--acc);font-size:18px;font-weight:800;flex-shrink:0}}
.pb-tl-node{{flex:1;min-width:160px;background:var(--surface);border:1px solid var(--bd);border-radius:12px;padding:12px 13px;display:flex;flex-direction:column;gap:4px}}
.pb-tl-num{{width:22px;height:22px;border-radius:999px;background:var(--acc);color:#fff;font-size:11.5px;font-weight:800;display:flex;align-items:center;justify-content:center}}
.pb-tl-ph{{font-size:12.5px;font-weight:800;color:var(--ink)}}
.pb-tl-obj{{font-size:12px;color:var(--ink2);line-height:1.45}}
.pb-tl-bud{{margin-top:auto;font-size:11px;font-weight:650;color:var(--ok);background:var(--ok-soft);padding:3px 8px;border-radius:6px;align-self:flex-start;white-space:normal;word-break:break-word;line-height:1.35}}
.ai-vis-card{{margin:16px 0 22px;background:var(--surface);border:1px solid var(--bd);border-radius:16px;overflow:hidden;box-shadow:var(--shadow)}}
.ai-vis-media{{position:relative;width:100%;height:auto;background:#ffffff;border-bottom:1px solid var(--bd);overflow:hidden}}
.ai-vis-media img{{width:100%;height:auto;display:block;cursor:zoom-in}}
.ai-vis-cap{{padding:14px 18px;display:grid;gap:6px}}
.ai-vis-hd{{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:15px;color:var(--ink)}}
.ai-vis-badge{{font-size:10.5px;font-weight:800;letter-spacing:.05em;padding:2px 8px;border-radius:999px;background:var(--acc-soft);color:var(--acc)}}
.ai-vis-tools{{margin-left:auto;display:flex;align-items:center;gap:6px;flex-wrap:wrap}}
.ai-vis-btn,.ai-vis-dl{{padding:4px 10px;border-radius:8px;border:1px solid var(--bd2);background:var(--surface2);color:var(--ink2);font-size:11.5px;font-weight:650;text-decoration:none;white-space:nowrap;cursor:pointer;line-height:1.4;font-family:inherit}}
.ai-vis-btn:hover,.ai-vis-dl:hover{{border-color:var(--acc);color:var(--acc)}}
#img-lightbox{{position:fixed;inset:0;z-index:300;display:none;align-items:center;justify-content:center;padding:24px;background:rgba(10,12,16,.86);backdrop-filter:blur(4px);cursor:zoom-out}}
#img-lightbox.open{{display:flex}}
#img-lightbox img{{max-width:96vw;max-height:92vh;width:auto;height:auto;border-radius:10px;box-shadow:0 24px 64px rgba(0,0,0,.5);background:#fff}}
#img-lightbox .lb-close{{position:fixed;top:16px;right:20px;border:1px solid rgba(255,255,255,.25);background:rgba(15,23,42,.78);color:#fff;border-radius:999px;padding:6px 14px;font-size:13px;font-weight:700;cursor:pointer}}
.ai-vis-cap p{{margin:0;font-size:13px;color:var(--ink2);line-height:1.55}}
.ai-vis-tags{{display:flex;flex-wrap:wrap;gap:6px;margin-top:2px}}
.ai-vis-tag{{padding:2px 9px;border-radius:999px;font-size:11.5px;font-weight:650;background:var(--surface2);border:1px solid var(--bd);color:var(--ink)}}
.pb-dur-box,.pb-prob-box{{background:var(--surface);border:1px solid var(--bd);border-radius:12px;padding:12px 14px;margin-bottom:12px}}
.pb-dur-hd{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:12.5px;font-weight:700;color:var(--ink);margin-bottom:8px}}
.pb-dur-leg,.pb-prob-leg{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:11.5px;color:var(--ink2)}}
.pb-dur-leg i,.pb-prob-leg i{{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:4px;vertical-align:middle}}
.pb-dur-leg i.ok,.dur-seg.ok{{background:var(--ok)}}.pb-dur-leg i.warn,.dur-seg.warn{{background:var(--warn)}}.pb-dur-leg i.bad,.dur-seg.bad{{background:var(--bad)}}
.pb-dur-bar,.pb-prob-bar{{display:flex;height:22px;border-radius:8px;overflow:hidden;background:var(--surface2);gap:1px}}
.dur-seg,.prob-seg{{display:flex;align-items:center;justify-content:center;color:#fff;font-size:11px;font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap}}
.sc-a{{background:var(--ok)}}.sc-b{{background:var(--acc)}}.sc-c{{background:var(--bad)}}
.pb-prob-leg{{margin-top:8px}}
.ew-wrap{{margin-top:14px}}
.ew-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px}}
.ew-card{{background:var(--surface);border:1px solid var(--bd);border-left:4px solid var(--bad);border-radius:12px;padding:12px 14px;display:flex;flex-direction:column;gap:7px;font-size:12.5px;line-height:1.5}}
.ew-sig{{display:flex;align-items:flex-start;gap:7px;color:var(--ink)}}
.ew-dot{{width:8px;height:8px;border-radius:50%;background:var(--bad);margin-top:5px;flex-shrink:0}}
.ew-thr{{background:var(--bad-soft);color:var(--bad);border-radius:8px;padding:5px 8px;font-size:12px;font-weight:650}}
.ew-thr span{{display:inline-block;margin-right:6px;font-size:10.5px;font-weight:800;text-transform:uppercase;opacity:.85}}
.ew-act{{color:var(--ink2)}}
.kf-compact{{display:grid;gap:8px;margin-bottom:14px}}
.kf-pill-row{{display:flex;align-items:baseline;gap:10px;padding:9px 14px;background:var(--surface);border:1px solid var(--bd);border-radius:10px;font-size:13.5px;line-height:1.5}}
.kf-line{{color:var(--ink);min-width:0}}.kf-d{{color:var(--ink2)}}
.pf-t{{white-space:nowrap;color:var(--warn)}}
@media(max-width:980px){{.bluf-grid,.pb-st-cols{{grid-template-columns:1fr}}.vm-flow{{grid-template-columns:1fr}}.vm-arrow{{display:none}}.pb-timeline:has(.pb-tl-node:nth-child(5)){{flex-direction:column}}.pb-tl-arrow{{display:none}}}}
@media print{{#read-progress,.toc,.rpt-actions,.ev-filter,#cite-pop,.ch-toggle-btn,.ai-vis-tools,#img-lightbox{{display:none!important}}.ch-body-wrap{{display:block!important}}.shell{{display:block;max-width:100%;padding:0}}body{{background:#fff;color:#000}}.hero,.bluf-card,.vm-wrap,.pb-phase,.pb-stress,.pb-ws,.pb-sc,.ew-card,.h-card,.pf-card,.rec-card,.panel,.chart-card{{break-inside:avoid;box-shadow:none}}details.rev-acc,details.calc-acc{{display:block}}}}
</style>
</head>
<body>
<div id="read-progress"></div>
<div class="shell">
  <aside class="toc" aria-label="报告目录">
    <div class="toc-hd">目录导航</div>
    {toc_html}
    <div class="toc-meta">
      <div>综合可信度：<b>{ev_eval['fitness_score']}/100</b></div>
      <div>一手实证：<b>{verified_t1_n}/{ev_eval['evidence_total']}</b></div>
    </div>
  </aside>
  <main>
    <header class="hero">
      <div class="eyebrow">
        <span class="tag">深度调研报告</span>
        <span class="tag ok">{_esc(brief_badge)}</span>
        <span class="tag mut">第 {int(brain.get('phase') or 1)} 阶段 · 共 {int(brain.get('wave_index') or 1)} 轮深挖</span>
      </div>
      <h1>{_render_inline_md(brief.get("headline") or rpt_title, known_eids)}</h1>
      <div class="hero-title-sub">{_esc(rpt_title)} · {_esc(_clean_reader_label(rpt_sub))}</div>
      {hero_sum_html}
      <div class="rpt-actions">
        <div class="density-seg" role="group" aria-label="阅读模式">
          <button type="button" class="dseg-btn{' on' if default_density == 'skim' else ''}" id="btn-mode-skim" data-density="skim">⚡ 3 分钟速览</button>
          <button type="button" class="dseg-btn{' on' if default_density == 'full' else ''}" id="btn-mode-full" data-density="full">📖 完整精读</button>
        </div>
        <button type="button" class="rbtn" id="btn-copy-md">📋 复制 Markdown 汇报版</button>
        <button type="button" class="rbtn" id="btn-theme-toggle">🌓 切换明暗主题</button>
        <button type="button" class="rbtn" id="btn-print-pdf">🖨 打印 / 导出 PDF</button>
      </div>
    </header>
    {bluf_html}
    {visual_map_html}
    {hero_visual_html}
    <div class="kpis">
      <div class="kpi"><div class="k">综合可信度评分</div><div class="v acc">{ev_eval['fitness_score']}</div></div>
      <div class="kpi"><div class="k">一手实证 / 总来源</div><div class="v">{verified_t1_n} / {ev_eval['evidence_total']}</div></div>
      <div class="kpi"><div class="k">深挖进度</div><div class="v">共 {int(brain.get('wave_index') or 1)} 轮</div></div>
      <div class="kpi"><div class="k">议题（深挖 / 放弃）</div><div class="v">{sum(1 for d in dirs if d.get('status')=='deep_dive')} / {sum(1 for d in dirs if d.get('status')=='pruned')}</div></div>
      <div class="kpi"><div class="k">独立质疑 / 修正</div><div class="v">{ev_eval['red_team_runs']} / {ev_eval['revisions_count']}</div></div>
    </div>
    {quant_sec_html}
    {exec_sec_html}
    {chapters_html}
    {playbook_sec_html}
    <div class="app-divider"><span>研究复核与资料溯源附录</span><small>供查验原始依据、核验过程与议题取舍，正文核心结论已在上方完整呈现</small></div>
    {hyp_sec_html}
    {dir_sec_html}
    {ev_sec_html}
    {risks_html}
  </main>
</div>
<div id="cite-pop" role="tooltip"></div>
<div id="img-lightbox" role="dialog" aria-modal="true" aria-label="信息图全屏预览"><button type="button" class="lb-close" id="lb-close">✕ 关闭 (Esc)</button><img id="lb-img" alt=""></div>
<script>
(() => {{
  const MD = {md_export_json};
  const EV = {ev_map_json};
  try {{
    const savedT = localStorage.getItem('rpt_theme');
    if (savedT === 'dark' || savedT === 'light') document.documentElement.dataset.theme = savedT === 'dark' ? 'dark' : '';
  }} catch (_) {{}}
  const tb = document.getElementById('btn-theme-toggle');
  if (tb) tb.addEventListener('click', () => {{
    const nextDark = document.documentElement.dataset.theme !== 'dark';
    document.documentElement.dataset.theme = nextDark ? 'dark' : '';
    try {{ localStorage.setItem('rpt_theme', nextDark ? 'dark' : 'light'); }} catch (_) {{}}
  }});
  const cb = document.getElementById('btn-copy-md');
  if (cb) cb.addEventListener('click', async () => {{
    try {{ await navigator.clipboard.writeText(MD); }} catch (_) {{
      const ta = document.createElement('textarea'); ta.value = MD; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
    }}
    const old = cb.textContent; cb.textContent = '✓ 已复制 Markdown'; setTimeout(() => cb.textContent = old, 1800);
  }});
  const pb = document.getElementById('btn-print-pdf');
  if (pb) pb.addEventListener('click', () => window.print());

  const bSkim = document.getElementById('btn-mode-skim');
  const bFull = document.getElementById('btn-mode-full');
  const setDensity = (mode) => {{
    const m = mode === 'full' ? 'full' : 'skim';
    document.documentElement.dataset.density = m;
    if (bSkim) bSkim.classList.toggle('on', m === 'skim');
    if (bFull) bFull.classList.toggle('on', m === 'full');
    try {{ localStorage.setItem('rpt_density', m); }} catch (_) {{}}
  }};
  try {{
    const qMode = new URLSearchParams(location.search).get('mode');
    const savedD = localStorage.getItem('rpt_density');
    if (qMode === 'full' || qMode === 'skim') setDensity(qMode);
    else if (savedD === 'full' || savedD === 'skim') setDensity(savedD);
  }} catch (_) {{}}
  if (bSkim) bSkim.addEventListener('click', () => setDensity('skim'));
  if (bFull) bFull.addEventListener('click', () => setDensity('full'));
  document.querySelectorAll('[data-ch-toggle]').forEach((btn) => {{
    btn.addEventListener('click', () => {{
      const ch = btn.closest('.chapter');
      if (!ch) return;
      const open = ch.classList.toggle('ch-open');
      if (!btn.dataset.lblClosed) btn.dataset.lblClosed = btn.textContent;
      btn.textContent = open ? '收起本章精读 ▴' : btn.dataset.lblClosed;
    }});
  }});
  document.addEventListener('keydown', (e) => {{
    const tag = (e.target && e.target.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'd' || e.key === 'D') setDensity(document.documentElement.dataset.density === 'skim' ? 'full' : 'skim');
  }});

  const prog = document.getElementById('read-progress');
  const onScroll = () => {{
    if (!prog) return;
    const h = document.documentElement.scrollHeight - window.innerHeight;
    prog.style.width = (h > 0 ? Math.min(100, (window.scrollY / h) * 100) : 0) + '%';
  }};
  window.addEventListener('scroll', onScroll, {{ passive: true }});
  onScroll();

  const tocLinks = Array.from(document.querySelectorAll('.toc-a[data-sec]'));
  const secs = tocLinks.map((a) => document.getElementById(a.dataset.sec)).filter(Boolean);
  if ('IntersectionObserver' in window && secs.length) {{
    const io = new IntersectionObserver((entries) => {{
      const vis = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
      if (!vis.length) return;
      const id = vis[0].target.id;
      tocLinks.forEach((a) => a.classList.toggle('on', a.dataset.sec === id));
    }}, {{ rootMargin: '-12% 0px -70% 0px', threshold: 0.01 }});
    secs.forEach((s) => io.observe(s));
  }}

  let tier = 'ALL';
  const rows = Array.from(document.querySelectorAll('#ev-table tbody tr[data-tier]'));
  const qIn = document.getElementById('ev-q');
  const apply = () => {{
    const q = (qIn ? qIn.value : '').trim().toLowerCase();
    rows.forEach((tr) => {{
      const okT = tier === 'ALL' || tr.dataset.tier === tier;
      const okQ = !q || tr.textContent.toLowerCase().includes(q);
      tr.style.display = (okT && okQ) ? '' : 'none';
    }});
  }};
  document.querySelectorAll('.ev-filter [data-ft]').forEach((b) => b.addEventListener('click', () => {{
    tier = b.dataset.ft;
    document.querySelectorAll('.ev-filter [data-ft]').forEach((x) => x.classList.toggle('on', x === b));
    apply();
  }}));
  if (qIn) qIn.addEventListener('input', apply);

  const pop = document.getElementById('cite-pop');
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[c]);
  let hideT = null;
  const showPop = (el) => {{
    const info = EV[el.dataset.eid];
    if (!info || !pop) return;
    if (hideT) {{ clearTimeout(hideT); hideT = null; }}
    pop.innerHTML = `<div class="cp-hd"><span class="tier tier-${{esc(info.tier)}}">${{esc(info.tier)}}</span><span>[${{esc(info.id)}}]</span></div>` +
      `<div>${{esc(info.claim)}}</div>` +
      (info.url ? `<div class="cp-t"><a class="src-link" href="${{esc(info.url)}}" target="_blank" rel="noopener">${{esc(info.title || info.host || info.url)}}</a></div>` : (info.title ? `<div class="cp-t">${{esc(info.title)}}</div>` : ''));
    const r = el.getBoundingClientRect();
    pop.style.display = 'block';
    const pw = pop.offsetWidth || 320;
    const ph = pop.offsetHeight || 110;
    let left = Math.min(window.innerWidth - pw - 12, Math.max(12, r.left));
    let top = r.bottom + 8;
    if (top + ph > window.innerHeight - 12) top = Math.max(12, r.top - ph - 8);
    pop.style.left = left + 'px';
    pop.style.top = top + 'px';
  }};
  const schedHide = () => {{ hideT = setTimeout(() => {{ if (pop) pop.style.display = 'none'; }}, 180); }};
  document.addEventListener('mouseover', (ev) => {{
    const a = ev.target && ev.target.closest ? ev.target.closest('a.cite[data-eid]') : null;
    if (a) showPop(a);
  }});
  document.addEventListener('mouseout', (ev) => {{
    const a = ev.target && ev.target.closest ? ev.target.closest('a.cite[data-eid]') : null;
    if (a) schedHide();
  }});
  if (pop) {{
    pop.addEventListener('mouseenter', () => {{ if (hideT) {{ clearTimeout(hideT); hideT = null; }} }});
    pop.addEventListener('mouseleave', schedHide);
  }}
  document.addEventListener('click', (ev) => {{
    const a = ev.target && ev.target.closest ? ev.target.closest('a.cite[data-eid]') : null;
    if (!a) return;
    const evAcc = document.getElementById('acc-ev');
    if (evAcc && !evAcc.open) evAcc.open = true;
    const target = document.getElementById('ev-' + a.dataset.eid);
    if (!target) return;
    if (target.style.display === 'none') {{
      tier = 'ALL';
      if (qIn) qIn.value = '';
      document.querySelectorAll('.ev-filter [data-ft]').forEach((x) => x.classList.toggle('on', x.dataset.ft === 'ALL'));
      apply();
    }}
    target.classList.remove('ev-flash');
    void target.offsetWidth;
    target.classList.add('ev-flash');
  }});

  const lb = document.getElementById('img-lightbox');
  const lbImg = document.getElementById('lb-img');
  const lbClose = document.getElementById('lb-close');
  const closeLb = () => {{ if (lb) lb.classList.remove('open'); }};
  const openLb = (im) => {{
    if (!lb || !lbImg || !im) return;
    lbImg.src = im.currentSrc || im.src;
    lbImg.alt = im.alt || '';
    lb.classList.add('open');
  }};
  document.querySelectorAll('img[data-zoomable="1"]').forEach((im) => {{
    im.addEventListener('click', () => openLb(im));
  }});
  document.querySelectorAll('[data-zoom-trigger="1"]').forEach((btn) => {{
    btn.addEventListener('click', () => {{
      const card = btn.closest('.ai-vis-card');
      const im = card ? card.querySelector('img[data-zoomable="1"]') : null;
      openLb(im);
    }});
  }});
  if (lb) lb.addEventListener('click', (e) => {{ if (e.target === lb) closeLb(); }});
  if (lbClose) lbClose.addEventListener('click', closeLb);
  document.addEventListener('keydown', (e) => {{ if (e.key === 'Escape') closeLb(); }});
}})();
</script></body></html>"""
