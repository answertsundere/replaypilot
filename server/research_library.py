# -*- coding: utf-8 -*-
"""Research Report Library (v0.58.0): browse, search, compare versions, and recompile historical deep-research reports."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
from typing import Any, Callable

import research_engine


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _clean_goal_title(goal: str, fallback: str) -> str:
    txt = str(goal or "").strip()
    if not txt:
        return fallback
    first = ""
    for line in txt.splitlines():
        s = line.strip()
        if not s:
            continue
        s = re.sub(r"^#+\s*", "", s)
        s = re.sub(r"^(?:Role|角色|调研任务|深度调研任务|深度认知调研|目标)\s*[:：]\s*", "", s, flags=re.I)
        s = re.sub(r"[*_`]+", "", s).strip()
        if s:
            first = s
            break
    if not first:
        return fallback
    return first[:80] + ("…" if len(first) > 80 else "")


def _clean_goal_snippet(goal: str) -> str:
    txt = str(goal or "").strip()
    if not txt:
        return ""
    lines = []
    for line in txt.splitlines():
        s = re.sub(r"^#+\s*", "", line.strip())
        s = re.sub(r"[*_`]+", "", s).strip()
        if s:
            lines.append(s)
    joined = " · ".join(lines[:3])
    return joined[:180] + ("…" if len(joined) > 180 else "")


def _load_artifact_index(artifact_dir: str) -> dict[str, dict[str, Any]]:
    idx: dict[str, dict[str, Any]] = {}
    if not artifact_dir or not os.path.isdir(artifact_dir):
        return idx
    try:
        names = os.listdir(artifact_dir)
    except OSError:
        return idx
    for fn in names:
        if not fn.endswith(".meta.json"):
            continue
        fp = os.path.join(artifact_dir, fn)
        try:
            with open(fp, encoding="utf-8") as fh:
                m = json.load(fh)
        except Exception:
            continue
        if not isinstance(m, dict):
            continue
        aid = str(m.get("id") or fn[:-10]).strip()
        if not aid:
            continue
        m["id"] = aid
        idx[aid] = m
    return idx


def _artifact_exists(artifact_dir: str, meta: dict[str, Any]) -> bool:
    if not meta:
        return False
    aid = str(meta.get("id") or "").strip()
    ext = str(meta.get("ext") or ("xlsx" if meta.get("kind") == "excel" else "html")).lstrip(".")
    if not aid:
        return False
    return os.path.isfile(os.path.join(artifact_dir, f"{aid}.{ext}")) or os.path.isfile(os.path.join(artifact_dir, f"{aid}.html"))


def _safe_num(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def build_library_payload(
    research_dir: str,
    artifact_dir: str,
    active_runs: list[dict[str, Any]] | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Aggregate research brains, compiled artifact versions, active runs, and standalone HTML reports."""
    lim = max(1, min(int(limit or 100), 500))
    art_by_id = _load_artifact_index(artifact_dir)

    active_by_bid: dict[str, dict[str, Any]] = {}
    for ar in (active_runs or []):
        if not isinstance(ar, dict) or not ar.get("running"):
            continue
        bid = str(ar.get("brain_id") or "").strip()
        rid = str(ar.get("run_id") or "").strip()
        if bid:
            active_by_bid[bid] = ar
        if rid:
            active_by_bid[rid] = ar

    linked_html_ids: set[str] = set()
    runs_out: list[dict[str, Any]] = []
    runs_dir = os.path.join(research_dir, "runs") if research_dir else ""

    if runs_dir and os.path.isdir(runs_dir):
        try:
            files = [fn for fn in os.listdir(runs_dir) if fn.endswith(".json")]
        except OSError:
            files = []
        for fn in files:
            fp = os.path.join(runs_dir, fn)
            try:
                with open(fp, encoding="utf-8") as fh:
                    b = json.load(fh)
            except Exception:
                continue
            if not isinstance(b, dict):
                continue
            run_id = str(b.get("run_id") or fn[:-5]).strip()
            if not run_id:
                continue
            goal = str(b.get("goal") or "").strip()
            evidence = b.get("evidence") if isinstance(b.get("evidence"), list) else []
            compiled_raw = b.get("compiled_reports") if isinstance(b.get("compiled_reports"), list) else []
            if not goal and not evidence and not compiled_raw:
                continue

            versions: list[dict[str, Any]] = []
            for idx_c, cr in enumerate(compiled_raw, 1):
                if not isinstance(cr, dict):
                    continue
                hid = str(cr.get("html_id") or "").strip()
                xid = str(cr.get("excel_id") or "").strip()
                h_meta = art_by_id.get(hid) if hid else None
                x_meta = art_by_id.get(xid) if xid else None
                h_ok = bool(h_meta and _artifact_exists(artifact_dir, h_meta))
                x_ok = bool(x_meta and _artifact_exists(artifact_dir, x_meta))
                if hid:
                    linked_html_ids.add(hid)
                versions.append({
                    "seq": idx_c,
                    "ts": str(cr.get("ts") or (h_meta or {}).get("updated_at") or ""),
                    "html_id": hid if h_ok else "",
                    "excel_id": xid if x_ok else "",
                    "title": str((h_meta or {}).get("title") or "").strip(),
                    "bytes": int((h_meta or {}).get("bytes") or 0),
                    "fitness_score": _safe_num(cr.get("fitness_score")),
                    "html_url": f"/api/ext/artifact?id={hid}" if h_ok else "",
                    "html_download_url": f"/api/ext/artifact?id={hid}&download=1" if h_ok else "",
                    "excel_download_url": f"/api/ext/artifact?id={xid}&download=1" if x_ok else "",
                })

            valid_versions = [v for v in versions if v.get("html_id")]
            latest_ver = valid_versions[-1] if valid_versions else (versions[-1] if versions else None)
            latest_html_id = str((latest_ver or {}).get("html_id") or "")
            latest_excel_id = ""
            for v in reversed(versions):
                if v.get("excel_id"):
                    latest_excel_id = str(v["excel_id"])
                    break

            title = ""
            if latest_ver and latest_ver.get("title"):
                title = str(latest_ver["title"])
            if not title:
                title = _clean_goal_title(goal, run_id)

            active_info = active_by_bid.get(run_id)
            if active_info:
                status = "running"
            elif latest_html_id:
                status = "compiled"
            else:
                status = "draft"

            t1_count = sum(1 for e in evidence if isinstance(e, dict) and str(e.get("tier") or "") == "T1")
            last_eval = b.get("last_eval") if isinstance(b.get("last_eval"), dict) else {}
            fitness = _safe_num(last_eval.get("fitness_score"))
            if fitness is None and latest_ver is not None:
                fitness = _safe_num(latest_ver.get("fitness_score"))
            updated_at = str(b.get("updated_at") or (latest_ver or {}).get("ts") or "")
            if latest_ver and str(latest_ver.get("ts") or "") > updated_at:
                updated_at = str(latest_ver.get("ts") or "")

            runs_out.append({
                "run_id": run_id,
                "title": title,
                "goal_snippet": _clean_goal_snippet(goal),
                "goal": goal[:600],
                "status": status,
                "updated_at": updated_at,
                "evidence_total": len(evidence),
                "t1_count": t1_count,
                "directions": len(b.get("directions") or []),
                "hypotheses": len(b.get("hypotheses") or []),
                "red_team_runs": len(b.get("red_team_logs") or []),
                "calc_logs": len(b.get("calc_logs") or []),
                "fitness_score": round(fitness, 1) if fitness is not None else None,
                "genome_version": b.get("genome_version"),
                "latest_html_id": latest_html_id,
                "latest_excel_id": latest_excel_id,
                "latest_bytes": int((latest_ver or {}).get("bytes") or 0),
                "html_url": f"/api/ext/artifact?id={latest_html_id}" if latest_html_id else "",
                "html_download_url": f"/api/ext/artifact?id={latest_html_id}&download=1" if latest_html_id else "",
                "excel_download_url": f"/api/ext/artifact?id={latest_excel_id}&download=1" if latest_excel_id else "",
                "stage_url": f"/api/ext/research/stage?run_id={run_id}",
                "versions": list(reversed(valid_versions)),
                "active_step": int((active_info or {}).get("steps") or 0),
                "active_label": str((active_info or {}).get("last_step_label") or ""),
            })

    runs_out.sort(key=lambda r: (1 if r["status"] == "running" else 0, str(r.get("updated_at") or "")), reverse=True)

    other_reports: list[dict[str, Any]] = []
    for aid, meta in art_by_id.items():
        if aid in linked_html_ids:
            continue
        kind = str(meta.get("kind") or "").lower()
        if kind not in ("html", "report"):
            continue
        size = int(meta.get("bytes") or 0)
        if size < 2000:
            continue
        if not _artifact_exists(artifact_dir, meta):
            continue
        other_reports.append({
            "id": aid,
            "title": str(meta.get("title") or aid).strip(),
            "subtitle": str(meta.get("subtitle") or "").strip(),
            "kind": kind,
            "updated_at": str(meta.get("updated_at") or meta.get("created_at") or ""),
            "bytes": size,
            "url": f"/api/ext/artifact?id={aid}",
            "download_url": f"/api/ext/artifact?id={aid}&download=1",
        })
    other_reports.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)

    fit_vals = [r["fitness_score"] for r in runs_out if r.get("fitness_score") is not None]
    stats = {
        "total_runs": len(runs_out),
        "compiled_runs": sum(1 for r in runs_out if r["status"] == "compiled"),
        "running_count": sum(1 for r in runs_out if r["status"] == "running"),
        "total_evidence": sum(int(r.get("evidence_total") or 0) for r in runs_out),
        "total_t1_evidence": sum(int(r.get("t1_count") or 0) for r in runs_out),
        "avg_fitness": round(sum(fit_vals) / len(fit_vals), 1) if fit_vals else None,
        "other_reports_count": len(other_reports),
    }

    return {
        "ok": True,
        "stats": stats,
        "runs": runs_out[:lim],
        "other_reports": other_reports[:lim],
        "generated_at": _now_iso(),
    }


