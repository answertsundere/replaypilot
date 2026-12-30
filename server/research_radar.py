# -*- coding: utf-8 -*-
"""Horizon-inspired Sentinel Radar & Multi-Channel Webhook Notifier (stdlib only).

Turns static `early_warnings` redlines from deep-research reports into continuous
monitoring sentinels with URL deduplication, 0-10 AI/rule relevance scoring,
redline trigger detection, and Feishu/WeCom/DingTalk/generic Webhook alerts.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

import research_engine
import research_profiles
import web_tools

_LOCK = threading.RLock()
_SCHEDULER_LOCK = threading.Lock()
_SCHEDULER_STARTED = False
_MAX_SEEN_URLS = 400
_MAX_HISTORY = 20


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _store_path(research_dir: str) -> str:
    return os.path.join(research_dir, "radar_monitors.json")


def _norm_url(u: str) -> str:
    return re.sub(r"[#?].*$", "", str(u or "")).rstrip("/").lower()


def _load_store(research_dir: str) -> dict[str, Any]:
    fp = _store_path(research_dir)
    if not os.path.isfile(fp):
        return {"version": 1, "monitors": []}
    try:
        with open(fp, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("monitors"), list):
            return d
    except Exception:
        pass
    return {"version": 1, "monitors": []}


def _save_store(research_dir: str, store: dict[str, Any]) -> None:
    os.makedirs(research_dir, exist_ok=True)
    fp = _store_path(research_dir)
    tmp = fp + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(store, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, fp)


def _clean_keywords(raw: Any, fallback: str = "") -> list[str]:
    if isinstance(raw, str):
        items = [x.strip() for x in re.split(r"[,，;；\n]+", raw) if x.strip()]
    elif isinstance(raw, list):
        items = [str(x or "").strip() for x in raw if str(x or "").strip()]
    else:
        items = []
    out: list[str] = []
    seen = set()
    for it in items:
        s = it[:48]
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
        if len(out) >= 6:
            break
    if not out and fallback:
        short = re.sub(r"[#*_`（）()\[\]【】]", " ", fallback).strip()
        short = re.sub(r"\s+", " ", short)[:32].strip()
        if short:
            out.append(short)
    return out


def _clean_redlines(raw: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if isinstance(raw, list):
        for it in raw[:8]:
            if isinstance(it, dict):
                sig = str(it.get("signal") or "").strip()[:80]
                thr = str(it.get("threshold") or "").strip()[:80]
                act = str(it.get("action") or "").strip()[:140]
                if sig:
                    out.append({"signal": sig, "threshold": thr, "action": act})
            elif isinstance(it, str) and it.strip():
                out.append({"signal": it.strip()[:80], "threshold": "", "action": ""})
    return out


def list_monitors(research_dir: str) -> list[dict[str, Any]]:
    with _LOCK:
        st = _load_store(research_dir)
        rows = list(st.get("monitors") or [])
    rows.sort(key=lambda m: str(m.get("updated_at") or m.get("created_at") or ""), reverse=True)
    return rows


def _extract_search_keywords(goal: str, headline: str, redlines: list[dict[str, str]]) -> list[str]:
    """Extract concise, high-recall search phrases (never raw numeric conclusion sentences)."""
    cands: list[str] = []
    # 1. Clean core topic from goal first line
    first_line = ""
    for ln in str(goal or "").splitlines():
        s = re.sub(r"^#+\s*", "", ln.strip())
        if s:
            first_line = s
            break
    topic = first_line or str(headline or "")
    topic = re.sub(r"^(?:深度认知调研|深度调研任务|深度调研|调研任务|调研)\s*[:：]?\s*", "", topic)
    topic = re.sub(r"[（(]\s*\d{4}\s*[–\-—~]\s*\d{4}\s*[）)]", " ", topic)
    topic = re.sub(r"[：:—\-–]{1,2}.*$", "", topic)
    # Remove quotes and grab compact noun phrases
    quoted = re.findall(r'[“"「『]([^”"」』]{2,14})[”"」』]', topic)
    if quoted:
        cands.append(quoted[0].strip())
    topic_clean = re.sub(r"[“”\"「」『』、，,。；;：:（）()\[\]【】]+", " ", topic).strip()
    topic_clean = re.sub(r"\d+(?:\.\d+)?\s*(?:万元|亿元|万|亿|元|美元|%|倍|人|年|月|天|小时)", "", topic_clean).strip()
    topic_clean = re.sub(r"\s+", " ", topic_clean)
    if topic_clean:
        # Take meaningful leading chunk <= 14 chars
        cands.append(topic_clean[:14].strip())

    # 2. Strip comparison thresholds and long quant tails from redline signals
    for rl in (redlines or [])[:3]:
        sig = str(rl.get("signal") or "").strip()
        sig = re.sub(r"(?:连续(?:两|三|\d+)?个?(?:月|周|季|天)|单月|突破|超过|高于|低于|跌破|触发|未触发|达到|下降|上涨|增长).*$", "", sig)
        sig = re.sub(r"[<>≥≤=]+\s*\d+.*", "", sig)
        sig = re.sub(r"\d+(?:\.\d+)?\s*(?:万元|亿元|万|亿|%|倍|元|美元)", "", sig)
        sig = re.sub(r"[\s，,、；;。：:（）()]+", " ", sig).strip()
        if 2 <= len(sig) <= 14 and not re.fullmatch(r"\d+", sig):
            cands.append(sig)

    out: list[str] = []
    seen = set()
    for c in cands:
        k = c.lower().strip()
        if k and len(k) >= 2 and k not in seen:
            seen.add(k)
            out.append(c[:16].strip())
        if len(out) >= 4:
            break
    if not out:
        fallback = re.sub(r"\s+", " ", str(headline or topic or "行业动态"))[:12].strip()
        out.append(fallback)
    return out


def create_monitor_from_run(
    research_dir: str,
    run_id: str,
    *,
    webhook_url: str = "",
    interval_hours: int = 24,
    notify_mode: str = "triggered_only",
) -> dict[str, Any]:
    """Import title, early_warnings redlines, keywords, and profile search packs from a research brain."""
    rid = str(run_id or "").strip()
    if not rid or not re.match(r"^[A-Za-z0-9._-]+$", rid):
        return {"ok": False, "error": "invalid_run_id", "detail": "无效的调研 ID"}
    bp = os.path.join(research_dir, "runs", f"{rid}.json")
    if not os.path.isfile(bp):
        return {"ok": False, "error": "run_not_found", "detail": f"未找到调研记录：{rid}"}

    brain = research_engine.load_brain(research_dir, rid)
    brief = brain.get("executive_brief") if isinstance(brain.get("executive_brief"), dict) else {}
    pb = brief.get("strategic_playbook") if isinstance(brief.get("strategic_playbook"), dict) else {}
    fs = pb.get("future_scenarios") if isinstance(pb.get("future_scenarios"), dict) else {}
    goal = str(brain.get("goal") or "").strip()
    title = str(brief.get("headline") or "").strip()
    if not title:
        for ln in goal.splitlines():
            s = re.sub(r"^#+\s*", "", ln.strip())
            if s:
                title = s[:64]
                break
    title = (title or rid)[:72]

    redlines = _clean_redlines(fs.get("early_warnings") or [])
    kws = _extract_search_keywords(goal, title, redlines)
    custom_pdir = os.path.join(research_dir, "custom_profiles")
    prof = research_profiles.match_profile(goal, str(brain.get("profile_id") or ""), custom_dir=custom_pdir)
    packs = list(prof.get("preferred_search_packs") or ["news", "cn"])
    search_pack = next((p for p in packs if p in ("news", "cn", "tech", "finance", "social", "multi")), "news")

    now = _now_iso()
    mid = "rad_" + secrets.token_hex(5)
    mon = {
        "id": mid,
        "name": title,
        "source_run_id": rid,
        "profile_id": prof["id"],
        "keywords": kws,
        "search_pack": search_pack,
        "redlines": redlines,
        "interval_hours": max(1, min(int(interval_hours or 24), 720)),
        "enabled": True,
        "webhook_url": str(webhook_url or "").strip()[:500],
        "notify_mode": notify_mode if notify_mode in ("triggered_only", "always") else "triggered_only",
        "min_score": 6,
        "seen_urls": [],
        "history": [],
        "last_checked_at": "",
        "last_status": "pending",
        "last_triggered_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    with _LOCK:
        st = _load_store(research_dir)
        # Prevent accidental duplicate import of the exact same run_id
        for existing in st["monitors"]:
            if existing.get("source_run_id") == rid:
                existing["redlines"] = redlines or existing.get("redlines") or []
                existing["keywords"] = kws or existing.get("keywords") or []
                existing["updated_at"] = now
                if webhook_url:
                    existing["webhook_url"] = str(webhook_url).strip()[:500]
                _save_store(research_dir, st)
                return {"ok": True, "monitor": existing, "updated_existing": True}
        st["monitors"].append(mon)
        _save_store(research_dir, st)
    return {"ok": True, "monitor": mon, "updated_existing": False}


def create_custom_monitor(research_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    p = payload or {}
    name = str(p.get("name") or "").strip()[:72]
    kws = _clean_keywords(p.get("keywords"), fallback=name)
    if not name or not kws:
        return {"ok": False, "error": "name_and_keywords_required", "detail": "请填写哨兵名称与至少 1 个监控关键词"}
    pack = str(p.get("search_pack") or "news").strip().lower()
    if pack not in ("multi", "news", "cn", "tech", "finance", "social", "academic"):
        pack = "news"
    now = _now_iso()
    mon = {
        "id": "rad_" + secrets.token_hex(5),
        "name": name,
        "source_run_id": "",
        "profile_id": str(p.get("profile_id") or "default").strip()[:48],
        "keywords": kws,
        "search_pack": pack,
        "redlines": _clean_redlines(p.get("redlines") or []),
        "interval_hours": max(1, min(int(p.get("interval_hours") or 24), 720)),
        "enabled": bool(p.get("enabled", True)),
        "webhook_url": str(p.get("webhook_url") or "").strip()[:500],
        "notify_mode": p.get("notify_mode") if p.get("notify_mode") in ("triggered_only", "always") else "triggered_only",
        "min_score": max(0, min(int(p.get("min_score") or 6), 10)),
        "seen_urls": [],
        "history": [],
        "last_checked_at": "",
        "last_status": "pending",
        "last_triggered_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    with _LOCK:
        st = _load_store(research_dir)
        st["monitors"].append(mon)
        _save_store(research_dir, st)
    return {"ok": True, "monitor": mon}


def update_monitor(research_dir: str, monitor_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    mid = str(monitor_id or "").strip()
    p = patch or {}
    with _LOCK:
        st = _load_store(research_dir)
        target = next((m for m in st["monitors"] if m.get("id") == mid), None)
        if not target:
            return {"ok": False, "error": "monitor_not_found", "detail": f"未找到哨兵：{mid}"}
        if "name" in p and str(p["name"]).strip():
            target["name"] = str(p["name"]).strip()[:72]
        if "keywords" in p:
            kws = _clean_keywords(p["keywords"])
            if kws:
                target["keywords"] = kws
        if "search_pack" in p and str(p["search_pack"]).strip().lower() in ("multi", "news", "cn", "tech", "finance", "social", "academic"):
            target["search_pack"] = str(p["search_pack"]).strip().lower()
        if "redlines" in p:
            target["redlines"] = _clean_redlines(p["redlines"])
        if "interval_hours" in p:
            target["interval_hours"] = max(1, min(int(p["interval_hours"] or 24), 720))
        if "enabled" in p:
            target["enabled"] = bool(p["enabled"])
        if "webhook_url" in p:
            target["webhook_url"] = str(p["webhook_url"] or "").strip()[:500]
        if "notify_mode" in p and p["notify_mode"] in ("triggered_only", "always"):
            target["notify_mode"] = p["notify_mode"]
        if "min_score" in p:
            target["min_score"] = max(0, min(int(p["min_score"] or 6), 10))
        target["updated_at"] = _now_iso()
        _save_store(research_dir, st)
        return {"ok": True, "monitor": target}


def delete_monitor(research_dir: str, monitor_id: str) -> dict[str, Any]:
    mid = str(monitor_id or "").strip()
    with _LOCK:
        st = _load_store(research_dir)
        before = len(st["monitors"])
        st["monitors"] = [m for m in st["monitors"] if m.get("id") != mid]
        if len(st["monitors"]) == before:
            return {"ok": False, "error": "monitor_not_found", "detail": f"未找到哨兵：{mid}"}
        _save_store(research_dir, st)
        return {"ok": True, "deleted": mid}


def build_webhook_payload(webhook_url: str, title: str, markdown_body: str, *, triggered: bool = False) -> dict[str, Any]:
    """Build channel-native Webhook payload for Feishu/Lark, WeCom, DingTalk, or generic JSON endpoints."""
    u = str(webhook_url or "").lower()
    if "open.feishu.cn" in u or "larksuite.com" in u:
        return {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {"tag": "plain_text", "content": title[:100]},
                    "template": "red" if triggered else "teal",
                },
                "elements": [{"tag": "markdown", "content": markdown_body[:3800]}],
            },
        }
    if "qyapi.weixin.qq.com" in u:
        return {
            "msgtype": "markdown",
            "markdown": {"content": f"### {title}\n{markdown_body}"[:3800]},
        }
    if "oapi.dingtalk.com" in u:
        return {
            "msgtype": "markdown",
            "markdown": {"title": title[:60], "text": f"### {title}\n\n{markdown_body}"[:3800]},
        }
    return {
        "title": title[:120],
        "triggered": bool(triggered),
        "text": f"{title}\n\n{markdown_body}"[:3800],
        "content": f"{title}\n\n{markdown_body}"[:3800],
    }


def send_webhook_notification(
    webhook_url: str,
    title: str,
    markdown_body: str,
    *,
    triggered: bool = False,
    timeout: int = 12,
) -> dict[str, Any]:
    u = str(webhook_url or "").strip()
    if not u.startswith(("http://", "https://")):
        return {"ok": False, "error": "invalid_webhook_url", "detail": "Webhook 地址需以 http:// 或 https:// 开头"}
    payload = build_webhook_payload(u, title, markdown_body, triggered=triggered)
    req = urllib.request.Request(
        u,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2048).decode("utf-8", "replace")
            return {"ok": 200 <= resp.status < 300, "status": resp.status, "response": raw[:240]}
    except urllib.error.HTTPError as he:
        return {"ok": False, "error": f"http_{he.code}", "detail": he.read(300).decode("utf-8", "replace")}
    except Exception as exc:
        return {"ok": False, "error": "webhook_error", "detail": str(exc)[:200]}


def test_webhook(webhook_url: str) -> dict[str, Any]:
    return send_webhook_notification(
        webhook_url,
        "📡 哨兵预警雷达 · 通道测试成功",
        f"当前推送通道已连通（{_now_iso()}）。当深度调研红线被触发时，系统将第一时间向本群/接口推送研判摘要与建议动作。",
        triggered=False,
    )


def _extract_json_obj(txt: str) -> dict[str, Any] | None:
    s = re.sub(r"<think>.*?</think>", "", str(txt or ""), flags=re.S | re.I).strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s).strip()
    i, j = s.find("{"), s.rfind("}")
    if i != -1 and j > i:
        try:
            obj = json.loads(re.sub(r",\s*([}\]])", r"\1", s[i:j + 1]))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _score_items_rule_based(monitor: dict[str, Any], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kws = [k.lower() for k in (monitor.get("keywords") or []) if k]
    redlines = monitor.get("redlines") or []
    risk_words = ("下架", "亏损", "违规", "暴跌", "封号", "回滚", "裁员", "停售", "熔断", "预警", "下滑", "失败", "涨价", "处罚", "调查", "lawsuit", "drop", "ban", "fail", "surge")
    scored: list[dict[str, Any]] = []
    for it in items:
        hay = f"{it.get('title', '')} {it.get('snippet', '')}".lower()
        kw_hits = sum(1 for k in kws if k in hay)
        tok_hits = 0
        triggered: list[str] = []
        for rl in redlines:
            sig = str(rl.get("signal") or "").lower()
            sig_toks = [t for t in re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9]{3,}", sig) if len(t) >= 2]
            if sig_toks and any(t in hay for t in sig_toks[:4]):
                tok_hits += 1
                if any(rw in hay for rw in risk_words) or re.search(r"\d+(?:\.\d+)?%", hay):
                    triggered.append(rl["signal"])
        risk_hits = sum(1 for rw in risk_words if rw in hay)
        score = min(10, 4 + kw_hits * 2 + tok_hits * 2 + min(2, risk_hits))
        scored.append({
            "title": str(it.get("title") or "")[:140],
            "url": str(it.get("url") or ""),
            "source": str(it.get("source") or ""),
            "score": score,
            "summary": str(it.get("snippet") or "")[:160],
            "triggered_redlines": triggered[:3],
            "action_advice": str(redlines[0].get("action") or "建议点开原文复核数据口径") if triggered and redlines else "",
        })
    scored.sort(key=lambda x: (-len(x["triggered_redlines"]), -x["score"]))
    return scored


def _score_items_with_llm(
    monitor: dict[str, Any],
    items: list[dict[str, Any]],
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]],
) -> list[dict[str, Any]] | None:
    if not items:
        return []
    rl_txt = "\n".join(
        f"- 信号：{r.get('signal')} | 阈值：{r.get('threshold') or '无'} | 应对：{r.get('action') or '复核'}"
        for r in (monitor.get("redlines") or [])[:6]
    ) or "（无预设硬红线，按相关性与风险度打 0-10 分）"
    it_txt = "\n".join(
        f"[{i}] 标题：{x.get('title','')} | 来源：{x.get('source','')} | 摘要：{str(x.get('snippet',''))[:200]}"
        for i, x in enumerate(items[:10])
    )
    sys_msg = (
        "你是 Horizon 级商业情报哨兵审稿人。请逐条评估增量情报对目标课题的重要性（0–10 分）并核对是否触发预设红线。\n"
        "严格只输出合法 JSON 对象：\n"
        '{"items":[{"idx":0,"score":7,"summary":"≤50字中文一句话要点","triggered_redlines":["命中的信号名"],"action_advice":"≤40字应对建议"}]}'
    )
    user_msg = f"监控课题：{monitor.get('name')}\n预设红线：\n{rl_txt}\n\n待评估增量情报：\n{it_txt}"
    try:
        resp = llm_call_fn([{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}], False)
        obj = _extract_json_obj(str(((resp or {}).get("message") or {}).get("content") or ""))
        rows = (obj or {}).get("items") if isinstance(obj, dict) else None
        if not isinstance(rows, list):
            return None
        out: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            idx = int(row.get("idx", -1))
            if not (0 <= idx < len(items)):
                continue
            base = items[idx]
            tr = [str(x)[:60] for x in (row.get("triggered_redlines") or []) if str(x).strip()][:3]
            out.append({
                "title": str(base.get("title") or "")[:140],
                "url": str(base.get("url") or ""),
                "source": str(base.get("source") or ""),
                "score": max(0, min(10, int(round(float(row.get("score") or 0))))),
                "summary": str(row.get("summary") or base.get("snippet") or "")[:160],
                "triggered_redlines": tr,
                "action_advice": str(row.get("action_advice") or "")[:120],
            })
        if out:
            out.sort(key=lambda x: (-len(x["triggered_redlines"]), -x["score"]))
            return out
    except Exception:
        pass
    return None


def run_monitor_check(
    research_dir: str,
    monitor_id: str,
    *,
    search_fn: Callable[..., dict[str, Any]] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    notify: bool = True,
) -> dict[str, Any]:
    """Execute one incremental multi-source check for a sentinel monitor."""
    mid = str(monitor_id or "").strip()
    with _LOCK:
        st = _load_store(research_dir)
        mon = next((m for m in st["monitors"] if m.get("id") == mid), None)
        if not mon:
            return {"ok": False, "error": "monitor_not_found", "detail": f"未找到哨兵：{mid}"}
        mon_copy = json.loads(json.dumps(mon))

    sfn = search_fn or web_tools.t_web_search
    pack = str(mon_copy.get("search_pack") or "news")
    seen_set = {_norm_url(u) for u in (mon_copy.get("seen_urls") or []) if u}
    fresh_items: list[dict[str, Any]] = []
    search_errs: list[str] = []

    for kw in (mon_copy.get("keywords") or [])[:3]:
        try:
            res = sfn(kw, max_results=6, engine=pack)
            if isinstance(res, dict) and res.get("ok"):
                for it in (res.get("results") or []):
                    nu = _norm_url(it.get("url") or "")
                    if not nu or nu in seen_set:
                        continue
                    seen_set.add(nu)
                    fresh_items.append(it)
            elif isinstance(res, dict) and res.get("message"):
                search_errs.append(str(res["message"])[:80])
        except Exception as exc:
            search_errs.append(str(exc)[:80])

    min_score = int(mon_copy.get("min_score") or 6)
    scored: list[dict[str, Any]] = []
    if fresh_items:
        scored_llm = _score_items_with_llm(mon_copy, fresh_items[:10], llm_call_fn) if callable(llm_call_fn) else None
        scored = scored_llm if scored_llm is not None else _score_items_rule_based(mon_copy, fresh_items[:10])

    notable = [x for x in scored if x["score"] >= min_score or x["triggered_redlines"]][:8]
    triggered_items = [x for x in scored if x["triggered_redlines"]]
    should_notify = bool(notify and mon_copy.get("webhook_url")) and (
        bool(triggered_items) or (mon_copy.get("notify_mode") == "always" and bool(notable))
    )

    webhook_res = None
    if should_notify:
        title = (
            f"🚨 红线触发 · {mon_copy['name'][:36]}"
            if triggered_items
            else f"📡 情报巡检 · {mon_copy['name'][:36]}"
        )
        lines = []
        for it in (triggered_items or notable)[:5]:
            tag = f" [红线: {'、'.join(it['triggered_redlines'])}]" if it["triggered_redlines"] else ""
            lines.append(f"- **[{it['score']}分]{tag}** [{it['title']}]({it['url']})\n  {it['summary']}" + (f"\n  建议：{it['action_advice']}" if it.get("action_advice") else ""))
        webhook_res = send_webhook_notification(
            mon_copy["webhook_url"],
            title,
            "\n".join(lines),
            triggered=bool(triggered_items),
        )

    now = _now_iso()
    record = {
        "checked_at": now,
        "new_found": len(fresh_items),
        "notable_count": len(notable),
        "triggered_count": len(triggered_items),
        "items": notable[:6],
        "notified": bool(webhook_res and webhook_res.get("ok")),
        "errors": search_errs[:3],
    }

    with _LOCK:
        st2 = _load_store(research_dir)
        target = next((m for m in st2["monitors"] if m.get("id") == mid), None)
        if target:
            all_seen = list(target.get("seen_urls") or [])
            for it in fresh_items:
                nu = _norm_url(it.get("url") or "")
                if nu and nu not in all_seen:
                    all_seen.append(nu)
            target["seen_urls"] = all_seen[-_MAX_SEEN_URLS:]
            hist = list(target.get("history") or [])
            hist.insert(0, record)
            target["history"] = hist[:_MAX_HISTORY]
            target["last_checked_at"] = now
            target["last_status"] = "triggered" if triggered_items else ("ok" if not search_errs or fresh_items else "warn")
            target["last_triggered_count"] = len(triggered_items)
            target["updated_at"] = now
            _save_store(research_dir, st2)
            mon_out = target
        else:
            mon_out = mon_copy

    return {"ok": True, "monitor": mon_out, "result": record, "webhook": webhook_res}


def _is_due(mon: dict[str, Any], now_ts: float) -> bool:
    if not mon.get("enabled", True):
        return False
    last_iso = str(mon.get("last_checked_at") or "").strip()
    if not last_iso:
        return True
    try:
        last_ts = dt.datetime.fromisoformat(last_iso).timestamp()
    except Exception:
        return True
    interval_sec = max(3600, int(mon.get("interval_hours") or 24) * 3600)
    return (now_ts - last_ts) >= interval_sec


def start_scheduler_if_needed(
    research_dir_fn: Callable[[], str],
    active_runs_fn: Callable[[], list[dict[str, Any]]] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    poll_sec: int = 300,
) -> bool:
    """Eagerly start background sentinel scheduler if at least one monitor is enabled."""
    if os.environ.get("BP_DISABLE_RADAR_SCHEDULER") == "1" or _SCHEDULER_STARTED:
        return False
    try:
        rdir = research_dir_fn()
        if not any(m.get("enabled", True) for m in list_monitors(rdir)):
            return False
    except Exception:
        return False
    return ensure_scheduler_started(research_dir_fn, active_runs_fn, llm_call_fn, poll_sec=poll_sec)


def ensure_scheduler_started(
    research_dir_fn: Callable[[], str],
    active_runs_fn: Callable[[], list[dict[str, Any]]] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    poll_sec: int = 300,
) -> bool:
    """Start a single lightweight background daemon thread checking due sentinels when server is idle."""
    global _SCHEDULER_STARTED
    with _SCHEDULER_LOCK:
        if _SCHEDULER_STARTED:
            return False
        _SCHEDULER_STARTED = True

    def _loop() -> None:
        time.sleep(30)
        while True:
            try:
                active = active_runs_fn() if callable(active_runs_fn) else []
                if any(isinstance(r, dict) and r.get("running") for r in (active or [])):
                    time.sleep(poll_sec)
                    continue
                rdir = research_dir_fn()
                now_ts = time.time()
                for mon in list_monitors(rdir):
                    if _is_due(mon, now_ts):
                        try:
                            run_monitor_check(rdir, mon["id"], llm_call_fn=llm_call_fn, notify=True)
                        except Exception:
                            pass
            except Exception:
                pass
            time.sleep(poll_sec)

    th = threading.Thread(target=_loop, name="radar-scheduler", daemon=True)
    th.start()
    return True
