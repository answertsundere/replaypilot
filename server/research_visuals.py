# -*- coding: utf-8 -*-
"""Pluggable AI High-Density Knowledge Infographic module (v0.58.0).

Distills real numbers, comparisons, causal flows, moats, and redline thresholds
from a deep-research report into 1-2 crisp 16:9 Chinese one-pager infographics
that help readers absorb core conclusions fast (McKinsey / Visual Capitalist style).
Supports any OpenAI-compatible Images API (`/v1/images/generations`) out of the box,
plus an optional host-provided fallback callable for private deployments.
"""
from __future__ import annotations

import base64
import concurrent.futures
import io
import json
import re
import urllib.error
import urllib.request
from typing import Any, Callable


def _strip_think_and_fence(text: str) -> str:
    s = re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.S | re.I).strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s).strip()
    return s


def _extract_json_obj(text: str) -> dict[str, Any] | None:
    s = _strip_think_and_fence(text)
    if not s:
        return None
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    i = s.find("{")
    j = s.rfind("}")
    if i != -1 and j > i:
        try:
            obj = json.loads(re.sub(r",\s*([}\]])", r"\1", s[i:j + 1]))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _clean_line(text: Any, limit: int = 36) -> str:
    s = str(text or "")
    s = re.sub(r"\[E\d+\]", "", s)
    s = re.sub(r"\*\*|`", "", s)
    s = re.sub(r"\s+", " ", s).strip(" ；;，,。:：|-—")
    if len(s) > limit:
        s = s[:limit].rstrip(" ，,、；;（(")
    return s


def _infographic_style_rules() -> str:
    return (
        "排版与视觉规范：顶级咨询公司（麦肯锡 / Visual Capitalist 风格）的 16:9 横版高清中文一图流信息图。"
        "强制使用纯白色画布背景（#FFFFFF）与浅灰卡片分区（#F3F4F6），严禁使用深色、黑色或深蓝整页背景！"
        "主标题用深靛蓝（#1e293b）粗体，重点卡片用翡翠绿（#0f766e）、赤陶橙（#c96442）、深靛蓝（#1e293b）实心圆角色块配大号纯白文字，"
        "警示红线用正红（#dc2626）实心卡配纯白文字。"
        "字号与字数硬红线：全图文字总量严格控制在 90–130 字以内，只保留 3 个宽敞大区、不超过 12 个大号文字块；"
        "所有汉字与数字使用超大粗体简体中文无衬线黑体（等效字号 ≥24px），留足卡片内边距与行距；"
        "图内尽量使用纯简体中文与阿拉伯数字，避免生僻英文缩写（如把 P&L 写成 利润影响、把 RPE 写成 人均产值）；"
        "严禁任何 2×3 密集小表格、双层堆叠柱状图、细坐标轴或小号括号注释，确保每一个数字与汉字 100% 锐利精确、零乱码。"
        "所有画面空间 100% 用于呈现数据对比卡、因果箭头、流程框图与红线卡片，严禁无意义的风景、建筑、水晶或装饰性插画。"
    )


def _summarize_calc_log(calc: dict[str, Any] | None) -> str:
    if not isinstance(calc, dict):
        return ""
    label = _clean_line(calc.get("label") or calc.get("title") or "最新定量验算", 32)
    res = calc.get("result")
    if isinstance(res, dict):
        pairs = []
        for k, v in list(res.items())[:6]:
            vs = _clean_line(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v), 28)
            pairs.append(f"{_clean_line(k, 16)}={vs}")
        if pairs:
            return f"{label}：" + "，".join(pairs)
    out = _clean_line(calc.get("stdout") or calc.get("output") or "", 140)
    return f"{label}：{out}" if out else ""