def recompile_run(
    research_dir: str,
    artifact_dir: str,
    run_id: str,
    create_artifact_fn: Callable[..., dict[str, Any]],
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    active_runs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Recompile an idle historical research brain into a new HTML + Excel artifact version."""
    rid = str(run_id or "").strip()
    if not rid or not re.match(r"^[A-Za-z0-9._-]+$", rid):
        return {"ok": False, "error": "run_not_found", "detail": "无效的调研 ID"}
    brain_path = os.path.join(research_dir, "runs", f"{rid}.json")
    if not os.path.isfile(brain_path):
        return {"ok": False, "error": "run_not_found", "detail": f"未找到调研记录：{rid}"}

    for ar in (active_runs or []):
        if isinstance(ar, dict) and ar.get("running"):
            if rid in (str(ar.get("run_id") or "").strip(), str(ar.get("brain_id") or "").strip()):
                return {"ok": False, "error": "run_is_active", "detail": "该调研正在运行中，请等待完成或在大屏点「立即成稿」"}

    genome = research_engine.load_genome(research_dir)
    brain = research_engine.load_brain(research_dir, rid)
    res = research_engine.compile_brain_deliverables(
        brain,
        genome,
        create_artifact_fn=create_artifact_fn,
        llm_call_fn=llm_call_fn,
    )
    research_engine.save_brain(research_dir, brain)
    out = dict(res or {})
    out["run_id"] = rid
    return out


def illustrate_run(
    research_dir: str,
    artifact_dir: str,
    run_id: str,
    *,
    cfg: dict[str, Any] | None = None,
    create_artifact_fn: Callable[..., dict[str, Any]],
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    fallback_image_fn: Callable[[str], tuple[bytes, str, str]] | None = None,
    active_runs: list[dict[str, Any]] | None = None,
    max_images: int = 2,
) -> dict[str, Any]:
    """Generate high-density Chinese knowledge infographics, embed them full-bleed with lightbox zoom, and save a new report version."""
    import research_editorial
    import research_templates
    import research_visuals

    rid = str(run_id or "").strip()
    if not rid or not re.match(r"^[A-Za-z0-9._-]+$", rid):
        return {"ok": False, "error": "run_not_found", "detail": "无效的调研 ID"}
    brain_path = os.path.join(research_dir, "runs", f"{rid}.json")
    if not os.path.isfile(brain_path):
        return {"ok": False, "error": "run_not_found", "detail": f"未找到调研记录：{rid}"}

    for ar in (active_runs or []):
        if isinstance(ar, dict) and ar.get("running"):
            if rid in (str(ar.get("run_id") or "").strip(), str(ar.get("brain_id") or "").strip()):
                return {"ok": False, "error": "run_is_active", "detail": "该调研正在运行中，请等待完成"}

    genome = research_engine.load_genome(research_dir)
    brain = research_engine.load_brain(research_dir, rid)
    brief = brain.get("executive_brief") if isinstance(brain.get("executive_brief"), dict) else None
    if not brief:
        brief = research_editorial.synthesize_executive_brief(brain, genome=genome, llm_call_fn=llm_call_fn)

    vres = research_visuals.generate_report_visuals(
        brain, brief, cfg=cfg, llm_call_fn=llm_call_fn, fallback_image_fn=fallback_image_fn, max_images=max_images,
    )
    if not vres.get("ok"):
        return vres

    brief["ai_visuals"] = vres["visuals"]
    brain["executive_brief"] = brief

    research_engine.compute_uct_scores(brain, genome)
    ev_eval = research_engine.evaluate_run(brain, steps_count=int(brain.get("last_wave_step_count") or 0), genome=genome)
    goal = str(brain.get("goal") or "深度调研报告")
    rpt_title = _clean_goal_title(goal, rid)
    rpt_sub = f"策略 v{genome.get('version', 1)} · 可信度 {ev_eval['fitness_score']}/100 · 一手实证 {int(ev_eval['t1_ratio'] * 100)}% · AI 信息图版"
    html_doc = research_templates.render_editorial_report_html(brain, genome, ev_eval, brief, rpt_title, rpt_sub)
    html_art = create_artifact_fn(kind="html", title=f"{rpt_title}（AI信息图版）", subtitle=rpt_sub, html_content=html_doc, readonly_report=True)

    prev_excel = ""
    for cr in reversed(brain.get("compiled_reports") or []):
        if isinstance(cr, dict) and cr.get("excel_id"):
            prev_excel = str(cr["excel_id"])
            break

    brain.setdefault("compiled_reports", []).append({
        "ts": _now_iso(),
        "html_id": (html_art or {}).get("id") if isinstance(html_art, dict) else "",
        "excel_id": prev_excel,
        "fitness_score": ev_eval["fitness_score"],
        "visuals_count": len(vres["visuals"]),
        "visual_provider": vres.get("provider"),
    })
    research_engine.save_brain(research_dir, brain)
    return {
        "ok": True,
        "run_id": rid,
        "provider": vres.get("provider"),
        "visuals_count": len(vres["visuals"]),
        "errors": vres.get("errors") or [],
        "html_artifact": html_art,
    }


_LIBRARY_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>深度调研报告书架</title>
<style>
:root {
  --bg: #faf9f5;
  --surface: #ffffff;
  --surface-2: #f3f1ea;
  --border: #e6e2d8;
  --border-strong: #d5cfc1;
  --text: #1c1a17;
  --text-2: #57524a;
  --text-3: #837c71;
  --accent: #c96442;
  --accent-soft: #f9ebe5;
  --teal: #0f766e;
  --teal-soft: #e6f4f2;
  --amber: #b45309;
  --amber-soft: #fef3c7;
  --danger: #b91c1c;
  --danger-soft: #fee2e2;
  --shadow: 0 1px 2px rgba(28, 26, 23, 0.04), 0 6px 20px rgba(28, 26, 23, 0.04);
  --radius: 14px;
}
[data-theme="dark"] {
  --bg: #141413;
  --surface: #1d1c1a;
  --surface-2: #252421;
  --border: #312f2b;
  --border-strong: #45423c;
  --text: #f3f0e8;
  --text-2: #c0b9ad;
  --text-3: #8c857a;
  --accent: #de7d5a;
  --accent-soft: rgba(222, 125, 90, 0.14);
  --teal: #2dd4bf;
  --teal-soft: rgba(45, 212, 191, 0.12);
  --amber: #fbbf24;
  --amber-soft: rgba(251, 191, 36, 0.12);
  --danger: #f87171;
  --danger-soft: rgba(248, 113, 113, 0.14);
  --shadow: 0 1px 2px rgba(0, 0, 0, 0.35), 0 10px 28px rgba(0, 0, 0, 0.28);
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  font-size: 15px;
  line-height: 1.6;
  overflow-x: hidden;
  -webkit-font-smoothing: antialiased;
}
.tnum { font-variant-numeric: tabular-nums; }
.wrap {
  max-width: 1180px;
  margin: 0 auto;
  padding: 28px 24px 64px;
}
.topbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 24px;
  flex-wrap: wrap;
}
.brand-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.brand-mark {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid rgba(201, 100, 66, 0.22);
  flex-shrink: 0;
}
h1 {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.02em;
}
.subtitle {
  margin: 6px 0 0;
  font-size: 13.5px;
  color: var(--text-2);
}
.top-acts {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.btn {
  appearance: none;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  border-radius: 10px;
  padding: 7px 13px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  text-decoration: none;
  transition: border-color 0.15s, background 0.15s, color 0.15s, transform 0.1s;
  white-space: nowrap;
}
.btn:hover:not(:disabled) { border-color: var(--border-strong); background: var(--surface-2); }
.btn:active:not(:disabled) { transform: translateY(1px); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn.pri {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}
.btn.pri:hover:not(:disabled) { filter: brightness(0.95); background: var(--accent); border-color: var(--accent); }
.btn.live {
  background: var(--teal-soft);
  border-color: rgba(15, 118, 110, 0.35);
  color: var(--teal);
  font-weight: 600;
}
.dot-live {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--teal);
  display: inline-block;
  animation: pulse 1.5s infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.45; transform: scale(0.82); }
}
.kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}
.kpi {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px 18px;
  box-shadow: var(--shadow);
}
.kpi .k {
  font-size: 12px;
  color: var(--text-3);
  margin-bottom: 6px;
}
.kpi .v {
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.02em;
  line-height: 1.2;
}
.kpi .s {
  font-size: 12px;
  color: var(--text-2);
  margin-top: 4px;
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 18px;
  padding: 12px 14px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}
.search-wrap {
  position: relative;
  flex: 1 1 240px;
  min-width: 180px;
}
.search-wrap svg {
  position: absolute;
  left: 11px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--text-3);
  pointer-events: none;
}
.search-inp {
  width: 100%;
  padding: 8px 12px 8px 34px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg);
  color: var(--text);
  font-size: 13.5px;
  outline: none;
}
.search-inp:focus { border-color: var(--accent); }
.filters {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.pill {
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--text-2);
  border-radius: 999px;
  padding: 5px 12px;
  font-size: 12.5px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.14s;
}
.pill:hover { color: var(--text); border-color: var(--border-strong); }
.pill.on {
  background: var(--text);
  border-color: var(--text);
  color: var(--bg);
  font-weight: 600;
}
.sort-sel {
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--text);
  border-radius: 10px;
  padding: 6px 10px;
  font-size: 12.5px;
  cursor: pointer;
}
.err-banner {
  margin-bottom: 16px;
  padding: 12px 16px;
  border-radius: 12px;
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid rgba(185, 28, 28, 0.25);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 13.5px;
}
.grid {
  display: grid;
  grid-template-columns: repeat(1, minmax(0, 1fr));
  gap: 14px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 18px 20px;
  box-shadow: var(--shadow);
  transition: border-color 0.15s;
}
.card:hover { border-color: var(--border-strong); }
.card.running { border-color: rgba(15, 118, 110, 0.45); }
.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.badges {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}
.badge.running { background: var(--teal-soft); color: var(--teal); }
.badge.compiled { background: var(--accent-soft); color: var(--accent); }
.badge.draft { background: var(--surface-2); color: var(--text-2); }
.badge.fit-hi { background: var(--teal-soft); color: var(--teal); }
.badge.fit-mid { background: var(--amber-soft); color: var(--amber); }
.badge.fit-lo { background: var(--surface-2); color: var(--text-2); }
.badge.meta-time { background: transparent; color: var(--text-3); padding: 0; font-weight: 400; font-size: 12px; }
.ver-sel {
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--text-2);
  border-radius: 8px;
  padding: 3px 8px;
  font-size: 12px;
  max-width: 210px;
  cursor: pointer;
}
.card-title {
  display: block;
  margin: 0 0 6px;
  font-size: 17px;
  font-weight: 650;
  line-height: 1.42;
  color: var(--text);
  text-decoration: none;
  word-break: break-word;
}
.card-title:hover { color: var(--accent); }
.card-goal {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--text-2);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}
.active-note {
  margin: -4px 0 12px;
  padding: 6px 10px;
  border-radius: 8px;
  background: var(--teal-soft);
  color: var(--teal);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.meta-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 16px;
  font-size: 12.5px;
  color: var(--text-3);
  padding-top: 10px;
  border-top: 1px dashed var(--border);
  margin-bottom: 12px;
}
.meta-row b { color: var(--text); font-weight: 600; }
.acts-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.run-id {
  margin-left: auto;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 11px;
  color: var(--text-3);
}
.sec-title {
  margin: 28px 0 12px;
  font-size: 16px;
  font-weight: 650;
  display: flex;
  align-items: center;
  gap: 8px;
}
.sec-title span {
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3);
}
.other-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.other-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.other-card .ot {
  font-size: 14.5px;
  font-weight: 600;
  color: var(--text);
  text-decoration: none;
  line-height: 1.4;
  word-break: break-word;
}
.other-card .ot:hover { color: var(--accent); }
.other-card .om { font-size: 12px; color: var(--text-3); }
.empty {
  background: var(--surface);
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius);
  padding: 44px 20px;
  text-align: center;
  color: var(--text-2);
  font-size: 14px;
}
.toast {
  position: fixed;
  right: 20px;
  bottom: 20px;
  max-width: 380px;
  padding: 12px 16px;
  border-radius: 12px;
  background: var(--text);
  color: var(--bg);
  font-size: 13px;
  box-shadow: 0 10px 30px rgba(0,0,0,0.25);
  z-index: 1000;
  display: none;
}
.toast.on { display: block; }
.toast.err { background: var(--danger); color: #fff; }
.foot {
  margin-top: 32px;
  text-align: center;
  font-size: 12px;
  color: var(--text-3);
}
.tabs {
  display: inline-flex;
  gap: 4px;
  padding: 4px;
  border-radius: 12px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  margin: 0 0 18px;
  flex-wrap: wrap;
}
.tab-btn {
  border: 0;
  background: transparent;
  color: var(--text-2);
  font-size: 13.5px;
  font-weight: 600;
  padding: 8px 16px;
  border-radius: 9px;
  cursor: pointer;
  font-family: inherit;
  transition: all 0.14s;
}
.tab-btn:hover { color: var(--text); }
.tab-btn.on { background: var(--surface); color: var(--accent); box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
.tab-pane[hidden] { display: none !important; }
.panel-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.panel-desc { font-size: 13px; color: var(--text-2); margin: 0; }
.rad-card, .prof-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rad-card.triggered { border-left: 4px solid var(--danger); }
.rad-hd, .prof-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.rad-title, .prof-title { font-size: 16px; font-weight: 650; color: var(--text); }
.rl-list { display: flex; flex-wrap: wrap; gap: 6px; }
.rl-chip {
  font-size: 12px;
  padding: 3px 9px;
  border-radius: 8px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text-2);
}
.rl-chip.hit { background: rgba(185, 28, 28, 0.1); border-color: rgba(185, 28, 28, 0.35); color: var(--danger); font-weight: 600; }
.feed-list { display: grid; gap: 8px; padding-top: 8px; border-top: 1px dashed var(--border); }
.feed-item {
  font-size: 12.5px;
  line-height: 1.5;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 9px 12px;
}
.feed-item a { color: var(--text); font-weight: 600; text-decoration: none; }
.feed-item a:hover { color: var(--accent); }
.feed-score {
  display: inline-block;
  min-width: 36px;
  text-align: center;
  padding: 1px 6px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 700;
  margin-right: 6px;
  background: var(--teal-soft);
  color: var(--teal);
}
.feed-score.hi { background: var(--accent-soft); color: var(--accent); }
.prof-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.prof-sec { font-size: 12.5px; color: var(--text-2); line-height: 1.55; }
.prof-sec b { color: var(--text); }
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 900;
  background: rgba(15, 20, 24, 0.52);
  display: none;
  align-items: center;
  justify-content: center;
  padding: 16px;
}
.modal-mask.open { display: flex; }
.modal-box {
  width: min(560px, 100%);
  max-height: 90vh;
  overflow: auto;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: 16px;
  padding: 20px 22px;
  display: grid;
  gap: 12px;
}
.modal-box h3 { margin: 0; font-size: 17px; }
.field { display: grid; gap: 5px; font-size: 12.5px; color: var(--text-2); }
.field input, .field textarea, .field select {
  width: 100%;
  border: 1px solid var(--border-strong);
  border-radius: 9px;
  background: var(--bg);
  color: var(--text);
  padding: 8px 10px;
  font-size: 13px;
  font-family: inherit;
  outline: none;
}
.field input:focus, .field textarea:focus, .field select:focus { border-color: var(--accent); }
.modal-acts { display: flex; justify-content: flex-end; gap: 8px; margin-top: 4px; }
@media (max-width: 820px) {
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .other-grid, .prof-grid { grid-template-columns: 1fr; }
}
@media (max-width: 520px) {
  .wrap { padding: 18px 14px 48px; }
  h1 { font-size: 20px; }
  .run-id { margin-left: 0; width: 100%; }
  .kpi .v { font-size: 22px; }
}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div>
      <div class="brand-row">
        <span class="brand-mark" aria-hidden="true">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
        </span>
        <h1>深度调研报告书架</h1>
      </div>
      <p class="subtitle">集中检索历史调研课题、回放多版本成稿、直达作战大屏，或使用最新引擎重新编译旧课题。</p>
    </div>
    <div class="top-acts">
      <a class="btn live" id="live-chip" href="#" target="_blank" rel="noopener" hidden><span class="dot-live"></span><span id="live-chip-txt">进行中</span></a>
      <button type="button" class="btn" id="btn-refresh">刷新</button>
      <button type="button" class="btn" id="btn-theme">深色模式</button>
    </div>
  </header>

  <nav class="tabs" role="tablist" aria-label="战略工作台模块">
    <button type="button" class="tab-btn on" role="tab" data-tab="library">📚 调研报告书架</button>
    <button type="button" class="tab-btn" role="tab" data-tab="radar">📡 哨兵预警雷达</button>
    <button type="button" class="tab-btn" role="tab" data-tab="profiles">🧩 调研模板 Profiles</button>
  </nav>

  <div class="tab-pane" id="pane-library">
  <section class="kpis" id="kpis">
    <div class="kpi"><div class="k">累计调研课题</div><div class="v tnum" id="kpi-runs">—</div><div class="s" id="kpi-runs-sub">读取中…</div></div>
    <div class="kpi"><div class="k">已成稿报告</div><div class="v tnum" id="kpi-compiled">—</div><div class="s" id="kpi-other-sub">含独立交付物 —</div></div>
    <div class="kpi"><div class="k">累计一手证据</div><div class="v tnum" id="kpi-t1">—</div><div class="s" id="kpi-ev-sub">总证据 — 条</div></div>
    <div class="kpi"><div class="k">平均质量分</div><div class="v tnum" id="kpi-fit">—</div><div class="s">满分 100</div></div>
  </section>

  <section class="toolbar" aria-label="筛选与搜索">
    <div class="search-wrap">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="8"/><path d="M21 21l-4.3-4.3"/></svg>
      <input type="search" class="search-inp" id="search-inp" placeholder="搜索报告标题、课题目标或 run_id…">
    </div>
    <div class="filters" id="filters">
      <button type="button" class="pill on" data-filter="all">全部课题</button>
      <button type="button" class="pill" data-filter="compiled">已成稿</button>
      <button type="button" class="pill" data-filter="running">进行中</button>
      <button type="button" class="pill" data-filter="high">高分 ≥85</button>
      <button type="button" class="pill" data-filter="other">其他 HTML 交付物</button>
    </div>
    <select class="sort-sel" id="sort-sel" aria-label="排序方式">
      <option value="updated">最新更新</option>
      <option value="fitness">质量分最高</option>
      <option value="evidence">证据最多</option>
    </select>
  </section>

  <div class="err-banner" id="err-banner" hidden>
    <span id="err-txt">加载失败</span>
    <button type="button" class="btn" id="btn-retry">重试</button>
  </div>

  <main id="content">
    <div class="empty">正在读取报告书架…</div>
  </main>
  </div>

  <div class="tab-pane" id="pane-radar" hidden>
    <div class="panel-bar">
      <p class="panel-desc">把深度报告里的「早期预警红线」变成持续巡检的哨兵雷达，触发红线自动推送到飞书 / 企微 / 钉钉 / 通用 Webhook。</p>
      <button type="button" class="btn pri" id="btn-new-radar">+ 新建自定义哨兵</button>
    </div>
    <section class="kpis" style="margin-bottom:14px">
      <div class="kpi"><div class="k">启用中哨兵</div><div class="v tnum" id="rad-kpi-on">0</div><div class="s" id="rad-kpi-tot">总计 0 个</div></div>
      <div class="kpi"><div class="k">累计监控红线</div><div class="v tnum" id="rad-kpi-rl">0</div><div class="s">来自历史报告或自定义</div></div>
      <div class="kpi"><div class="k">最近触发告警</div><div class="v tnum" id="rad-kpi-hit">0</div><div class="s">按最新一轮巡检统计</div></div>
      <div class="kpi"><div class="k">最近巡检时间</div><div class="v tnum" style="font-size:18px" id="rad-kpi-last">—</div><div class="s">支持空闲自动巡检</div></div>
    </section>
    <div class="grid" id="radar-list"><div class="empty">正在读取哨兵列表…</div></div>
  </div>

  <div class="tab-pane" id="pane-profiles" hidden>
    <div class="panel-bar">
      <p class="panel-desc">像 Horizon 一样用纯 JSON 定义调研维度、优先采集包、红队审查重点与成稿标准，保存即热生效。</p>
      <button type="button" class="btn pri" id="btn-new-profile">+ 新建调研模板</button>
    </div>
    <div class="prof-grid" id="profiles-list"><div class="empty">正在读取调研模板…</div></div>
  </div>

  <footer class="foot" id="foot">按本地服务端时间排序 · 数据实时读取自研究大脑与交付物库</footer>
</div>
<div class="modal-mask" id="radar-modal">
  <div class="modal-box">
    <h3 id="radar-modal-title">新建自定义哨兵</h3>
    <input type="hidden" id="rad-edit-id">
    <label class="field">哨兵名称<input type="text" id="rad-name" placeholder="例如：AI 搜索与 GEO 流量冲击盯盘"></label>
    <label class="field">监控关键词（逗号或换行分隔）<textarea id="rad-kws" rows="2" placeholder="Google AI Overviews, Amazon Rufus, GEO 广告"></textarea></label>
    <label class="field">优先搜索包<select id="rad-pack"><option value="news">news（国内外新闻）</option><option value="cn">cn（百度+B站+新闻+Wiki）</option><option value="social">social（B站+V2EX+HN）</option><option value="tech">tech（GitHub+HN+V2EX+学术）</option><option value="finance">finance（SEC+东财+新闻+Wiki）</option><option value="multi">multi（全源聚合）</option></select></label>
    <label class="field">巡检间隔（小时）<input type="number" id="rad-interval" min="1" max="720" value="24"></label>
    <label class="field">预警红线（每行一条，格式：信号 | 阈值 | 建议动作）<textarea id="rad-redlines" rows="3" placeholder="零点击搜索占比 | > 60% | 收缩纯信息流预算"></textarea></label>
    <label class="field">推送 Webhook（支持飞书 / 企业微信 / 钉钉 / 通用 JSON）<input type="url" id="rad-webhook" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."></label>
    <div class="modal-acts">
      <button type="button" class="btn" id="rad-test-wh">🔔 测试推送</button>
      <button type="button" class="btn" id="rad-cancel">取消</button>
      <button type="button" class="btn pri" id="rad-save">保存哨兵</button>
    </div>
  </div>
</div>
<div class="modal-mask" id="prof-modal">
  <div class="modal-box">
    <h3 id="prof-modal-title">新建 / 编辑调研模板</h3>
    <label class="field">模板 ID（小写字母/数字/连字符）<input type="text" id="prof-id" placeholder="my-saas-audit"></label>
    <label class="field">模板名称<input type="text" id="prof-name" placeholder="B2B SaaS 产品与定价尽调"></label>
    <label class="field">一句话说明<input type="text" id="prof-tagline" placeholder="聚焦 ARR、NRR、CAC 回收期与竞品对比"></label>
    <label class="field">自动匹配关键词（逗号分隔）<input type="text" id="prof-kws" placeholder="SaaS, ARR, NRR, 订阅, 定价"></label>
    <label class="field">优先检索包（逗号分隔）<input type="text" id="prof-packs" value="multi, tech, finance"></label>
    <label class="field">必覆分析维度（每行一条）<textarea id="prof-dims" rows="3"></textarea></label>
    <label class="field">红队审查重点（每行一条）<textarea id="prof-rt" rows="3"></textarea></label>
    <label class="field">定量算账重心<textarea id="prof-calc" rows="2"></textarea></label>
    <label class="field">总编成稿标准<textarea id="prof-rubric" rows="2"></textarea></label>
    <div class="modal-acts">
      <button type="button" class="btn" id="prof-cancel">取消</button>
      <button type="button" class="btn pri" id="prof-save">保存模板</button>
    </div>
  </div>
</div>
<div class="toast" id="toast" role="status" aria-live="polite"></div>

<script>
(function () {
  "use strict";
  const INITIAL_TOKEN = __INITIAL_TOKEN__;
  const urlToken = new URLSearchParams(location.search).get("token") || "";
  const TOKEN = urlToken || INITIAL_TOKEN || "";

  const THEME_KEY = "bp_library_theme";
  const themeBtn = document.getElementById("btn-theme");
  function applyTheme(t) {
    const dark = t === "dark";
    if (dark) document.documentElement.setAttribute("data-theme", "dark");
    else document.documentElement.removeAttribute("data-theme");
    themeBtn.textContent = dark ? "浅色模式" : "深色模式";
    try { localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch (_) {}
  }
  let savedTheme = "";
  try { savedTheme = localStorage.getItem(THEME_KEY) || ""; } catch (_) {}
  if (!savedTheme && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) savedTheme = "dark";
  applyTheme(savedTheme || "light");
  themeBtn.addEventListener("click", () => {
    applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
  });

  function withToken(u) {
    if (!u || !TOKEN) return u || "";
    try {
      const sep = u.includes("?") ? "&" : "?";
      if (u.includes("token=")) return u;
      return u + sep + "token=" + encodeURIComponent(TOKEN);
    } catch (_) {
      return u;
    }
  }
  function hdrs() {
    const h = { "Content-Type": "application/json" };
    if (TOKEN) h["Authorization"] = "Bearer " + TOKEN;
    return h;
  }
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
  function fmtBytes(n) {
    n = Number(n || 0);
    if (!n) return "—";
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
    if (n >= 1024) return (n / 1024).toFixed(1) + " KB";
    return n + " B";
  }
  function fmtTime(iso) {
    if (!iso) return "—";
    const s = String(iso).replace("T", " ");
    return s.length >= 16 ? s.slice(0, 16) : s;
  }

  let toastTimer = null;
  function showToast(msg, isErr) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.toggle("err", !!isErr);
    el.classList.add("on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("on"), isErr ? 5500 : 3200);
  }

  let DATA = { stats: {}, runs: [], other_reports: [] };
  let curFilter = "all";
  let curSort = "updated";
  let curQuery = "";
  const busyRecompile = new Set();
  const busyIllustrate = new Set();

  function renderStats() {
    const st = DATA.stats || {};
    document.getElementById("kpi-runs").textContent = st.total_runs != null ? st.total_runs : 0;
    document.getElementById("kpi-runs-sub").textContent = (st.running_count > 0 ? st.running_count + " 项正在运行" : "当前无运行中任务");
    document.getElementById("kpi-compiled").textContent = st.compiled_runs != null ? st.compiled_runs : 0;
    document.getElementById("kpi-other-sub").textContent = "另有独立 HTML " + (st.other_reports_count || 0) + " 份";
    document.getElementById("kpi-t1").textContent = st.total_t1_evidence != null ? st.total_t1_evidence : 0;
    document.getElementById("kpi-ev-sub").textContent = "总证据 " + (st.total_evidence || 0) + " 条";
    document.getElementById("kpi-fit").textContent = st.avg_fitness != null ? Number(st.avg_fitness).toFixed(1) : "—";

    const liveChip = document.getElementById("live-chip");
    const liveRun = (DATA.runs || []).find((r) => r.status === "running");
    if (liveRun) {
      liveChip.hidden = false;
      liveChip.href = withToken(liveRun.stage_url);
      document.getElementById("live-chip-txt").textContent = "运行中 · 第 " + (liveRun.active_step || 0) + " 步";
    } else {
      liveChip.hidden = true;
    }
  }

  function matchQuery(obj, q) {
    if (!q) return true;
    const hay = [obj.title, obj.goal, obj.goal_snippet, obj.run_id, obj.subtitle, obj.id].filter(Boolean).join(" ").toLowerCase();
    return hay.includes(q);
  }

  function fitBadge(score) {
    if (score == null) return "";
    const n = Number(score);
    const cls = n >= 85 ? "fit-hi" : (n >= 70 ? "fit-mid" : "fit-lo");
    return '<span class="badge tnum ' + cls + '">质量 ' + n.toFixed(1) + '</span>';
  }

  function renderRunCard(r) {
    const statusLbl = r.status === "running" ? "进行中" : (r.status === "compiled" ? "已成稿" : "调研草稿");
    const primaryUrl = r.html_url ? withToken(r.html_url) : withToken(r.stage_url);
    const versions = Array.isArray(r.versions) ? r.versions : [];
    const verHtml = versions.length > 1
      ? '<select class="ver-sel" data-ver-for="' + esc(r.run_id) + '" aria-label="切换历史版本">' +
        versions.map((v, i) => {
          const tag = i === 0 ? "最新" : ("v" + v.seq);
          const lbl = tag + " · " + fmtTime(v.ts).slice(5) + (v.fitness_score != null ? " · " + Number(v.fitness_score).toFixed(1) + "分" : "");
          return '<option value="' + esc(withToken(v.html_url)) + '">' + esc(lbl) + '</option>';
        }).join("") + '</select>'
      : "";
    const activeNote = r.status === "running"
      ? '<div class="active-note">当前进展：第 ' + esc(r.active_step || 0) + ' 步' + (r.active_label ? " · " + esc(r.active_label) : "") + '</div>'
      : "";
    const recompBusy = busyRecompile.has(r.run_id);
    const illBusy = busyIllustrate.has(r.run_id);
    const recompBtn = r.status === "running"
      ? '<button type="button" class="btn" disabled title="调研正在运行中，请等待完成">运行中不可重编</button>'
      : '<button type="button" class="btn" data-recompile="' + esc(r.run_id) + '"' + (recompBusy ? " disabled" : "") + '>' + (recompBusy ? "正在重编…" : "用最新引擎重编") + '</button>' +
        '<button type="button" class="btn" data-illustrate="' + esc(r.run_id) + '"' + (illBusy ? " disabled" : "") + '>' + (illBusy ? "正在绘制信息图…" : "🧠 AI 提纯信息图") + '</button>' +
        '<button type="button" class="btn" data-watch="' + esc(r.run_id) + '">📡 开启哨兵盯盘</button>';

    return (
      '<article class="card ' + (r.status === "running" ? "running" : "") + '">' +
        '<div class="card-top">' +
          '<div class="badges">' +
            '<span class="badge ' + esc(r.status) + '">' + (r.status === "running" ? '<span class="dot-live"></span>' : "") + statusLbl + '</span>' +
            fitBadge(r.fitness_score) +
            '<span class="badge meta-time tnum">' + esc(fmtTime(r.updated_at)) + '</span>' +
          '</div>' +
          verHtml +
        '</div>' +
        '<a class="card-title" href="' + esc(primaryUrl) + '" target="_blank" rel="noopener">' + esc(r.title || r.run_id) + '</a>' +
        (r.goal_snippet ? '<p class="card-goal">' + esc(r.goal_snippet) + '</p>' : "") +
        activeNote +
        '<div class="meta-row tnum">' +
          '<span>证据 <b>' + esc(r.evidence_total || 0) + '</b> 条（一手实证 <b>' + esc(r.t1_count || 0) + '</b>）</span>' +
          '<span>质疑轮次 <b>' + esc(r.red_team_runs || 0) + '</b></span>' +
          '<span>方向 <b>' + esc(r.directions || 0) + '</b></span>' +
          '<span>验算 <b>' + esc(r.calc_logs || 0) + '</b></span>' +
          (r.latest_bytes ? '<span>报告大小 <b>' + esc(fmtBytes(r.latest_bytes)) + '</b></span>' : "") +
          (r.genome_version ? '<span>策略 v' + esc(r.genome_version) + '</span>' : "") +
        '</div>' +
        '<div class="acts-row">' +
          (r.html_url ? '<a class="btn pri" href="' + esc(withToken(r.html_url)) + '" target="_blank" rel="noopener">阅读报告 ↗</a>' : "") +
          '<a class="btn" href="' + esc(withToken(r.stage_url)) + '" target="_blank" rel="noopener">作战大屏</a>' +
          (r.excel_download_url ? '<a class="btn" href="' + esc(withToken(r.excel_download_url)) + '">下载 Excel</a>' : "") +
          (r.html_download_url ? '<a class="btn" href="' + esc(withToken(r.html_download_url)) + '">下载 HTML</a>' : "") +
          recompBtn +
          '<span class="run-id">' + esc(r.run_id) + '</span>' +
        '</div>' +
      '</article>'
    );
  }

  function renderOtherCard(o) {
    return (
      '<article class="other-card">' +
        '<a class="ot" href="' + esc(withToken(o.url)) + '" target="_blank" rel="noopener">' + esc(o.title || o.id) + '</a>' +
        '<div class="om tnum">' + esc(fmtTime(o.updated_at)) + ' · ' + esc(fmtBytes(o.bytes)) + ' · ' + esc(o.kind) + '</div>' +
        '<div class="acts-row">' +
          '<a class="btn pri" href="' + esc(withToken(o.url)) + '" target="_blank" rel="noopener">打开 ↗</a>' +
          '<a class="btn" href="' + esc(withToken(o.download_url)) + '">下载 HTML</a>' +
          '<span class="run-id">' + esc(o.id) + '</span>' +
        '</div>' +
      '</article>'
    );
  }

  function renderList() {
    const content = document.getElementById("content");
    const q = curQuery.trim().toLowerCase();

    if (curFilter === "other") {
      const others = (DATA.other_reports || []).filter((o) => matchQuery(o, q));
      if (!others.length) {
        content.innerHTML = '<div class="empty">没有匹配的独立 HTML 交付物</div>';
        return;
      }
      content.innerHTML = '<div class="other-grid">' + others.map(renderOtherCard).join("") + '</div>';
      return;
    }

    let runs = (DATA.runs || []).filter((r) => {
      if (curFilter === "compiled" && r.status !== "compiled") return false;
      if (curFilter === "running" && r.status !== "running") return false;
      if (curFilter === "high" && !(r.fitness_score != null && Number(r.fitness_score) >= 85)) return false;
      return matchQuery(r, q);
    });

    runs = runs.slice().sort((a, b) => {
      if (curSort === "fitness") return (Number(b.fitness_score || -1) - Number(a.fitness_score || -1));
      if (curSort === "evidence") return (Number(b.evidence_total || 0) - Number(a.evidence_total || 0));
      const ra = a.status === "running" ? 1 : 0;
      const rb = b.status === "running" ? 1 : 0;
      if (ra !== rb) return rb - ra;
      return String(b.updated_at || "").localeCompare(String(a.updated_at || ""));
    });

    let htmlStr = "";
    if (runs.length) {
      htmlStr += '<div class="grid">' + runs.map(renderRunCard).join("") + '</div>';
    } else {
      htmlStr += '<div class="empty">没有符合条件的调研课题，换个关键词或筛选条件试试。</div>';
    }

    if (curFilter === "all" && (DATA.other_reports || []).length) {
      const others = (DATA.other_reports || []).filter((o) => matchQuery(o, q));
      if (others.length) {
        htmlStr += '<h2 class="sec-title">其他独立 HTML 报告与交付物 <span>' + others.length + ' 份</span></h2>';
        htmlStr += '<div class="other-grid">' + others.slice(0, 12).map(renderOtherCard).join("") + '</div>';
      }
    }

    content.innerHTML = htmlStr;

    content.querySelectorAll(".ver-sel").forEach((sel) => {
      sel.addEventListener("change", () => {
        if (sel.value) window.open(sel.value, "_blank", "noopener");
        sel.selectedIndex = 0;
      });
    });

    content.querySelectorAll("[data-recompile]").forEach((btn) => {
      btn.addEventListener("click", () => handleRecompile(btn.getAttribute("data-recompile")));
    });
    content.querySelectorAll("[data-illustrate]").forEach((btn) => {
      btn.addEventListener("click", () => handleIllustrate(btn.getAttribute("data-illustrate")));
    });
    content.querySelectorAll("[data-watch]").forEach((btn) => {
      btn.addEventListener("click", () => handleWatchFromRun(btn.getAttribute("data-watch")));
    });
  }

  async function handleIllustrate(runId) {
    if (!runId || busyIllustrate.has(runId)) return;
    if (!window.confirm("为「" + runId + "」提纯生成 2 张高信息密度中文一图流信息图并插入新版本报告吗？\n\n采用纯白底大字数值卡 + 落地流程图，约需 60–100 秒。")) return;
    busyIllustrate.add(runId);
    renderList();
    showToast("正在为 " + runId + " 提纯核心数据并绘制 AI 信息图，请稍候…", false);
    try {
      const resp = await fetch(withToken("/api/ext/research/illustrate"), {
        method: "POST",
        headers: hdrs(),
        body: JSON.stringify({ run_id: runId, max_images: 2 }),
      });
      const res = await resp.json();
      if (!resp.ok || !res.ok) {
        throw new Error(res.detail || res.error || ("HTTP " + resp.status));
      }
      showToast("信息图绘制完成！已生成含 " + (res.visuals_count || 0) + " 张高密度信息图的新版本。", false);
      await loadData();
      const newUrl = res.html_artifact && res.html_artifact.url ? withToken(res.html_artifact.url) : "";
      if (newUrl) window.open(newUrl, "_blank", "noopener");
    } catch (e) {
      showToast("信息图绘制失败：" + ((e && e.message) || e), true);
    } finally {
      busyIllustrate.delete(runId);
      renderList();
    }
  }

  async function handleRecompile(runId) {
    if (!runId || busyRecompile.has(runId)) return;
    if (!window.confirm("确定使用最新成稿引擎重新编译「" + runId + "」吗？\n\n不会覆盖历史版本，将生成一条新的 HTML + Excel 版本记录。")) return;
    busyRecompile.add(runId);
    renderList();
    showToast("正在用最新引擎重新编译 " + runId + "，请稍候…", false);
    try {
      const resp = await fetch(withToken("/api/ext/research/recompile"), {
        method: "POST",
        headers: hdrs(),
        body: JSON.stringify({ run_id: runId }),
      });
      const res = await resp.json();
      if (!resp.ok || !res.ok) {
        throw new Error(res.detail || res.error || ("HTTP " + resp.status));
      }
      showToast("重编完成！已生成新版本。", false);
      await loadData();
      const newUrl = res.html_artifact && res.html_artifact.url ? withToken(res.html_artifact.url) : "";
      if (newUrl) window.open(newUrl, "_blank", "noopener");
    } catch (e) {
      showToast("重编失败：" + ((e && e.message) || e), true);
    } finally {
      busyRecompile.delete(runId);
      renderList();
    }
  }

  async function loadData() {
    const errEl = document.getElementById("err-banner");
    errEl.hidden = true;
    try {
      const resp = await fetch(withToken("/api/ext/research/library/data?limit=120"), { headers: hdrs() });
      const res = await resp.json();
      if (!resp.ok || !res.ok) throw new Error(res.detail || res.error || ("HTTP " + resp.status));
      DATA = res;
      renderStats();
      renderList();
      document.getElementById("foot").textContent =
        "上次同步 " + fmtTime(res.generated_at) + " · 共 " + ((res.runs || []).length) + " 个调研课题 / " + ((res.other_reports || []).length) + " 份独立交付物";
    } catch (e) {
      errEl.hidden = false;
      document.getElementById("err-txt").textContent = "无法读取报告书架数据：" + ((e && e.message) || e);
      document.getElementById("content").innerHTML = '<div class="empty">数据加载失败，请点击右上角「重试」或检查后端服务状态。</div>';
    }
  }

  document.getElementById("search-inp").addEventListener("input", (e) => {
    curQuery = e.target.value || "";
    renderList();
  });
  document.getElementById("sort-sel").addEventListener("change", (e) => {
    curSort = e.target.value || "updated";
    renderList();
  });
  document.querySelectorAll("#filters .pill").forEach((p) => {
    p.addEventListener("click", () => {
      document.querySelectorAll("#filters .pill").forEach((x) => x.classList.remove("on"));
      p.classList.add("on");
      curFilter = p.getAttribute("data-filter") || "all";
      renderList();
    });
  });
  document.getElementById("btn-refresh").addEventListener("click", () => {
    loadData();
    loadRadar();
    loadProfiles();
  });
  document.getElementById("btn-retry").addEventListener("click", () => loadData());

  let RADAR = [];
  let PROFILES = [];
  const busyRadar = new Set();

  function switchTab(tab) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("on", b.getAttribute("data-tab") === tab));
    ["library", "radar", "profiles"].forEach((t) => {
      const el = document.getElementById("pane-" + t);
      if (el) el.hidden = (t !== tab);
    });
    if (tab === "radar") loadRadar();
    if (tab === "profiles") loadProfiles();
  }
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.addEventListener("click", () => switchTab(b.getAttribute("data-tab")));
  });

  function renderRadar() {
    const onN = RADAR.filter((m) => m.enabled !== false).length;
    const rlN = RADAR.reduce((a, m) => a + ((m.redlines || []).length), 0);
    const hitN = RADAR.filter((m) => (m.last_triggered_count || 0) > 0).length;
    const lastTs = RADAR.map((m) => m.last_checked_at || "").filter(Boolean).sort().pop() || "";
    document.getElementById("rad-kpi-on").textContent = onN;
    document.getElementById("rad-kpi-tot").textContent = "总计 " + RADAR.length + " 个";
    document.getElementById("rad-kpi-rl").textContent = rlN;
    document.getElementById("rad-kpi-hit").textContent = hitN;
    document.getElementById("rad-kpi-last").textContent = lastTs ? fmtTime(lastTs).slice(5) : "未巡检";

    const box = document.getElementById("radar-list");
    if (!RADAR.length) {
      box.innerHTML = '<div class="empty">还没有哨兵任务。你可以在「调研报告书架」中点击任意报告的「📡 开启哨兵盯盘」，或点右上角新建自定义哨兵。</div>';
      return;
    }
    box.innerHTML = RADAR.map((m) => {
      const trig = (m.last_triggered_count || 0) > 0;
      const latest = (m.history && m.history[0]) || null;
      const busy = busyRadar.has(m.id);
      const rls = (m.redlines || []).map((r) => '<span class="rl-chip' + (trig ? " hit" : "") + '">' + esc(r.signal) + (r.threshold ? " · " + esc(r.threshold) : "") + '</span>').join("");
      const itemsHtml = latest && (latest.items || []).length
        ? '<div class="feed-list">' + latest.items.slice(0, 4).map((it) =>
            '<div class="feed-item"><span class="feed-score' + (it.score >= 8 ? " hi" : "") + '">' + esc(it.score) + '分</span>' +
            '<a href="' + esc(it.url) + '" target="_blank" rel="noopener">' + esc(it.title) + '</a>' +
            (it.triggered_redlines && it.triggered_redlines.length ? ' <span class="badge" style="background:rgba(185,28,28,.12);color:var(--danger)">触发红线</span>' : "") +
            '<div style="color:var(--text-2);margin-top:3px">' + esc(it.summary) + '</div></div>'
          ).join("") + '</div>'
        : (latest ? '<div style="font-size:12px;color:var(--text-3)">上次巡检 ' + esc(fmtTime(latest.checked_at)) + '：增量 ' + esc(latest.new_found || 0) + ' 条，暂未发现高分风险。</div>' : "");
      return (
        '<article class="rad-card' + (trig ? " triggered" : "") + '">' +
          '<div class="rad-hd">' +
            '<div class="rad-title">' + esc(m.name) + '</div>' +
            '<div class="badges">' +
              '<span class="badge ' + (m.enabled !== false ? "running" : "draft") + '">' + (m.enabled !== false ? "监听中" : "已暂停") + '</span>' +
              '<span class="badge draft">' + esc(m.search_pack || "news") + ' · ' + esc(m.interval_hours || 24) + 'h</span>' +
              (trig ? '<span class="badge" style="background:rgba(185,28,28,.12);color:var(--danger)">触发 ' + esc(m.last_triggered_count) + ' 条红线</span>' : "") +
            '</div>' +
          '</div>' +
          '<div style="font-size:12.5px;color:var(--text-2)">关键词：' + esc((m.keywords || []).join(" / ")) + (m.webhook_url ? " · 已配置推送 Webhook" : " · 未配 Webhook") + '</div>' +
          (rls ? '<div class="rl-list">' + rls + '</div>' : "") +
          itemsHtml +
          '<div class="acts-row">' +
            '<button type="button" class="btn pri" data-rad-check="' + esc(m.id) + '"' + (busy ? " disabled" : "") + '>' + (busy ? "巡检中…" : "▶ 立即巡检") + '</button>' +
            '<button type="button" class="btn" data-rad-toggle="' + esc(m.id) + '">' + (m.enabled !== false ? "暂停" : "启用") + '</button>' +
            '<button type="button" class="btn" data-rad-edit="' + esc(m.id) + '">编辑/配推送</button>' +
            '<button type="button" class="btn" data-rad-del="' + esc(m.id) + '">删除</button>' +
            '<span class="run-id">' + esc(m.id) + '</span>' +
          '</div>' +
        '</article>'
      );
    }).join("");

    box.querySelectorAll("[data-rad-check]").forEach((b) => b.addEventListener("click", () => handleRadarCheck(b.getAttribute("data-rad-check"))));
    box.querySelectorAll("[data-rad-toggle]").forEach((b) => b.addEventListener("click", () => handleRadarToggle(b.getAttribute("data-rad-toggle"))));
    box.querySelectorAll("[data-rad-edit]").forEach((b) => b.addEventListener("click", () => openRadarModal(RADAR.find((x) => x.id === b.getAttribute("data-rad-edit")))));
    box.querySelectorAll("[data-rad-del]").forEach((b) => b.addEventListener("click", () => handleRadarDelete(b.getAttribute("data-rad-del"))));
  }

  async function loadRadar() {
    try {
      const resp = await fetch(withToken("/api/ext/research/radar/list"), { headers: hdrs() });
      const res = await resp.json();
      if (!resp.ok || !res.ok) throw new Error(res.detail || res.error || ("HTTP " + resp.status));
      RADAR = res.monitors || [];
      renderRadar();
    } catch (e) {
      document.getElementById("radar-list").innerHTML = '<div class="empty">读取哨兵失败：' + esc((e && e.message) || e) + '</div>';
    }
  }

  async function handleWatchFromRun(runId) {
    showToast("正在从报告 " + runId + " 导入预警红线…", false);
    try {
      const resp = await fetch(withToken("/api/ext/research/radar/from-run"), {
        method: "POST", headers: hdrs(), body: JSON.stringify({ run_id: runId }),
      });
      const res = await resp.json();
      if (!resp.ok || !res.ok) throw new Error(res.detail || res.error || ("HTTP " + resp.status));
      showToast(res.updated_existing ? "已同步更新现有哨兵红线！" : "哨兵已创建！可点击「立即巡检」或配置飞书/企微推送。", false);
      switchTab("radar");
    } catch (e) {
      showToast("导入哨兵失败：" + ((e && e.message) || e), true);
    }
  }

  async function handleRadarCheck(mid) {
    if (!mid || busyRadar.has(mid)) return;
    busyRadar.add(mid); renderRadar();
    showToast("正在执行多源增量巡检与红线研判…", false);
    try {
      const resp = await fetch(withToken("/api/ext/research/radar/check"), {
        method: "POST", headers: hdrs(), body: JSON.stringify({ monitor_id: mid }),
      });
      const res = await resp.json();
      if (!resp.ok || !res.ok) throw new Error(res.detail || res.error || ("HTTP " + resp.status));
      const r = res.result || {};
      showToast("巡检完成：新增 " + (r.new_found || 0) + " 条，高价值 " + (r.notable_count || 0) + " 条，触发红线 " + (r.triggered_count || 0) + " 条。", false);
      await loadRadar();
    } catch (e) {
      showToast("巡检失败：" + ((e && e.message) || e), true);
    } finally {
      busyRadar.delete(mid); renderRadar();
    }
  }

  async function handleRadarToggle(mid) {
    const m = RADAR.find((x) => x.id === mid);
    if (!m) return;
    const resp = await fetch(withToken("/api/ext/research/radar/update"), {
      method: "POST", headers: hdrs(), body: JSON.stringify({ monitor_id: mid, enabled: m.enabled === false }),
    });
    if (resp.ok) loadRadar();
  }

  async function handleRadarDelete(mid) {
    if (!window.confirm("确认删除该哨兵任务吗？")) return;
    const resp = await fetch(withToken("/api/ext/research/radar/delete"), {
      method: "POST", headers: hdrs(), body: JSON.stringify({ monitor_id: mid }),
    });
    if (resp.ok) { showToast("哨兵已删除", false); loadRadar(); }
  }

  function openRadarModal(m) {
    document.getElementById("radar-modal-title").textContent = m ? "编辑哨兵与推送通道" : "新建自定义哨兵";
    document.getElementById("rad-edit-id").value = m ? m.id : "";
    document.getElementById("rad-name").value = m ? m.name : "";
    document.getElementById("rad-kws").value = m ? (m.keywords || []).join(", ") : "";
    document.getElementById("rad-pack").value = m ? (m.search_pack || "news") : "news";
    document.getElementById("rad-interval").value = m ? (m.interval_hours || 24) : 24;
    document.getElementById("rad-redlines").value = m ? (m.redlines || []).map((r) => [r.signal, r.threshold, r.action].filter(Boolean).join(" | ")).join("\n") : "";
    document.getElementById("rad-webhook").value = m ? (m.webhook_url || "") : "";
    document.getElementById("radar-modal").classList.add("open");
  }
  document.getElementById("btn-new-radar").addEventListener("click", () => openRadarModal(null));
  document.getElementById("rad-cancel").addEventListener("click", () => document.getElementById("radar-modal").classList.remove("open"));
  document.getElementById("rad-test-wh").addEventListener("click", async () => {
    const u = document.getElementById("rad-webhook").value.trim();
    if (!u) return showToast("请先填写 Webhook 地址", true);
    const resp = await fetch(withToken("/api/ext/research/radar/test-webhook"), {
      method: "POST", headers: hdrs(), body: JSON.stringify({ webhook_url: u }),
    });
    const res = await resp.json();
    showToast(res.ok ? "测试推送成功！" : ("推送失败：" + (res.detail || res.error)), !res.ok);
  });
  document.getElementById("rad-save").addEventListener("click", async () => {
    const eid = document.getElementById("rad-edit-id").value.trim();
    const rls = document.getElementById("rad-redlines").value.split("\n").map((ln) => ln.trim()).filter(Boolean).map((ln) => {
      const ps = ln.split("|").map((x) => x.trim());
      return { signal: ps[0] || "", threshold: ps[1] || "", action: ps[2] || "" };
    }).filter((r) => r.signal);
    const payload = {
      name: document.getElementById("rad-name").value.trim(),
      keywords: document.getElementById("rad-kws").value.trim(),
      search_pack: document.getElementById("rad-pack").value,
      interval_hours: Number(document.getElementById("rad-interval").value || 24),
      redlines: rls,
      webhook_url: document.getElementById("rad-webhook").value.trim(),
    };
    const ep = eid ? "/api/ext/research/radar/update" : "/api/ext/research/radar/create";
    if (eid) payload.monitor_id = eid;
    const resp = await fetch(withToken(ep), { method: "POST", headers: hdrs(), body: JSON.stringify(payload) });
    const res = await resp.json();
    if (!resp.ok || !res.ok) return showToast("保存失败：" + (res.detail || res.error), true);
    document.getElementById("radar-modal").classList.remove("open");
    showToast("哨兵已保存", false);
    loadRadar();
  });

  function renderProfiles() {
    const box = document.getElementById("profiles-list");
    if (!PROFILES.length) {
      box.innerHTML = '<div class="empty">暂无调研模板</div>';
      return;
    }
    box.innerHTML = PROFILES.map((p) => (
      '<article class="prof-card">' +
        '<div class="prof-hd">' +
          '<div class="prof-title">' + esc(p.name) + '</div>' +
          '<span class="badge ' + (p.builtin ? "draft" : "compiled") + '">' + (p.builtin ? "内置模板" : "自定义") + '</span>' +
        '</div>' +
        '<div style="font-size:12.5px;color:var(--text-2)">' + esc(p.tagline || "") + '</div>' +
        '<div class="rl-list">' + (p.preferred_search_packs || []).map((pk) => '<span class="rl-chip">📦 ' + esc(pk) + '</span>').join("") + '</div>' +
        '<div class="prof-sec"><b>必覆维度：</b>' + esc((p.core_dimensions || []).join(" · ")) + '</div>' +
        '<div class="prof-sec"><b>红队重点：</b>' + esc((p.red_team_focus || []).join("；")) + '</div>' +
        '<div class="acts-row">' +
          '<button type="button" class="btn" data-prof-clone="' + esc(p.id) + '">' + (p.builtin ? "复制并自定义" : "编辑") + '</button>' +
          (!p.builtin ? '<button type="button" class="btn" data-prof-del="' + esc(p.id) + '">删除</button>' : "") +
          '<span class="run-id">' + esc(p.id) + '</span>' +
        '</div>' +
      '</article>'
    )).join("");
    box.querySelectorAll("[data-prof-clone]").forEach((b) => b.addEventListener("click", () => {
      const p = PROFILES.find((x) => x.id === b.getAttribute("data-prof-clone"));
      openProfModal(p, Boolean(p && p.builtin));
    }));
    box.querySelectorAll("[data-prof-del]").forEach((b) => b.addEventListener("click", async () => {
      const pid = b.getAttribute("data-prof-del");
      if (!window.confirm("确认删除自定义模板「" + pid + "」吗？")) return;
      const resp = await fetch(withToken("/api/ext/research/profiles/delete"), {
        method: "POST", headers: hdrs(), body: JSON.stringify({ id: pid }),
      });
      if (resp.ok) { showToast("已删除模板", false); loadProfiles(); }
    }));
  }

  async function loadProfiles() {
    try {
      const resp = await fetch(withToken("/api/ext/research/profiles"), { headers: hdrs() });
      const res = await resp.json();
      if (!resp.ok || !res.ok) throw new Error(res.detail || res.error || ("HTTP " + resp.status));
      PROFILES = res.profiles || [];
      renderProfiles();
    } catch (e) {
      document.getElementById("profiles-list").innerHTML = '<div class="empty">读取模板失败：' + esc((e && e.message) || e) + '</div>';
    }
  }

  function openProfModal(p, isClone) {
    document.getElementById("prof-id").value = p ? (isClone ? p.id + "-custom" : p.id) : "";
    document.getElementById("prof-name").value = p ? (isClone ? p.name + "（自定义）" : p.name) : "";
    document.getElementById("prof-tagline").value = p ? (p.tagline || "") : "";
    document.getElementById("prof-kws").value = p ? (p.match_keywords || []).join(", ") : "";
    document.getElementById("prof-packs").value = p ? (p.preferred_search_packs || []).join(", ") : "multi, news";
    document.getElementById("prof-dims").value = p ? (p.core_dimensions || []).join("\n") : "";
    document.getElementById("prof-rt").value = p ? (p.red_team_focus || []).join("\n") : "";
    document.getElementById("prof-calc").value = p ? (p.calc_focus || "") : "";
    document.getElementById("prof-rubric").value = p ? (p.editorial_rubric || "") : "";
    document.getElementById("prof-modal").classList.add("open");
  }
  document.getElementById("btn-new-profile").addEventListener("click", () => openProfModal(null, false));
  document.getElementById("prof-cancel").addEventListener("click", () => document.getElementById("prof-modal").classList.remove("open"));
  document.getElementById("prof-save").addEventListener("click", async () => {
    const payload = {
      id: document.getElementById("prof-id").value.trim(),
      name: document.getElementById("prof-name").value.trim(),
      tagline: document.getElementById("prof-tagline").value.trim(),
      match_keywords: document.getElementById("prof-kws").value.trim(),
      preferred_search_packs: document.getElementById("prof-packs").value.trim(),
      core_dimensions: document.getElementById("prof-dims").value.trim(),
      red_team_focus: document.getElementById("prof-rt").value.trim(),
      calc_focus: document.getElementById("prof-calc").value.trim(),
      editorial_rubric: document.getElementById("prof-rubric").value.trim(),
    };
    const resp = await fetch(withToken("/api/ext/research/profiles/save"), {
      method: "POST", headers: hdrs(), body: JSON.stringify(payload),
    });
    const res = await resp.json();
    if (!resp.ok || !res.ok) return showToast("保存失败：" + (res.detail || res.error), true);
    document.getElementById("prof-modal").classList.remove("open");
    showToast("模板已保存并热生效！", false);
    loadProfiles();
  });

  loadData();
})();
</script>
</body>
</html>
"""


def render_library_html(token: str = "") -> str:
    """Return the self-contained Research Report Library / Radar / Profiles HTML page."""
    tok_js = json.dumps(str(token or "").strip())
    return _LIBRARY_HTML.replace("__INITIAL_TOKEN__", tok_js)


def dispatch_get(path: str, q_fn: Callable[..., Any], *, research_dir: str, artifact_dir: str, active_runs: list[dict[str, Any]]) -> tuple[int, str, bytes] | None:
    """Unified GET dispatcher for library, sentinel radar, and research profiles."""
    if path == "/api/ext/research/library":
        return 200, "text/html; charset=utf-8", render_library_html(str(q_fn("token", "") or "")).encode("utf-8")
    if path == "/api/ext/research/library/data":
        data = build_library_payload(research_dir, artifact_dir, active_runs, int(q_fn("limit", 100) or 100))
        return 200, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode("utf-8")
    if path == "/api/ext/research/radar/list":
        import research_radar
        mons = research_radar.list_monitors(research_dir)
        return 200, "application/json; charset=utf-8", json.dumps({"ok": True, "monitors": mons}, ensure_ascii=False).encode("utf-8")
    if path == "/api/ext/research/profiles":
        import research_profiles
        profs = research_profiles.list_profiles(custom_dir=os.path.join(research_dir, "custom_profiles"))
        return 200, "application/json; charset=utf-8", json.dumps({"ok": True, "profiles": profs}, ensure_ascii=False).encode("utf-8")
    return None


def dispatch_post(
    path: str,
    body: dict[str, Any],
    *,
    research_dir: str,
    artifact_dir: str,
    cfg: dict[str, Any],
    create_artifact_fn: Callable[..., dict[str, Any]],
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None,
    fallback_image_fn: Callable[[str], tuple[bytes, str, str]] | None,
    active_runs: list[dict[str, Any]],
) -> tuple[int, dict[str, Any]] | None:
    """Unified POST dispatcher for recompile, infographics, sentinel radar, and custom profiles."""
    b = body if isinstance(body, dict) else {}
    if path == "/api/ext/research/recompile":
        res = recompile_run(research_dir, artifact_dir, str(b.get("run_id") or "").strip(), create_artifact_fn, llm_call_fn, active_runs)
        code = 200 if res.get("ok") else (404 if res.get("error") == "run_not_found" else 409)
        return code, res
    if path == "/api/ext/research/illustrate":
        res = illustrate_run(
            research_dir, artifact_dir, str(b.get("run_id") or "").strip(),
            cfg=cfg, create_artifact_fn=create_artifact_fn, llm_call_fn=llm_call_fn,
            fallback_image_fn=fallback_image_fn, active_runs=active_runs, max_images=int(b.get("max_images") or 2),
        )
        code = 200 if res.get("ok") else (404 if res.get("error") == "run_not_found" else (409 if res.get("error") == "run_is_active" else 400))
        return code, res

    if path.startswith("/api/ext/research/radar/"):
        import research_radar
        if path == "/api/ext/research/radar/from-run":
            res = research_radar.create_monitor_from_run(
                research_dir, str(b.get("run_id") or "").strip(),
                webhook_url=str(b.get("webhook_url") or ""),
                interval_hours=int(b.get("interval_hours") or 24),
                notify_mode=str(b.get("notify_mode") or "triggered_only"),
            )
            return (200 if res.get("ok") else 404), res
        if path == "/api/ext/research/radar/create":
            res = research_radar.create_custom_monitor(research_dir, b)
            return (200 if res.get("ok") else 400), res
        if path == "/api/ext/research/radar/update":
            res = research_radar.update_monitor(research_dir, str(b.get("monitor_id") or ""), b)
            return (200 if res.get("ok") else 404), res
        if path == "/api/ext/research/radar/delete":
            res = research_radar.delete_monitor(research_dir, str(b.get("monitor_id") or ""))
            return (200 if res.get("ok") else 404), res
        if path == "/api/ext/research/radar/check":
            res = research_radar.run_monitor_check(
                research_dir, str(b.get("monitor_id") or ""),
                llm_call_fn=llm_call_fn, notify=bool(b.get("notify", True)),
            )
            return (200 if res.get("ok") else 404), res
        if path == "/api/ext/research/radar/test-webhook":
            res = research_radar.test_webhook(str(b.get("webhook_url") or ""))
            return (200 if res.get("ok") else 400), res

    if path.startswith("/api/ext/research/profiles/"):
        import research_profiles
        cdir = os.path.join(research_dir, "custom_profiles")
        if path == "/api/ext/research/profiles/save":
            res = research_profiles.save_custom_profile(cdir, b)
            return (200 if res.get("ok") else 400), res
        if path == "/api/ext/research/profiles/delete":
            res = research_profiles.delete_custom_profile(cdir, str(b.get("id") or ""))
            return (200 if res.get("ok") else 400), res

    return None