def _extract_report_facts_pack(brain: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    pb = brief.get("strategic_playbook") if isinstance(brief.get("strategic_playbook"), dict) else {}
    bc = pb.get("bluf_card") if isinstance(pb.get("bluf_card"), dict) else {}
    fs = pb.get("future_scenarios") if isinstance(pb.get("future_scenarios"), dict) else {}
    evs = brain.get("evidence") or []
    t1_n = sum(1 for e in evs if isinstance(e, dict) and str(e.get("tier") or "") == "T1")
    ev_count = t1_n or len(evs)

    headline = _clean_line(brief.get("headline") or brain.get("goal") or "深度研究核心洞见", 48)
    verdict = _clean_line(bc.get("verdict") or headline, 60)
    hard_proofs = [_clean_line(x, 32) for x in (bc.get("hard_proofs") or [])[:3] if _clean_line(x, 32)]
    do_now = [_clean_line(x, 28) for x in (bc.get("do_now") or [])[:3] if _clean_line(x, 28)]
    cut_now = [_clean_line(x, 28) for x in (bc.get("cut_now") or [])[:3] if _clean_line(x, 28)]

    quant_rows: list[str] = []
    dm = brief.get("decision_matrix") if isinstance(brief.get("decision_matrix"), dict) else {}
    for row in (dm.get("rows") or [])[:3]:
        if isinstance(row, list) and row:
            cells = [_clean_line(c, 12) for c in row[:3] if _clean_line(c, 12)]
            if len(cells) >= 2:
                quant_rows.append(f"{cells[0]} {' '.join(cells[1:-1])}：{cells[-1]}".replace("  ", " ").replace(" ：", "："))
            elif cells:
                quant_rows.append(cells[0])

    chart_summaries: list[str] = []
    for ch in (brief.get("charts") or [])[:2]:
        if not isinstance(ch, dict):
            continue
        t = _clean_line(ch.get("title") or "", 24)
        unit = _clean_line(ch.get("unit") or "", 10)
        labels = [_clean_line(x, 12) for x in (ch.get("labels") or [])[:4]]
        s0 = (ch.get("series") or [{}])[0] if isinstance(ch.get("series"), list) and ch.get("series") else {}
        vals = (s0.get("values") or [])[:4] if isinstance(s0, dict) else []
        if labels and vals:
            pairs = [f"{labels[i]} {vals[i]}{unit}" for i in range(min(len(labels), len(vals)))]
            chart_summaries.append(f"{t}（{', '.join(pairs)}）")

    calcs = [c for c in (brain.get("calc_logs") or []) if isinstance(c, dict)]
    latest_calc = _summarize_calc_log(calcs[-1]) if calcs else ""

    truths = []
    for k in (brief.get("key_findings") or [])[:3]:
        if isinstance(k, dict) and k.get("title"):
            truths.append({
                "title": _clean_line(k.get("title"), 22),
                "detail": _clean_line(k.get("detail"), 32),
            })

    pitfalls = []
    for pf in (brief.get("pitfalls") or [])[:3]:
        if isinstance(pf, dict) and pf.get("title"):
            pitfalls.append({
                "title": _clean_line(pf.get("title"), 20),
                "fix": _clean_line(pf.get("fix") or pf.get("why"), 24),
            })

    phases = []
    for i, it in enumerate((pb.get("how_to_execute") or [])[:3], 1):
        if isinstance(it, dict):
            phases.append({
                "phase": _clean_line(it.get("phase") or f"阶段{i}", 16),
                "objective": _clean_line(it.get("objective") or "", 20),
                "kpi": _clean_line(it.get("kpi") or it.get("threshold") or "", 20),
            })

    moats = []
    for it in (pb.get("solution_stress_test") or [])[:4]:
        if isinstance(it, dict) and it.get("moat_or_lever"):
            moats.append({
                "name": _clean_line(it.get("moat_or_lever"), 16),
                "verdict": _clean_line(it.get("verdict") or "阶段性窗口", 8),
            })

    scenarios = []
    for it in (fs.get("scenarios") or [])[:3]:
        if isinstance(it, dict) and it.get("name"):
            scenarios.append({
                "name": _clean_line(it.get("name"), 14),
                "probability": _clean_line(it.get("probability") or "", 8),
                "response": _clean_line(it.get("response") or "", 18),
            })

    warnings = []
    for w in (fs.get("early_warnings") or [])[:4]:
        if isinstance(w, dict) and w.get("signal"):
            warnings.append({
                "signal": _clean_line(w.get("signal"), 12),
                "threshold": _clean_line(w.get("threshold") or "", 14),
            })

    return {
        "headline": headline,
        "evidence_count": ev_count,
        "verdict": verdict,
        "hard_proofs": hard_proofs,
        "do_now": do_now,
        "cut_now": cut_now,
        "quant_rows": quant_rows,
        "chart_summaries": chart_summaries,
        "latest_calc": latest_calc,
        "truths": truths,
        "pitfalls": pitfalls,
        "phases": phases,
        "moats": moats,
        "scenarios": scenarios,
        "warnings": warnings,
    }


def _fallback_visual_specs(brain: dict[str, Any], brief: dict[str, Any], max_images: int = 2) -> list[dict[str, Any]]:
    fp = _extract_report_facts_pack(brain, brief)
    short_h = fp["headline"][:14]

    # Card 1: one-pager core truths & quantitative comparison (STRICTLY sparse big text, 3 bars max)
    left_lines = []
    if fp["quant_rows"]:
        left_lines.extend(fp["quant_rows"][:3])
    elif fp["chart_summaries"]:
        left_lines.extend(fp["chart_summaries"][:1])
    elif fp["hard_proofs"]:
        left_lines.extend(fp["hard_proofs"][:3])
    if not left_lines:
        left_lines = [fp["verdict"][:18]]

    right_lines = []
    for t in fp["truths"][:3]:
        right_lines.append(f"{t['title'][:6]}：{t['detail'][:11]}")
    if not right_lines:
        for pf in fp["pitfalls"][:3]:
            right_lines.append(f"避坑：{pf['title'][:11]}")
    if not right_lines:
        right_lines = [f"要点：{x[:11]}" for x in fp["do_now"][:3]] or ["核心结论以正文为准"]

    bottom_items = []
    if fp["warnings"]:
        bottom_items = [f"{w['signal'][:5]}{w['threshold'][:6]}".strip() for w in fp["warnings"][:3]]
    elif fp["cut_now"]:
        bottom_items = [x[:9] for x in fp["cut_now"][:3]]
    else:
        bottom_items = [t["title"][:9] for t in fp["truths"][:3]] or ["盯紧核心红线"]

    onepager_prompt = (
        f"制作一张纯白底极简高信息密度中文一图流信息图（#FFFFFF 纯白背景、全图≤130字、超大粗体黑体、零小字）：\n"
        f"【顶部主标题】：{short_h[:14]}\n"
        f"【副标题】：{fp['verdict'][:18]}\n\n"
        f"【左区：核心算账对比】（不要画坐标轴细柱！改为 3 张宽敞横向实心圆角数值卡，每卡左对齐短名≤6字、右对齐超大加粗纯白数字，严禁双层叠柱与下方KPI小框）：\n"
        + "\n".join(f"- {ln[:30]}" for ln in left_lines[:3])
        + "\n\n【右区：三大反直觉真相】（垂直 3 张浅灰圆角卡片配深靛蓝大字，每卡仅 2 行：短标题≤6字 + 纯中文结论≤10字）：\n"
        + "\n".join(f"- {ln}" for ln in right_lines[:3])
        + "\n\n【底部横条：三条熔断红线】（并排 3 张正红实心圆角预警卡配纯白大字，每张严格≤9字）：\n"
        + " | ".join(f"{i+1}. {it[:9]}" for i, it in enumerate(bottom_items[:3]))
        + "\n\n"
        + _infographic_style_rules()
    )

    # Card 2: blueprint execution flow + SINGLE right module (moats OR scenarios) + 3 short redlines
    bp_left = []
    for i, ph in enumerate(fp["phases"][:3], 1):
        act = ph["objective"][:12] or ph["kpi"][:12]
        bp_left.append(f"阶段{i} {ph['phase'][:6]}\n{act}")
    if not bp_left:
        bp_left = [f"步骤{i+1}\n{x[:12]}" for i, x in enumerate(fp["do_now"][:3])] or ["阶段1\n试点验证", "阶段2\n规模复制", "阶段3\n稳态运营"]

    if fp["moats"]:
        bp_right_hd = "护城河真伪评级"
        bp_right = []
        for m in fp["moats"][:3]:
            v = "真壁垒" if "真壁垒" in m["verdict"] else ("易击穿" if "击穿" in m["verdict"] else "窗口期")
            bp_right.append(f"{m['name'][:8]}  [{v}]")
    elif fp["scenarios"]:
        bp_right_hd = "未来情景权重"
        bp_right = [f"{sc['name'][:8]}  {sc['probability']}" for sc in fp["scenarios"][:3]]
    else:
        bp_right_hd = "关键决策重点"
        bp_right = [f"{x[:10]}" for x in fp["do_now"][:3]] or ["按阶段复盘验收"]

    bp_bottom = [f"{w['signal'][:5]}{w['threshold'][:6]}".strip() for w in fp["warnings"][:3]]
    if not bp_bottom:
        bp_bottom = [f"避坑：{p['title'][:7]}" for p in fp["pitfalls"][:3]] or ["月度复盘核心指标"]

    blueprint_prompt = (
        f"制作一张极简高信息密度中文架构与决策信息图（全图≤130字、超大粗体黑体、零小字）：\n"
        f"【顶部主标题】：{short_h[:14]}：落地路线\n"
        f"【副标题】：三阶段流程 · 关键评级 · 盯盘红线\n\n"
        f"【左区：三阶段落地流程】（3 张 ↓ 箭头连接大卡片，每卡仅 2 行大字）：\n"
        + "\n↓\n".join(bp_left[:3])
        + f"\n\n【右区：{bp_right_hd}】（仅放此 1 个模块，3 行大卡片加粗体胶囊，不写长句解释）：\n"
        + "\n".join(f"- {ln}" for ln in bp_right[:3])
        + "\n\n【底部横条：三大盯盘红线】（并排 3 张红色预警卡，每张严格≤10字，不写黄红灯两行小字）：\n"
        + " | ".join(f"{i+1}. {it[:10]}" for i, it in enumerate(bp_bottom[:3]))
        + "\n\n"
        + _infographic_style_rules()
    )

    specs = [
        {
            "slot": "onepager",
            "title": f"{short_h}：一图看懂真相与算账",
            "caption": fp["verdict"][:55],
            "tags": ["核心算账", "真相纠偏", "底线红线"],
            "prompt": onepager_prompt[:2600],
        },
        {
            "slot": "blueprint",
            "title": f"{short_h}：落地架构与决策路径",
            "caption": "汇总分阶段执行动作、壁垒真伪评级与月度盯盘红线。",
            "tags": ["落地流程", "壁垒评级", "预警哨兵"],
            "prompt": blueprint_prompt[:2600],
        },
    ]
    return specs[:max(1, min(int(max_images or 2), 2))]


def _normalize_slot(raw_slot: str, idx: int) -> str:
    s = str(raw_slot or "").strip().lower()
    if s in ("onepager", "hero"):
        return "onepager"
    if s in ("blueprint", "architecture"):
        return "blueprint"
    return "onepager" if idx == 0 else "blueprint"


def build_visual_specs(
    brain: dict[str, Any],
    brief: dict[str, Any],
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    max_images: int = 2,
) -> list[dict[str, Any]]:
    """Distill 1-2 high-density Chinese knowledge infographic prompts from real report facts."""
    lim = max(1, min(int(max_images or 2), 2))
    fb = _fallback_visual_specs(brain, brief, max_images=lim)
    if not callable(llm_call_fn):
        return fb

    fp = _extract_report_facts_pack(brain, brief)
    ctx_lines = [
        f"报告总标题：{fp['headline']}",
        f"实证数量：{fp['evidence_count']} 条",
        f"核心拍板：{fp['verdict']}",
    ]
    if fp["latest_calc"]:
        ctx_lines.append(f"最新定量验算（最高权威）：{fp['latest_calc']}")
    if fp["chart_summaries"]:
        ctx_lines.append("图表核心数据：\n" + "\n".join(f"- {x}" for x in fp["chart_summaries"]))
    if fp["quant_rows"]:
        ctx_lines.append("对比矩阵：\n" + "\n".join(f"- {x}" for x in fp["quant_rows"]))
    if fp["hard_proofs"]:
        ctx_lines.append("硬证据要点：\n" + "\n".join(f"- {x}" for x in fp["hard_proofs"]))
    if fp["truths"]:
        ctx_lines.append("核心发现：\n" + "\n".join(f"- {t['title']}：{t['detail']}" for t in fp["truths"]))
    if fp["pitfalls"]:
        ctx_lines.append("常见误区与规避：\n" + "\n".join(f"- 误区：{p['title']} → 规避：{p['fix']}" for p in fp["pitfalls"]))
    if fp["do_now"]:
        ctx_lines.append("立刻推进：" + "；".join(fp["do_now"]))
    if fp["cut_now"]:
        ctx_lines.append("立刻砍掉：" + "；".join(fp["cut_now"]))
    if fp["phases"]:
        ctx_lines.append("分阶段落地：\n" + "\n".join(f"- {p['phase']}：{p['objective']}（验收：{p['kpi']}）" for p in fp["phases"]))
    if fp["moats"]:
        ctx_lines.append("护城河评级：\n" + "\n".join(f"- {m['name']} → {m['verdict']}" for m in fp["moats"]))
    if fp["scenarios"]:
        ctx_lines.append("未来情景：\n" + "\n".join(f"- {s['name']}({s['probability']})：{s['response']}" for s in fp["scenarios"]))
    if fp["warnings"]:
        ctx_lines.append("预警哨兵红线：\n" + "\n".join(f"- {w['signal']}：{w['threshold']}" for w in fp["warnings"]))
    ctx = "\n\n".join(ctx_lines)

    sys_msg = (
        "你是麦肯锡 × Visual Capitalist 首席信息设计师。"
        "请把这份深度调研的核心事实提纯成 2 张**大字稀疏、零乱码的高信息密度中文一图流信息图**的生图指令 JSON。\n"
        "核心原则：全图文字总量严格控制在 **90–130 字以内**，只留 3 个宽敞大区、不超过 12 个大号文字块，"
        "确保每个汉字与阿拉伯数字等效字号 ≥24px、100% 锐利精确！\n\n"
        "1. slot=`onepager`（核心真相与算账一图流）严格结构（强制纯白画布背景 #FFFFFF，严禁深色整页背景！）：\n"
        "   - 顶部：主标题（≤14字）+ 1 行副标题（≤18字）\n"
        "   - 左区（`核心算账对比`）：**不要画细柱状图或坐标轴！改为 3 张宽敞横向实心圆角数值对比卡（翡翠绿/深靛蓝/赤陶橙配纯白大字）+ 底部 1 条正红风险卡**。每张卡左对齐短名（≤6字）、右对齐超大加粗核心数字（如 `方案A 80人` | `10812万`、`方案C 35人` | `9216万`、`方案B 20人` | `5846万`），底部正红卡写最坏情景（如 `激进翻车：亏损 -1938万`）。\n"
        "   - 右区（`三大反直觉真相`）：**垂直排列 3 张浅灰圆角卡片配深靛蓝大字**（严禁拆成 3×2 六个小格子！），每张卡仅 2 行：`短标题（≤6字）` + `纯中文结论（≤10字）`。\n"
        "   - 底部（`三条熔断红线`）：**并排 3 张正红实心圆角预警卡配纯白大字**，每张严格 ≤9 字（如 `返工率 > 25%`、`AI支出 > 0.12%`、`关键人离职波动`）。\n\n"
        "2. slot=`blueprint`（落地架构与壁垒决策图）严格结构：\n"
        "   - 顶部：主标题（≤14字）+ 1 行副标题（≤18字）\n"
        "   - 左区（`三阶段落地流程`）：**3 张自上而下 ↓ 箭头连接的大卡片**，每张卡严格仅 2 行大字：`阶段名（≤6字）` + `1 句动作与硬指标（≤12字）`。\n"
        "   - 右区（**二选一，严禁同时堆两个模块！**）：优先画 `护城河真伪评级`（3 行大卡片：杠杆名 ≤8 字 + 粗体大胶囊 `真壁垒` / `窗口期` / `易击穿`，**不要再加长句解释**）；若无护城河数据则画 `未来情景权重`（3 条单行粗进度条：情景名 ≤8 字 + 超大百分比）。\n"
        "   - 底部（`三大盯盘红线`）：**并排 3 张红色预警卡**，每张严格 ≤10 字（只放指标名+红线阈值，严禁分两行写黄灯/红灯小字！）。\n\n"
        "铁律：\n"
        "- `prompt` 必须用**中文**写出清晰分区与准确文字。\n"
        "- 宁可精简字数放大字号，也绝不为了塞满信息而缩小字体；图内每个阿拉伯数字必须 100% 忠实于输入材料，严禁改动或拼接数字。\n"
        "- 严禁任何无意义的装饰插画、风景、建筑或空洞隐喻。\n"
        "- `title` ≤20 字中文；`caption` ≤55 字中文；`tags` 为 3 个 ≤10 字中文短标签。\n"
        "严格只输出一个合法 JSON 对象：\n"
        '{"visuals":[{"slot":"onepager","title":"...","caption":"...","tags":["标签1","标签2","标签3"],"prompt":"..."},'
        '{"slot":"blueprint","title":"...","caption":"...","tags":["标签1","标签2","标签3"],"prompt":"..."}]}'
    )
    style_rules = _infographic_style_rules()
    try:
        resp = llm_call_fn([{"role": "system", "content": sys_msg}, {"role": "user", "content": ctx}], False)
        raw = str(((resp or {}).get("message") or {}).get("content") or "")
        obj = _extract_json_obj(raw)
        rows = (obj or {}).get("visuals") if isinstance(obj, dict) else None
        if isinstance(rows, list) and rows:
            out: list[dict[str, Any]] = []
            for idx, item in enumerate(rows[:lim]):
                if not isinstance(item, dict):
                    continue
                pr = str(item.get("prompt") or "").strip()
                if len(pr) < 30:
                    continue
                slot = _normalize_slot(item.get("slot"), idx)
                if "排版与视觉规范" not in pr and "防乱码铁律" not in pr:
                    pr = pr.rstrip() + "\n\n" + style_rules
                tags = [str(t).strip()[:10] for t in (item.get("tags") or []) if str(t).strip()][:3]
                fb_item = fb[min(idx, len(fb) - 1)]
                out.append({
                    "slot": slot,
                    "title": str(item.get("title") or fb_item["title"]).strip()[:24],
                    "caption": str(item.get("caption") or fb_item["caption"]).strip()[:60],
                    "tags": tags or fb_item["tags"],
                    "prompt": pr[:2600],
                })
            if out:
                return out
    except Exception:
        pass
    return fb


def _normalize_images_endpoint(api_url: str) -> str:
    u = str(api_url or "").strip().rstrip("/")
    if not u:
        return ""
    if u.endswith("/images/generations"):
        return u
    if u.endswith("/v1"):
        return u + "/images/generations"
    return u + "/v1/images/generations"


def generate_image_openai(
    prompt: str,
    *,
    api_url: str,
    api_key: str = "",
    model: str = "",
    size: str = "1536x1024",
    timeout: int = 120,
) -> tuple[bytes, str]:
    """Call any OpenAI-compatible `/v1/images/generations` endpoint and return `(image_bytes, mime)`."""
    ep = _normalize_images_endpoint(api_url)
    if not ep.startswith(("http://", "https://")):
        raise ValueError("image_api_url must start with http:// or https://")
    hdrs = {"Content-Type": "application/json"}
    if str(api_key or "").strip():
        hdrs["Authorization"] = f"Bearer {str(api_key).strip()}"

    body: dict[str, Any] = {
        "model": str(model or "gpt-image-1").strip(),
        "prompt": str(prompt or "").strip(),
        "n": 1,
    }
    if size:
        body["size"] = str(size).strip()

    for attempt in range(2):
        req = urllib.request.Request(
            ep,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=hdrs,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            break
        except urllib.error.HTTPError as he:
            err_txt = he.read().decode("utf-8", "replace")[:400]
            if he.code == 400 and attempt == 0 and "size" in err_txt.lower() and "size" in body:
                body.pop("size", None)
                continue
            raise RuntimeError(f"images_api HTTP {he.code}: {err_txt}")
    else:
        raise RuntimeError("images_api failed")

    arr = data.get("data") if isinstance(data, dict) else None
    if not isinstance(arr, list) or not arr or not isinstance(arr[0], dict):
        raise RuntimeError("images_api returned empty data[]")
    first = arr[0]
    if first.get("b64_json"):
        raw = base64.b64decode(first["b64_json"])
        mime = "image/jpeg" if raw[:3] == b"\xff\xd8\xff" else "image/png"
        return raw, mime
    if first.get("url"):
        dl_req = urllib.request.Request(str(first["url"]), headers={"User-Agent": "ResearchCopilot/0.58"})
        with urllib.request.urlopen(dl_req, timeout=60) as dr:
            raw = dr.read(20 * 1024 * 1024)
            ct = str(dr.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        mime = ct if ct.startswith("image/") else ("image/jpeg" if raw[:3] == b"\xff\xd8\xff" else "image/png")
        return raw, mime
    raise RuntimeError("images_api response missing b64_json and url")


def compress_to_data_uri(
    raw_bytes: bytes,
    mime: str = "image/png",
    max_w: int = 1600,
    quality: int = 90,
) -> tuple[str, str, int]:
    """Compress infographic bytes to a sharp inline JPEG data URI (4:4:4 subsampling) when Pillow is available."""
    out_bytes = raw_bytes
    out_mime = mime or "image/png"
    try:
        from PIL import Image  # optional

        im = Image.open(io.BytesIO(raw_bytes))
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            conv = im.convert("RGBA") if im.mode == "P" else im
            bg.paste(conv, mask=conv.split()[-1] if conv.mode in ("RGBA", "LA") else None)
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        if im.width > max_w:
            nh = max(1, int(round(im.height * (max_w / float(im.width)))))
            im = im.resize((max_w, nh), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=int(quality), subsampling=0, optimize=True)
        out_bytes = buf.getvalue()
        out_mime = "image/jpeg"
    except Exception:
        pass
    b64 = base64.b64encode(out_bytes).decode("ascii")
    return f"data:{out_mime};base64,{b64}", out_mime, len(out_bytes)


def generate_report_visuals(
    brain: dict[str, Any],
    brief: dict[str, Any],
    *,
    cfg: dict[str, Any] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
    fallback_image_fn: Callable[[str], tuple[bytes, str, str]] | None = None,
    max_images: int = 2,
) -> dict[str, Any]:
    """Distill report facts and generate persisted inline Chinese infographics via pluggable image provider."""
    c = cfg or {}
    img_url = str(c.get("image_api_url") or "").strip()
    img_key = str(c.get("image_api_key") or "").strip()
    img_model = str(c.get("image_model") or "").strip()

    if not img_url and not callable(fallback_image_fn):
        return {
            "ok": False,
            "error": "image_provider_not_configured",
            "detail": "未配置生图接口：请在插件「高级设置」中填写 OpenAI 兼容生图接口地址（image_api_url，支持 OpenAI / Flux / SiliconFlow 等 /v1/images/generations 接口）。",
        }

    specs = build_visual_specs(brain, brief, llm_call_fn=llm_call_fn, max_images=max_images)

    def _gen_one(sp: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None, str]:
        try:
            if img_url:
                raw, mime = generate_image_openai(
                    sp["prompt"], api_url=img_url, api_key=img_key, model=img_model,
                )
                prov = "openai_images_api"
            else:
                raw, mime, prov = fallback_image_fn(sp["prompt"])
            if not raw:
                return None, f"{sp['slot']}: empty image bytes", ""
            data_uri, out_mime, out_sz = compress_to_data_uri(raw, mime=mime)
            return {
                "slot": sp["slot"],
                "title": sp["title"],
                "caption": sp["caption"],
                "tags": sp["tags"],
                "data_uri": data_uri,
                "mime": out_mime,
                "bytes": out_sz,
                "prompt": sp["prompt"],
            }, None, prov or "custom"
        except Exception as exc:
            return None, f"{sp['slot']}: {str(exc)[:180]}", ""

    visuals: list[dict[str, Any]] = []
    errors: list[str] = []
    used_prov = ""
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(2, len(specs))) as ex:
        futs = [ex.submit(_gen_one, sp) for sp in specs]
        for fut in futs:
            item, err, prov = fut.result()
            if item:
                visuals.append(item)
                if prov and not used_prov:
                    used_prov = prov
            elif err:
                errors.append(err)

    if not visuals:
        return {
            "ok": False,
            "error": "image_generation_failed",
            "detail": "；".join(errors[:3]) or "生图返回为空",
            "errors": errors,
        }
    return {
        "ok": True,
        "provider": used_prov or ("openai_images_api" if img_url else "custom"),
        "visuals": visuals,
        "errors": errors,
    }
