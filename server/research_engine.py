# -*- coding: utf-8 -*-
"""Frontier Self-Evolving Deep Research Engine (v0.48.0).

Zero external dependencies (Python 3.10+ stdlib only).
Implements:
  1. Externalized persistent ResearchBrain (directions tree w/ L1-L3 depth,
     Bayesian hypotheses w/ Reviewer #2 re-verification lock, self-questioning
     queue, T1-T3 graded evidence store, host yield stats, wave tracking).
  2. MCTS / UCT priority scoring with anomaly bonus and explicit pruning/rescue.
  3. Hard Convergence Gate + In-Loop Cognitive Wave Meta-Optimizer.
  4. Dual-loop bounded RSI genome (research_genome.json):
     - Inner loop: real-time host failure/403 tracking + auto-demotion + low-yield
       direction auto-pruning + L2 drill targeting between cognitive waves.
     - Outer loop: anti-inflation run fitness evaluation, candidate genome mutation,
       historical replay verification, promotion only without regression, 1-click rollback.
  5. Smart hybrid concurrent web_fetch_batch with 0ms browser-first routing.
  6. Strict AST-validated sandboxed Python quantitative verifier (run_safe_calc).
  7. Isolated Adversarial Reviewer #2 (no Explorer chat history leakage).
  8. Dual-deliverable report compiler (interactive HTML + 3-sheet Excel workbook).
"""
from __future__ import annotations

import ast
import collections
import concurrent.futures
import copy
import datetime as dt
import html as _html
import io
import itertools
import json
import math
import os
import re
import statistics
import threading
import time
import urllib.parse
import uuid
from typing import Any, Callable

_LOCK = threading.RLock()
_FINALIZE_FLAGS: dict[str, bool] = {}

DEFAULT_BROWSER_FIRST_HOSTS = [
    "x.com",
    "twitter.com",
    "reddit.com",
    "www.reddit.com",
    "old.reddit.com",
    "v2ex.com",
    "www.v2ex.com",
    "reuters.com",
    "www.reuters.com",
    "sec.gov",
    "www.sec.gov",
    "axios.com",
    "www.axios.com",
    "forbes.com",
    "www.forbes.com",
    "zhihu.com",
    "www.zhihu.com",
    "zhuanlan.zhihu.com",
    "weibo.com",
    "passport.weibo.com",
    "xiaohongshu.com",
    "www.xiaohongshu.com",
    "arena.ai",
    "chat.openai.com",
    "claude.ai",
    "www.bls.gov",
    "www.gartner.com",
    "www.bcg.com",
    "www.pwc.com",
    "www.spglobal.com",
    "www.weforum.org",
    "www.businesswire.com",
    "static.cninfo.com.cn",
]

DEFAULT_GENOME: dict[str, Any] = {
    "version": 1,
    "parent_version": 0,
    "created_at": "2026-12-28T00:00:00",
    "note": "Seed research genome (v1)",
    "triage_weights": {
        "info_gain": 0.35,
        "relevance": 0.30,
        "novelty": 0.15,
        "verifiability": 0.20,
    },
    "uct_c": 1.35,
    "anomaly_bonus": 0.85,
    "red_team_every_steps": 8,
    "min_red_team_rounds": 2,
    "wave_compact_steps": 24,
    "max_open_high_q": 0,
    "min_t1_ratio": 0.45,
    "min_cross_verified_ratio": 0.50,
    "browser_first_hosts": list(DEFAULT_BROWSER_FIRST_HOSTS),
    "query_tactics": [
        "Prefer concise 2-7 keyword queries targeting primary docs, GitHub releases/issues, papers, and benchmarks.",
        "Always search explicitly for limitations, regressions, failures, and independent replications.",
    ],
    "red_team_directives": [
        "Audit every quantitative claim for hidden hardware, pricing, date, or benchmark-subset assumptions.",
        "Reject or request major revision for claims supported only by T3 media rewrites or a single promotional post.",
        "Generate concrete falsification queries targeting GitHub issues, negative user reports, or primary papers.",
    ],
    "fitness_score": None,
}

_SAFE_IMPORTS = {"math", "statistics", "json", "datetime", "collections", "itertools", "re"}
_FORBIDDEN_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "getattr", "setattr",
    "delattr", "globals", "locals", "vars", "dir", "input", "breakpoint",
    "exit", "quit", "help", "memoryview", "object", "type", "super",
}
_SAFE_BUILTINS: dict[str, Any] = {
    "abs": abs, "all": all, "any": any, "bool": bool, "dict": dict,
    "enumerate": enumerate, "filter": filter, "float": float, "frozenset": frozenset,
    "int": int, "isinstance": isinstance, "len": len, "list": list, "map": map,
    "max": max, "min": min, "pow": pow, "print": None, "range": range,
    "reversed": reversed, "round": round, "set": set, "sorted": sorted,
    "str": str, "sum": sum, "tuple": tuple, "zip": zip, "True": True, "False": False, "None": None,
}


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _safe_id(s: str) -> str:
    t = re.sub(r"[^a-zA-Z0-9_-]", "_", str(s or "").strip())[:64]
    return t or ("r_" + uuid.uuid4().hex[:10])


def _host_of(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(str(url or "").strip()).hostname or "").lower()
    except Exception:
        return ""


def _atomic_write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp." + uuid.uuid4().hex[:6]
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _read_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return copy.deepcopy(default)
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return copy.deepcopy(default)


def _clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
    except Exception:
        return default
    if math.isnan(x) or math.isinf(x):
        return default
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# Genome & Dual-Loop RSI Storage
# ---------------------------------------------------------------------------

def _genome_path(store_dir: str) -> str:
    return os.path.join(store_dir, "research_genome.json")


def _lineage_path(store_dir: str) -> str:
    return os.path.join(store_dir, "genome_lineage.json")


def _history_path(store_dir: str) -> str:
    return os.path.join(store_dir, "history_runs.json")


def _run_path(store_dir: str, run_id: str) -> str:
    return os.path.join(store_dir, "runs", _safe_id(run_id) + ".json")


def load_genome(store_dir: str) -> dict[str, Any]:
    with _LOCK:
        g = _read_json(_genome_path(store_dir), DEFAULT_GENOME)
        if not isinstance(g, dict) or "triage_weights" not in g:
            g = copy.deepcopy(DEFAULT_GENOME)
        for k, v in DEFAULT_GENOME.items():
            if k not in g:
                g[k] = copy.deepcopy(v)
        # Union DEFAULT_BROWSER_FIRST_HOSTS so upgraded servers inherit newly added anti-bot domains
        merged_hosts: list[str] = []
        seen_hosts: set[str] = set()
        raw_hosts = g.get("browser_first_hosts")
        if isinstance(raw_hosts, list):
            for h in raw_hosts:
                hs = str(h or "").strip().lower()
                if hs and hs not in seen_hosts:
                    seen_hosts.add(hs)
                    merged_hosts.append(hs)
        for h in DEFAULT_BROWSER_FIRST_HOSTS:
            hs = str(h or "").strip().lower()
            if hs and hs not in seen_hosts:
                seen_hosts.add(hs)
                merged_hosts.append(hs)
        g["browser_first_hosts"] = merged_hosts
        return g


def save_genome(store_dir: str, genome: dict[str, Any], push_lineage: bool = True) -> dict[str, Any]:
    with _LOCK:
        _atomic_write_json(_genome_path(store_dir), genome)
        if push_lineage:
            lin = _read_json(_lineage_path(store_dir), [])
            if not isinstance(lin, list):
                lin = []
            ver = int(genome.get("version") or 1)
            if not any(int(x.get("version") or 0) == ver for x in lin):
                lin.append(copy.deepcopy(genome))
            else:
                lin = [copy.deepcopy(genome) if int(x.get("version") or 0) == ver else x for x in lin]
            _atomic_write_json(_lineage_path(store_dir), lin[-50:])
        return genome


def get_genome_overview(store_dir: str) -> dict[str, Any]:
    with _LOCK:
        active = load_genome(store_dir)
        lin = _read_json(_lineage_path(store_dir), [])
        hist = _read_json(_history_path(store_dir), [])
        if not lin:
            lin = [copy.deepcopy(active)]
        return {
            "ok": True,
            "active": active,
            "lineage_count": len(lin),
            "lineage": [
                {
                    "version": x.get("version"),
                    "parent_version": x.get("parent_version"),
                    "created_at": x.get("created_at"),
                    "fitness_score": x.get("fitness_score"),
                    "note": x.get("note"),
                    "red_team_every_steps": x.get("red_team_every_steps"),
                    "uct_c": x.get("uct_c"),
                    "browser_first_count": len(x.get("browser_first_hosts") or []),
                }
                for x in lin[-20:]
            ],
            "history_runs": len(hist) if isinstance(hist, list) else 0,
        }


def rollback_genome(store_dir: str, version: int) -> dict[str, Any]:
    with _LOCK:
        target_ver = int(version or 0)
        lin = _read_json(_lineage_path(store_dir), [])
        hit = next((x for x in lin if int(x.get("version") or 0) == target_ver), None)
        if not hit:
            if target_ver == 1:
                hit = copy.deepcopy(DEFAULT_GENOME)
            else:
                return {"ok": False, "error": "version_not_found", "message": f"未找到基因版本 v{target_ver}"}
        restored = copy.deepcopy(hit)
        _atomic_write_json(_genome_path(store_dir), restored)
        return {"ok": True, "active": restored, "message": f"已回滚至研究策略基因 v{target_ver}"}


# ---------------------------------------------------------------------------
# ResearchBrain lifecycle
# ---------------------------------------------------------------------------

def new_brain(run_id: str, goal: str = "", budget_min: int = 15, genome_version: int = 1, profile_id: str = "") -> dict[str, Any]:
    rid = _safe_id(run_id)
    now = _now_iso()
    pid = str(profile_id or "").strip().lower()
    if not pid:
        try:
            import research_profiles as _rp
            pid = _rp.match_profile(goal).get("id") or "default"
        except Exception:
            pid = "default"
    return {
        "run_id": rid,
        "goal": str(goal or "")[:2000],
        "profile_id": pid,
        "budget_min": max(1, int(budget_min or 15)),
        "genome_version": int(genome_version or 1),
        "created_at": now,
        "updated_at": now,
        "seq": 0,
        "directions": [],
        "hypotheses": [],
        "questions": [],
        "evidence": [],
        "host_stats": {},
        "demoted_hosts": [],
        "unreachable_hosts": [],
        "unreachable_counts": {},
        "steering_notes": [],
        "early_finalize": False,
        "early_finalize_granted": False,
        "provenance_enforced": False,
        "fetched_urls": [],
        "phase": 1,
        "empty_exit_strikes": 0,
        "last_wave_step_count": 0,
        "wave_index": 1,
        "last_wave_ev_count": 0,
        "last_wave_rt_count": 0,
        "no_new_evidence_waves": 0,
        "red_team_logs": [],
        "calc_logs": [],
        "rsi_events": [],
        "last_red_team_step": 0,
        "last_eval": None,
        "compiled_reports": [],
        "wave_snapshots": [],
    }


def load_brain(store_dir: str, run_id: str, goal: str = "", budget_min: int = 15) -> dict[str, Any]:
    with _LOCK:
        p = _run_path(store_dir, run_id)
        b = _read_json(p, None)
        if not isinstance(b, dict) or not b.get("run_id"):
            g = load_genome(store_dir)
            b = new_brain(run_id, goal=goal, budget_min=budget_min, genome_version=int(g.get("version") or 1))
            _atomic_write_json(p, b)
        elif goal and not b.get("goal"):
            b["goal"] = str(goal)[:2000]
        b.setdefault("wave_index", 1)
        b.setdefault("wave_snapshots", [])
        b.setdefault("last_wave_ev_count", 0)
        b.setdefault("last_wave_rt_count", 0)
        b.setdefault("no_new_evidence_waves", 0)
        b.setdefault("early_finalize_granted", False)
        b.setdefault("demoted_hosts", [])
        b.setdefault("unreachable_hosts", [])
        b.setdefault("unreachable_counts", {})
        b.setdefault("provenance_enforced", False)
        b.setdefault("fetched_urls", [])
        b.setdefault("phase", 1)
        b.setdefault("empty_exit_strikes", 0)
        b.setdefault("last_wave_step_count", 0)
        return b


def save_brain(store_dir: str, brain: dict[str, Any]) -> None:
    with _LOCK:
        brain["updated_at"] = _now_iso()
        _atomic_write_json(_run_path(store_dir, str(brain.get("run_id") or "default")), brain)


# ---------------------------------------------------------------------------
# Cross-topic isolation & safe archive (v0.52.1)
# ---------------------------------------------------------------------------

_TOPIC_STOP_WORDS = {
    "深度调研", "调研任务", "深度研究", "研究课题", "尽职调查", "调研", "研究", "分析", "报告",
    "证据", "一手", "假设", "红队", "沙盒", "定量", "算账", "选型", "落地", "方案", "对比",
    "工程", "评估", "测试", "实测", "生产", "环境", "开源", "项目", "框架", "工具", "模型",
    "任务", "业务", "背景", "边界", "核心", "刚需", "排除", "部署", "支持", "必须", "产出",
    "结论", "出处", "交叉", "验证", "复盘", "踩坑", "配置", "清单", "交付", "交互", "表格",
    "agent", "ai", "llm", "api", "github", "html", "excel", "python", "json", "tco",
    "2024", "2025", "2026", "2027", "the", "and", "for", "with", "from",
}
_TOPIC_STOP_BIGRAMS = {
    "请帮", "帮我", "做一", "一次", "深度", "调研", "研任", "任务", "研究", "分析", "报告",
    "证据", "假设", "红队", "沙盒", "选型", "落地", "方案", "对比", "评估", "实测", "生产",
    "环境", "开源", "框架", "工具", "核心", "边界", "业务", "背景", "必须", "产出", "结论",
    "出处", "交叉", "验证", "复盘", "踩坑", "配置", "清单", "交付", "可以", "需要", "用于",
    "我们", "以及", "或者", "如果", "因为", "进行", "实现", "支持", "基于", "面向", "针对",
    "关于", "如何", "哪些", "什么", "一个", "一套", "一种", "明确", "严格", "优先", "直接",
    "自动", "不能", "不要", "没有", "是否", "通过", "使用", "运行", "执行", "完成", "生成",
    "输出", "整理", "汇总", "建立", "先拆", "拆解", "至少", "方向", "子方", "细分", "审稿",
    "闭环", "复审", "标出", "成立", "残余", "风险", "销项", "全部", "高优", "追问", "计算",
    "禁止", "心算", "分别", "对比", "并发", "下", "的", "了", "在", "是", "和", "与", "或",
    "于", "对", "将", "为", "及", "等", "下需", "需求", "工程", "尽职", "调查", "真实",
    "可靠", "稳定", "成本", "价格", "性能", "问题", "数据", "来源", "信息", "文档", "官方",
    "社区", "一手", "独立", "域名", "最新", "详细", "完整", "综合", "最终", "自动", "交互",
}
_TOPIC_CONT_RE = re.compile(
    r"^\s*(?:请|帮我|帮忙|再|也|顺便|麻烦|还想|另外){0,3}(?:"
    r"继续|接着|断点续跑|恢复|continue|resume|当前页面已确认|我已完成页面验证|重新成稿|提前成稿"
    r"|补充|细化|深入|展开|修改|重做|重跑|重编|更新|调整|核实|验证|加上|去掉|补一下|查一下"
    r"|把上[面次一]|针对上[面次一]|基于上[面次一]|刚才那|这份报告|上面那|[hdqe]\d+\b"
    r")",
    re.I,
)
_TOPIC_NEW_HEADER_RE = re.compile(
    r"^\s*(?:#+\s*)?(?:调研任务|深度调研|研究课题|尽职调查|请帮我做一次深度调研|帮我做一次深度调研|帮我深度调研)"
)


def _topic_tokens(text: Any) -> set[str]:
    s = str(text or "").lower()
    if not s:
        return set()
    # Keep first ~1200 chars so long prompts stay fast & centered on topic core
    s = s[:1200]
    toks: set[str] = set()
    for m in re.findall(r"[a-z0-9][a-z0-9._+-]{1,24}", s):
        t = m.strip("._+-")
        if len(t) >= 2 and t not in _TOPIC_STOP_WORDS and not t.isdigit():
            toks.add(t)
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", s):
        for i in range(len(seg) - 1):
            bg = seg[i : i + 2]
            if bg not in _TOPIC_STOP_BIGRAMS:
                toks.add(bg)
    return toks


def _topic_overlap(a: Any, b: Any) -> tuple[float, float]:
    ta = _topic_tokens(a)
    tb = _topic_tokens(b)
    if not ta or not tb:
        return 0.0, 0.0
    inter = len(ta & tb)
    jacc = inter / float(len(ta | tb))
    cont = inter / float(min(len(ta), len(tb)))
    return jacc, cont


def is_new_research_topic(old_brain: dict[str, Any] | None, new_text: str) -> bool:
    """Detect when a user sends a brand-new research topic inside a conversation that already holds a prior brain."""
    if not isinstance(old_brain, dict):
        return False
    has_data = bool(
        old_brain.get("goal")
        or old_brain.get("directions")
        or old_brain.get("hypotheses")
        or old_brain.get("evidence")
        or old_brain.get("compiled_reports")
    )
    if not has_data:
        return False
    txt = str(new_text or "").strip()
    if len(txt) < 16:
        return False
    if _TOPIC_CONT_RE.match(txt):
        return False
    jacc, cont = _topic_overlap(old_brain.get("goal") or "", txt)
    if old_brain.get("compiled_reports") and len(txt) >= 18 and jacc < 0.12 and cont < 0.22:
        return True
    if (old_brain.get("evidence") or old_brain.get("directions")):
        if (_TOPIC_NEW_HEADER_RE.match(txt) or len(txt) >= 120) and jacc < 0.08 and cont < 0.15:
            return True
    return False


def archive_and_reset_brain(
    store_dir: str,
    run_id: str,
    goal: str,
    budget_min: int = 15,
    genome: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    """Archive existing brain under runs/archive/ and initialize a clean ResearchBrain for the new topic."""
    with _LOCK:
        p = _run_path(store_dir, run_id)
        arch_fp = ""
        if os.path.isfile(p):
            arch_dir = os.path.join(store_dir, "runs", "archive")
            os.makedirs(arch_dir, exist_ok=True)
            ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            rid = _safe_id(run_id)
            arch_fp = os.path.join(arch_dir, f"{rid}.{ts}.json")
            # Avoid collision if called twice in same second
            idx = 1
            while os.path.exists(arch_fp):
                arch_fp = os.path.join(arch_dir, f"{rid}.{ts}_{idx}.json")
                idx += 1
            with open(p, "rb") as src_fh:
                raw_bytes = src_fh.read()
            with open(arch_fp, "wb") as dst_fh:
                dst_fh.write(raw_bytes)
        g = genome if isinstance(genome, dict) else load_genome(store_dir)
        fresh = new_brain(run_id, goal=goal, budget_min=budget_min, genome_version=int(g.get("version") or 1))
        _atomic_write_json(p, fresh)
        return fresh, arch_fp


def list_runs(store_dir: str, limit: int = 20) -> list[dict[str, Any]]:
    runs_dir = os.path.join(store_dir, "runs")
    if not os.path.isdir(runs_dir):
        return []
    items = []
    for fn in os.listdir(runs_dir):
        if not fn.endswith(".json"):
            continue
        fp = os.path.join(runs_dir, fn)
        try:
            b = _read_json(fp, {})
            if not isinstance(b, dict) or not b.get("run_id"):
                continue
            items.append({
                "run_id": b.get("run_id"),
                "goal": str(b.get("goal") or "")[:120],
                "updated_at": b.get("updated_at"),
                "directions": len(b.get("directions") or []),
                "hypotheses": len(b.get("hypotheses") or []),
                "evidence": len(b.get("evidence") or []),
                "red_team_runs": len(b.get("red_team_logs") or []),
                "fitness": (b.get("last_eval") or {}).get("fitness_score"),
                "genome_version": b.get("genome_version"),
            })
        except Exception:
            continue
    items.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
    return items[:max(1, int(limit or 20))]


def request_early_finalize(run_id: str, store_dir: str = "") -> dict[str, Any]:
    rid = _safe_id(run_id)
    with _LOCK:
        _FINALIZE_FLAGS[rid] = True
        if store_dir:
            p = _run_path(store_dir, rid)
            if os.path.exists(p):
                b = _read_json(p, None)
                if isinstance(b, dict):
                    b["early_finalize"] = True
                    _atomic_write_json(p, b)
    return {"ok": True, "run_id": rid, "early_finalize": True}


def pop_early_finalize(run_id: str, brain: dict[str, Any] | None = None) -> bool:
    rid = _safe_id(run_id)
    with _LOCK:
        flag = bool(_FINALIZE_FLAGS.pop(rid, False))
        if isinstance(brain, dict) and brain.get("early_finalize"):
            brain["early_finalize"] = False
            flag = True
        return flag


# ---------------------------------------------------------------------------
# MCTS / UCT Priority Scoring
# ---------------------------------------------------------------------------

def compute_uct_scores(brain: dict[str, Any], genome: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    g = genome or DEFAULT_GENOME
    w = g.get("triage_weights") or DEFAULT_GENOME["triage_weights"]
    c = _clamp(g.get("uct_c"), 0.2, 4.0, 1.35)
    anom_w = _clamp(g.get("anomaly_bonus"), 0.0, 3.0, 0.85)
    dirs = brain.get("directions") or []
    hyps = brain.get("hypotheses") or []
    qs = brain.get("questions") or []

    n_total = max(1, sum(max(0, int(d.get("visits") or 0)) for d in dirs) + len(dirs))
    active = []
    for d in dirs:
        did = str(d.get("id") or "")
        sc = d.get("scores") or {}
        base = (
            _clamp(w.get("info_gain"), 0, 1, 0.35) * _clamp(sc.get("info_gain"), 0, 10, 6.0)
            + _clamp(w.get("relevance"), 0, 1, 0.30) * _clamp(sc.get("relevance"), 0, 10, 6.0)
            + _clamp(w.get("novelty"), 0, 1, 0.15) * _clamp(sc.get("novelty"), 0, 10, 5.0)
            + _clamp(w.get("verifiability"), 0, 1, 0.20) * _clamp(sc.get("verifiability"), 0, 10, 5.0)
        ) / 10.0  # normalized 0..1

        visits = max(0, int(d.get("visits") or 0))
        t1_hits = max(0, int(d.get("t1_hits") or 0))
        contra = max(0, int(d.get("contradictions_found") or 0))
        yield_q = (t1_hits * 0.35 + contra * 0.75) / max(1.0, visits)
        q_val = min(2.0, base + min(1.0, yield_q))
        explore = c * math.sqrt(math.log(1.0 + n_total) / (1.0 + visits))

        d_hyps = [h for h in hyps if str(h.get("direction_id") or "") == did]
        d_qs = [q for q in qs if str(q.get("direction_id") or "") == did and q.get("status") == "open"]
        anomaly = 0.0
        if any(h.get("status") in ("refuted", "contested") for h in d_hyps):
            anomaly += anom_w
        if any(q.get("kind") == "falsify" for q in d_qs):
            anomaly += anom_w * 0.5
        if d.get("status") == "deep_dive":
            anomaly += 0.25

        uct = round(q_val + explore + anomaly, 4)
        d["uct_score"] = uct
        if d.get("status") not in ("pruned", "done"):
            active.append(d)
    active.sort(key=lambda x: (-float(x.get("uct_score") or 0), str(x.get("id") or "")))
    return active


def _next_id(brain: dict[str, Any], prefix: str, coll_key: str) -> str:
    existing = {str(x.get("id") or "") for x in (brain.get(coll_key) or [])}
    n = len(existing) + 1
    while f"{prefix}{n}" in existing:
        n += 1
    return f"{prefix}{n}"


# ---------------------------------------------------------------------------
# Unreachable Host Circuit-Breaker (v0.50.0)
# ---------------------------------------------------------------------------

_UNREACHABLE_TOKENS = (
    "err_connection_closed", "err_connection_reset", "err_timed_out",
    "err_name_not_resolved", "err_ssl", "err_tunnel_connection_failed",
    "err_connection_refused", "err_address_unreachable", "net::err_",
    "connection reset", "connection closed", "ssl handshake",
)


def is_unreachable_host(brain: dict[str, Any] | None, url_or_host: str) -> bool:
    if not isinstance(brain, dict):
        return False
    h = _host_of(url_or_host) if "://" in str(url_or_host or "") else str(url_or_host or "").strip().lower()
    if not h:
        return False
    bad = {str(x).lower() for x in (brain.get("unreachable_hosts") or [])}
    return h in bad or any(h.endswith("." + x) for x in bad if x)


def record_unreachable_host(brain: dict[str, Any] | None, url_or_host: str, error: str = "") -> bool:
    if not isinstance(brain, dict):
        return False
    el = str(error or "").lower()
    if not any(tok in el for tok in _UNREACHABLE_TOKENS):
        return False
    h = _host_of(url_or_host) if "://" in str(url_or_host or "") else str(url_or_host or "").strip().lower()
    if not h:
        return False
    cnts = brain.setdefault("unreachable_counts", {})
    cnts[h] = int(cnts.get(h) or 0) + 1
    bad = brain.setdefault("unreachable_hosts", [])
    if h not in bad:
        bad.append(h)
        if len(bad) > 40:
            del bad[:-40]
        brain.setdefault("rsi_events", []).append({
            "ts": _now_iso(),
            "loop": "inner",
            "kind": "host_unreachable",
            "host": h,
            "reason": f"网络层彻底不可达（{str(error)[:80]}），本轮已熔断拉黑，不再反复打开该域名。",
        })
        return True
    return False


# ---------------------------------------------------------------------------
# Provenance Lock: Track actually fetched/read URLs in this run (v0.48.1)
# ---------------------------------------------------------------------------

def _norm_provenance_url(url: str) -> str:
    s = str(url or "").strip()
    if not s or not re.match(r"^https?://", s, re.I):
        return ""
    try:
        sp = urllib.parse.urlsplit(s)
        scheme = sp.scheme.lower()
        host = (sp.hostname or "").lower()
        if not host:
            return ""
        path = (sp.path or "").rstrip("/")
        norm = f"{scheme}://{host}{path}"
        if sp.query:
            norm += "?" + sp.query
        return norm[:300]
    except Exception:
        return ""


def record_fetched_url(brain: dict[str, Any] | None, url: str) -> None:
    if not isinstance(brain, dict):
        return
    norm = _norm_provenance_url(url)
    if not norm:
        return
    lst = brain.setdefault("fetched_urls", [])
    if norm not in lst:
        lst.append(norm)
        if len(lst) > 400:
            del lst[:-400]


def is_url_fetched(brain: dict[str, Any] | None, url: str) -> bool:
    if not isinstance(brain, dict):
        return False
    norm = _norm_provenance_url(url)
    if not norm:
        return False
    fetched = brain.get("fetched_urls") or []
    if norm in fetched:
        return True
    try:
        sp = urllib.parse.urlsplit(norm)
        host = (sp.hostname or "").lower()
        path = (sp.path or "").rstrip("/")
        for fu in fetched:
            sf = urllib.parse.urlsplit(str(fu))
            fhost = (sf.hostname or "").lower()
            fpath = (sf.path or "").rstrip("/")
            if host and fhost == host:
                if fpath == path:
                    return True
                if path and fpath and (fpath.startswith(path + "/") or path.startswith(fpath + "/")):
                    return True
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Brain Mutation Operations (tool handler core)
# ---------------------------------------------------------------------------

def apply_brain_action(
    brain: dict[str, Any],
    action: str,
    payload: dict[str, Any] | None = None,
    genome: dict[str, Any] | None = None,
) -> dict[str, Any]:
    act = str(action or "summary").strip().lower()
    p = payload if isinstance(payload, dict) else {}
    g = genome or DEFAULT_GENOME
    now = _now_iso()

    if act == "summary":
        ranked = compute_uct_scores(brain, g)
        return {"ok": True, "action": "summary", "brain": brain_ui_payload(brain, g), "top_directions": [d["id"] for d in ranked[:4]]}

    if act in ("add_direction", "add_directions"):
        raw_list = p.get("directions") if isinstance(p.get("directions"), list) else ([p] if p.get("title") else [])
        added = []
        for item in raw_list[:15]:
            if not isinstance(item, dict):
                continue
            ttl = str(item.get("title") or "").strip()[:140]
            if not ttl:
                continue
            dup = next((d for d in brain["directions"] if str(d.get("title") or "").strip().lower() == ttl.lower()), None)
            if dup:
                added.append(dup["id"])
                continue
            did = str(item.get("id") or "").strip()[:16] or _next_id(brain, "D", "directions")
            sc_in = item.get("scores") if isinstance(item.get("scores"), dict) else {}
            st = str(item.get("status") or "candidate").strip().lower()
            if st not in ("candidate", "deep_dive", "light_scan", "done", "pruned"):
                st = "candidate"
            parent_id = str(item.get("parent_id") or "").strip()[:16]
            raw_depth = item.get("depth")
            if raw_depth is None:
                depth = 2 if parent_id else 1
                if parent_id:
                    pd = next((x for x in brain["directions"] if str(x.get("id") or "") == parent_id), None)
                    if pd:
                        depth = int(pd.get("depth") or 1) + 1
            else:
                depth = int(_clamp(raw_depth, 1, 3, 2 if parent_id else 1))
            depth = max(1, min(3, depth))
            d = {
                "id": did,
                "title": ttl,
                "parent_id": parent_id,
                "depth": depth,
                "status": st,
                "scores": {
                    "info_gain": _clamp(sc_in.get("info_gain", item.get("info_gain", 6)), 0, 10, 6),
                    "relevance": _clamp(sc_in.get("relevance", item.get("relevance", 6)), 0, 10, 6),
                    "novelty": _clamp(sc_in.get("novelty", item.get("novelty", 5)), 0, 10, 5),
                    "verifiability": _clamp(sc_in.get("verifiability", item.get("verifiability", 5)), 0, 10, 5),
                },
                "rationale": str(item.get("rationale") or item.get("reason") or "")[:300],
                "visits": int(item.get("visits") or 0),
                "t1_hits": 0,
                "contradictions_found": 0,
                "uct_score": 0.0,
                "created_at": now,
            }
            brain["directions"].append(d)
            if parent_id:
                pd = next((x for x in brain["directions"] if str(x.get("id") or "") == parent_id), None)
                if pd and pd.get("status") == "candidate":
                    pd["status"] = "deep_dive"
            added.append(did)
        ranked = compute_uct_scores(brain, g)
        return {"ok": True, "action": act, "added": added, "top_uct": [{"id": d["id"], "title": d["title"], "uct": d["uct_score"]} for d in ranked[:5]]}

    if act == "triage_direction":
        did = str(p.get("id") or p.get("direction_id") or "").strip()
        d = next((x for x in brain["directions"] if str(x.get("id") or "") == did), None)
        if not d:
            return {"ok": False, "error": "direction_not_found", "message": f"未找到方向 {did}"}
        st = str(p.get("status") or "").strip().lower()
        if st in ("candidate", "deep_dive", "light_scan", "done", "pruned"):
            d["status"] = st
        if isinstance(p.get("scores"), dict):
            for k in ("info_gain", "relevance", "novelty", "verifiability"):
                if k in p["scores"]:
                    d["scores"][k] = _clamp(p["scores"][k], 0, 10, d["scores"][k])
        if p.get("rationale") or p.get("reason"):
            d["rationale"] = str(p.get("rationale") or p.get("reason"))[:300]
        if p.get("visit_inc"):
            d["visits"] = max(0, int(d.get("visits") or 0)) + int(p.get("visit_inc") or 0)
        ranked = compute_uct_scores(brain, g)
        return {"ok": True, "action": act, "direction": d, "top_uct": [{"id": x["id"], "uct": x["uct_score"]} for x in ranked[:5]]}

    if act == "rescue_direction":
        did = str(p.get("id") or p.get("direction_id") or "").strip()
        d = next((x for x in brain["directions"] if str(x.get("id") or "") == did), None)
        if not d:
            return {"ok": False, "error": "direction_not_found"}
        d["status"] = "deep_dive"
        d["rationale"] = (str(p.get("reason") or "用户手动从已剪枝列表捞回深挖"))[:300]
        brain["steering_notes"].append({"ts": now, "note": f"用户已捞回方向 {did}「{d.get('title')}」，请优先升级深挖。", "consumed": False})
        compute_uct_scores(brain, g)
        return {"ok": True, "action": act, "direction": d}

    if act in ("add_hypothesis", "add_hypotheses"):
        raw_list = p.get("hypotheses") if isinstance(p.get("hypotheses"), list) else ([p] if p.get("statement") else [])
        added = []
        for item in raw_list[:10]:
            if not isinstance(item, dict):
                continue
            stmt = str(item.get("statement") or "").strip()[:800]
            if not stmt:
                continue
            hid = str(item.get("id") or "").strip()[:16] or _next_id(brain, "H", "hypotheses")
            st = str(item.get("status") or "untested").strip().lower()
            if st not in ("untested", "supported", "conditional", "refuted", "contested"):
                st = "untested"
            h = {
                "id": hid,
                "direction_id": str(item.get("direction_id") or "").strip()[:16],
                "statement": stmt,
                "crux": str(item.get("crux") or "")[:300],
                "status": st,
                "confidence": int(_clamp(item.get("confidence", 50), 0, 100, 50)),
                "supporting": list(item.get("supporting") or [])[:20],
                "refuting": list(item.get("refuting") or [])[:20],
                "red_team_rounds": 0,
                "verdict": "pending",
                "needs_re_review": False,
                "locked_max_conf": 100,
                "revisions": [],
                "created_at": now,
            }
            brain["hypotheses"].append(h)
            if h["direction_id"]:
                hd = next((x for x in brain["directions"] if str(x.get("id") or "") == h["direction_id"]), None)
                if hd and hd.get("status") == "candidate":
                    hd["status"] = "deep_dive"
            added.append(hid)
        compute_uct_scores(brain, g)
        return {"ok": True, "action": act, "added": added}

    if act == "revise_hypothesis":
        hid = str(p.get("id") or p.get("hypothesis_id") or "").strip()
        h = next((x for x in brain["hypotheses"] if str(x.get("id") or "") == hid), None)
        if not h:
            return {"ok": False, "error": "hypothesis_not_found", "message": f"未找到假设 {hid}"}
        prev_st = str(h.get("status") or "untested")
        prev_cf = int(h.get("confidence") or 50)
        new_st = str(p.get("status") or prev_st).strip().lower()
        if new_st not in ("untested", "supported", "conditional", "refuted", "contested"):
            new_st = prev_st
        new_cf = int(_clamp(p.get("confidence", prev_cf), 0, 100, prev_cf))
        reason = str(p.get("reason") or p.get("rationale") or "")[:400]
        ev_ids = [str(x) for x in (p.get("evidence_ids") or []) if x]
        if p.get("supporting_add"):
            for eid in (p["supporting_add"] if isinstance(p["supporting_add"], list) else [p["supporting_add"]]):
                if str(eid) not in h["supporting"]:
                    h["supporting"].append(str(eid))
        if p.get("refuting_add"):
            for eid in (p["refuting_add"] if isinstance(p["refuting_add"], list) else [p["refuting_add"]]):
                if str(eid) not in h["refuting"]:
                    h["refuting"].append(str(eid))
        if ev_ids and not p.get("supporting_add") and not p.get("refuting_add"):
            dest_key = "refuting" if new_st in ("refuted", "contested") else "supporting"
            for eid in ev_ids:
                if eid not in h[dest_key]:
                    h[dest_key].append(eid)
        re_review_locked = False
        lock_note = ""
        if h.get("needs_re_review") and new_st != "refuted":
            cap = int(h.get("locked_max_conf") or (55 if h.get("verdict") == "reject" else 75))
            if new_cf > cap:
                new_cf = cap
                re_review_locked = True
            if new_st == "supported":
                new_st = "contested" if h.get("verdict") == "reject" else "conditional"
                re_review_locked = True
            if re_review_locked:
                lock_note = (
                    f"该假设上次被 Reviewer #2 判 {h.get('verdict')}，在补充新的一手证据并通过新一轮 "
                    f"research_red_team 复审前，置信度锁定上限 {cap}% 且不能标为 supported（若已证实错误请改为 refuted）。"
                )
        elif new_st == "refuted" and (h.get("refuting") or p.get("refuting_add") or ev_ids):
            h["needs_re_review"] = False
            h["locked_max_conf"] = 100
        if p.get("statement"):
            h["statement"] = str(p["statement"])[:800]
        h["status"] = new_st
        h["confidence"] = new_cf
        rev = {
            "round": len(h.get("revisions") or []) + 1,
            "prev_status": prev_st,
            "new_status": new_st,
            "prev_conf": prev_cf,
            "new_conf": new_cf,
            "reason": reason,
            "evidence_ids": ev_ids[:10],
            "re_review_locked": re_review_locked,
            "ts": now,
        }
        h.setdefault("revisions", []).append(rev)
        if new_st in ("refuted", "contested") and prev_st != new_st:
            d = next((x for x in brain["directions"] if str(x.get("id") or "") == str(h.get("direction_id") or "")), None)
            if d:
                d["contradictions_found"] = int(d.get("contradictions_found") or 0) + 1
        compute_uct_scores(brain, g)
        out = {"ok": True, "action": act, "hypothesis": h, "revision": rev}
        if re_review_locked:
            out["re_review_locked"] = True
            out["lock_note"] = lock_note
        return out

    if act in ("add_question", "add_questions"):
        raw_list = p.get("questions") if isinstance(p.get("questions"), list) else ([p] if p.get("question") else [])
        added = []
        for item in raw_list[:10]:
            if not isinstance(item, dict):
                continue
            qtxt = str(item.get("question") or "").strip()[:300]
            if not qtxt:
                continue
            qid = str(item.get("id") or "").strip()[:16] or _next_id(brain, "Q", "questions")
            kind = str(item.get("kind") or "deepen").strip().lower()
            if kind not in ("deepen", "falsify", "quantify", "primary_check"):
                kind = "deepen"
            brain["questions"].append({
                "id": qid,
                "direction_id": str(item.get("direction_id") or "").strip()[:16],
                "question": qtxt,
                "kind": kind,
                "priority": int(_clamp(item.get("priority", 7), 1, 10, 7)),
                "target_hint": str(item.get("target_hint") or "")[:200],
                "status": "open",
                "answer_summary": "",
                "created_at": now,
            })
            added.append(qid)
        compute_uct_scores(brain, g)
        return {"ok": True, "action": act, "added": added}

    if act in ("answer_question", "answer_questions"):
        if act == "answer_questions":
            items = p.get("questions") if isinstance(p.get("questions"), list) else (p.get("answers") if isinstance(p.get("answers"), list) else [])
            answered_ids, failed_items = [], []
            for item in items[:20]:
                if not isinstance(item, dict):
                    continue
                r_one = apply_brain_action(brain, "answer_question", item, genome=g)
                if r_one.get("ok"):
                    answered_ids.append((r_one.get("question") or {}).get("id"))
                else:
                    failed_items.append({"id": item.get("id") or item.get("question_id"), "error": r_one.get("error"), "message": r_one.get("message")})
            return {"ok": bool(answered_ids or not failed_items), "action": act, "answered": answered_ids, "failed": failed_items}
        qid = str(p.get("id") or p.get("question_id") or "").strip()
        q = next((x for x in brain["questions"] if str(x.get("id") or "") == qid), None)
        if not q:
            return {"ok": False, "error": "question_not_found"}
        target_st = str(p.get("status") or "answered").strip().lower()
        if target_st not in ("open", "answered", "dropped"):
            target_st = "answered"
        summary = str(p.get("answer_summary") or p.get("answer") or p.get("note") or "").strip()[:400]
        raw_eids = p.get("evidence_ids") if isinstance(p.get("evidence_ids"), list) else ([p["evidence_id"]] if p.get("evidence_id") else [])
        known_eids = {str(e.get("id") or "") for e in (brain.get("evidence") or [])}
        valid_ev_ids = [str(x).strip() for x in raw_eids if str(x).strip() in known_eids]
        auto_linked = False
        if not valid_ev_ids and target_st == "answered" and q.get("direction_id"):
            dir_ids = {str(q.get("direction_id"))}
            for d_ch in (brain.get("directions") or []):
                if str(d_ch.get("parent_id") or "") in dir_ids:
                    dir_ids.add(str(d_ch.get("id") or ""))
            auto_eids = [
                str(e.get("id")) for e in reversed(brain.get("evidence") or [])
                if str(e.get("direction_id") or "") in dir_ids and e.get("tier") == "T1" and e.get("provenance_verified", True)
            ][:3]
            if auto_eids:
                valid_ev_ids = auto_eids
                auto_linked = True
        prio = int(q.get("priority") or 0)
        if prio >= 7:
            if target_st == "dropped" and len(summary) < 12:
                return {
                    "ok": False,
                    "error": "cannot_drop_high_priority",
                    "message": "高优追问（P>=7）禁止无理由直接 dropped；必须先检索取证并关联 evidence_ids 后标 answered，或写出详细不可验证原因（>=12字）与已尝试检索途径。",
                }
            if target_st == "answered" and brain.get("provenance_enforced") and not valid_ev_ids and len(brain.get("evidence") or []) > 0:
                return {
                    "ok": False,
                    "error": "evidence_required_for_answer",
                    "message": "高优追问销项（answered）必须附带至少 1 个已入库证据 ID（evidence_ids=['E...']），禁止无证据口头销项！",
                }
            if target_st == "answered" and len(summary) < 8:
                return {
                    "ok": False,
                    "error": "answer_too_short",
                    "message": "请提供具体结论摘要（answer_summary >= 8 字）。",
                }
        q["status"] = target_st
        q["answer_summary"] = summary
        q["evidence_ids"] = valid_ev_ids
        out_q = {"ok": True, "action": act, "question": q}
        if auto_linked:
            out_q["auto_linked_evidence_ids"] = valid_ev_ids
        return out_q

    if act in ("add_evidence", "add_evidences"):
        raw_list = p.get("evidence_list") if isinstance(p.get("evidence_list"), list) else ([p] if (p.get("claim") or p.get("url")) else [])
        added = []
        downgraded = []
        upgraded = []
        enforce_prov = bool(brain.get("provenance_enforced"))
        for item in raw_list[:15]:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()[:500]
            claim = str(item.get("claim") or item.get("summary") or "").strip()[:500]
            if not claim:
                continue
            req_tier = str(item.get("tier") or item.get("source_tier") or "T2").strip().upper()
            if req_tier not in ("T1", "T2", "T3"):
                req_tier = "T2"
            dup = next((e for e in brain["evidence"] if e.get("url") == url and str(e.get("claim") or "")[:80] == claim[:80]), None)
            if dup:
                if req_tier == "T1" and dup.get("tier") != "T1" and (not enforce_prov or is_url_fetched(brain, url)):
                    dup["tier"] = "T1"
                    dup["provenance_verified"] = True
                    dup.pop("provenance_note", None)
                    upgraded.append(dup["id"])
                    d_up = next((x for x in brain["directions"] if str(x.get("id") or "") == str(dup.get("direction_id") or "")), None)
                    if d_up:
                        d_up["t1_hits"] = int(d_up.get("t1_hits") or 0) + 1
                added.append(dup["id"])
                continue
            tier = req_tier
            prov_verified = True
            prov_note = ""
            if enforce_prov and tier == "T1" and re.match(r"^https?://", url, re.I) and not is_url_fetched(brain, url):
                tier = "T3"
                prov_verified = False
                prov_note = "该 URL 本轮未通过 web_fetch/web_fetch_batch/browser_read 实读全文，已自动降级为 T3（请先抓取原文再升级为 T1）"
            eid = str(item.get("id") or "").strip()[:16] or _next_id(brain, "E", "evidence")
            host = _host_of(url)
            did = str(item.get("direction_id") or "").strip()[:16]
            contra_hid = str(item.get("contradicts_hypothesis_id") or item.get("contradicts") or "").strip()[:16]
            sup_hid = str(item.get("supports_hypothesis_id") or item.get("supports") or "").strip()[:16]
            ev = {
                "id": eid,
                "direction_id": did,
                "tier": tier,
                "url": url,
                "host": host,
                "title": str(item.get("title") or host or url[:60])[:160],
                "published_at": str(item.get("published_at") or "")[:40],
                "claim": claim,
                "quote": str(item.get("quote") or "")[:400],
                "metrics": item.get("metrics") if isinstance(item.get("metrics"), (dict, str)) else "",
                "contradicts_hypothesis_id": contra_hid,
                "supports_hypothesis_id": sup_hid,
                "provenance_verified": prov_verified,
                "ts": now,
            }
            if prov_note:
                ev["provenance_note"] = prov_note
                downgraded.append(eid)
            brain["evidence"].append(ev)
            added.append(eid)
            d = next((x for x in brain["directions"] if str(x.get("id") or "") == did), None)
            if d:
                d["visits"] = max(1, int(d.get("visits") or 0) + 1)
                if tier == "T1":
                    d["t1_hits"] = int(d.get("t1_hits") or 0) + 1
                if contra_hid:
                    d["contradictions_found"] = int(d.get("contradictions_found") or 0) + 1
                if d.get("status") == "candidate" and (int(d.get("t1_hits") or 0) >= 2 or (int(d.get("visits") or 0) >= 2 and tier == "T1")):
                    d["status"] = "deep_dive"
            if sup_hid:
                h = next((x for x in brain["hypotheses"] if str(x.get("id") or "") == sup_hid), None)
                if h and eid not in h["supporting"]:
                    h["supporting"].append(eid)
            if contra_hid:
                h = next((x for x in brain["hypotheses"] if str(x.get("id") or "") == contra_hid), None)
                if h and eid not in h["refuting"]:
                    h["refuting"].append(eid)
            ans_qids = item.get("answers_question_id")
            if ans_qids:
                q_list = ans_qids if isinstance(ans_qids, list) else [ans_qids]
                for aq in q_list:
                    q_obj = next((x for x in brain["questions"] if str(x.get("id") or "") == str(aq).strip()), None)
                    if q_obj and q_obj.get("status") == "open":
                        q_obj["status"] = "answered"
                        q_obj["answer_summary"] = claim[:220]
                        q_obj.setdefault("evidence_ids", [])
                        if eid not in q_obj["evidence_ids"]:
                            q_obj["evidence_ids"].append(eid)
        compute_uct_scores(brain, g)
        out_ev = {"ok": True, "action": act, "added": added, "total_evidence": len(brain["evidence"])}
        if upgraded:
            out_ev["provenance_upgraded"] = upgraded
        if downgraded:
            out_ev["provenance_downgraded"] = downgraded
            out_ev["warning"] = f"以下 {len(downgraded)} 条证据因本轮未实际抓取原文全文，已从 T1 自动降级为 T3：{', '.join(downgraded)}。请先用 web_fetch_batch / web_fetch / browser_read 实读该 URL，再重提 T1 升级。"
        return out_ev

    if act == "steer":
        note = str(p.get("note") or "").strip()[:500]
        if note:
            brain["steering_notes"].append({"ts": now, "note": note, "consumed": False})
        return {"ok": True, "action": act, "steering_notes": brain["steering_notes"][-5:]}

    return {"ok": False, "error": "unknown_action", "message": f"未知 action: {act}"}


# ---------------------------------------------------------------------------
# Smart Hybrid Concurrent Fetch + Inner-Loop RSI Host Tracking
# ---------------------------------------------------------------------------

def record_fetch_outcome(brain: dict[str, Any], url: str, ok: bool, error: str = "", ms: int = 0) -> bool:
    """Update inner-loop host yield stats; return True if host was newly auto-demoted."""
    h = _host_of(url)
    if not h:
        return False
    st = brain.setdefault("host_stats", {}).setdefault(h, {"ok": 0, "fail": 0, "http_403": 0, "total_ms": 0})
    st["total_ms"] = int(st.get("total_ms") or 0) + max(0, int(ms or 0))
    if ok:
        st["ok"] = int(st.get("ok") or 0) + 1
        return False
    st["fail"] = int(st.get("fail") or 0) + 1
    el = str(error or "").lower()
    if any(k in el for k in ("http_403", "http_401", "http_429", "fetch_network_error", "fetch_timeout_error", "fetch_failed")):
        if "403" in el or "401" in el or "429" in el:
            st["http_403"] = int(st.get("http_403") or 0) + 1
        demoted = brain.setdefault("demoted_hosts", [])
        if h not in demoted and (int(st.get("http_403") or 0) >= 2 or (int(st.get("fail") or 0) >= 2 and int(st.get("ok") or 0) == 0)):
            demoted.append(h)
            brain.setdefault("rsi_events", []).append({
                "ts": _now_iso(),
                "loop": "inner",
                "kind": "host_demoted",
                "host": h,
                "reason": f"直连失败 {st['fail']} 次（403/拦截 {st['http_403']} 次），本轮已自动降级为浏览器优先路由",
            })
            return True
    return False


def _is_browser_first_host(host: str, genome: dict[str, Any], brain: dict[str, Any] | None = None) -> bool:
    if not host:
        return False
    bf = {str(x).lower() for x in (genome.get("browser_first_hosts") or [])}
    dm = {str(x).lower() for x in ((brain or {}).get("demoted_hosts") or [])}
    check = bf | dm
    if host in check:
        return True
    return any(host.endswith("." + item) for item in check if item)


def run_web_fetch_batch(
    urls: list[str],
    fetch_fn: Callable[..., dict[str, Any]],
    brain: dict[str, Any] | None = None,
    genome: dict[str, Any] | None = None,
    max_chars_each: int = 8000,
) -> dict[str, Any]:
    g = genome or DEFAULT_GENOME
    mc = max(1000, min(int(max_chars_each or 8000), 18000))
    seen: set[str] = set()
    clean_urls: list[str] = []
    for raw in (urls or []):
        u = str(raw or "").strip()
        if not u.startswith(("http://", "https://")) or u in seen:
            continue
        seen.add(u)
        clean_urls.append(u)
        if len(clean_urls) >= 6:
            break
    if not clean_urls:
        return {"ok": False, "error": "empty_urls", "message": "请提供至少 1 个 http/https URL"}

    routed_browser: list[dict[str, Any]] = []
    to_fetch: list[str] = []
    for u in clean_urls:
        h = _host_of(u)
        if _is_browser_first_host(h, g, brain):
            routed_browser.append({
                "ok": False,
                "url": u,
                "host": h,
                "route": "browser_required",
                "error": "browser_first_host",
                "hint": "该站点属反爬/JS渲染/登录态优先域，已 0ms 跳过直连抓取，避免撞 403；请直接用 browser_open + browser_read 读取。",
            })
        else:
            to_fetch.append(u)

    def _one(target_url: str) -> dict[str, Any]:
        t0 = time.time()
        try:
            r = fetch_fn(target_url, max_chars=mc, offset=0)
            if not isinstance(r, dict):
                r = {"ok": False, "url": target_url, "error": "bad_fetch_result"}
        except Exception as exc:
            r = {"ok": False, "url": target_url, "error": f"fetch_exception: {str(exc)[:140]}"}
        ms = int((time.time() - t0) * 1000)
        r.setdefault("url", target_url)
        r["host"] = _host_of(r.get("url") or target_url)
        r["ms"] = ms
        r["route"] = "http"
        return r

    fetched: list[dict[str, Any]] = []
    if to_fetch:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(to_fetch))) as ex:
            futs = [ex.submit(_one, u) for u in to_fetch]
            for fut in futs:
                res = fut.result()
                fetched.append(res)
                if brain is not None:
                    if res.get("ok"):
                        record_fetched_url(brain, res.get("url") or "")
                        record_fetched_url(brain, res.get("final_url") or "")
                    demoted = record_fetch_outcome(brain, res.get("url") or "", bool(res.get("ok")), str(res.get("error") or ""), int(res.get("ms") or 0))
                    if demoted:
                        res["auto_demoted"] = True

    all_results = fetched + routed_browser
    ok_n = sum(1 for r in fetched if r.get("ok"))
    return {
        "ok": True,
        "count": len(all_results),
        "fetched_ok": ok_n,
        "fetched_fail": len(fetched) - ok_n,
        "routed_to_browser": len(routed_browser),
        "results": all_results,
        "hint": (
            "并发抓取完成。"
            + (f"其中 {len(routed_browser)} 个站点被智能路由至 browser_required，请直接用 browser_open + browser_read 读取。" if routed_browser else "")
        ),
    }


# ---------------------------------------------------------------------------
# Strict AST-Validated Python Quantitative Verifier
# ---------------------------------------------------------------------------

def _validate_calc_ast(tree: ast.AST) -> str | None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in _SAFE_IMPORTS:
                    return f"禁止导入模块: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod not in _SAFE_IMPORTS:
                return f"禁止导入模块: {node.module}"
        elif isinstance(node, ast.Attribute):
            if str(node.attr).startswith("_"):
                return f"禁止访问私有/双下划线属性: {node.attr}"
        elif isinstance(node, ast.Name):
            if node.id in _FORBIDDEN_NAMES or str(node.id).startswith("__"):
                return f"禁止使用的标识符: {node.id}"
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.Delete)):
            return f"禁止使用的语法节点: {type(node).__name__}"
    return None


def _safe_import(name: str, globals_dict=None, locals_dict=None, fromlist=(), level=0):
    root_mod = str(name or "").split(".")[0]
    if root_mod not in _SAFE_IMPORTS:
        raise ImportError(f"module not allowed: {name}")
    return __import__(name, globals_dict, locals_dict, fromlist, level)


def run_safe_calc(code: str, data: Any = None, timeout_sec: float = 5.0) -> dict[str, Any]:
    src = str(code or "").strip()
    if not src or len(src) > 6000:
        return {"ok": False, "error": "code_empty_or_too_long"}
    try:
        tree = ast.parse(src, filename="<research_calc>", mode="exec")
    except SyntaxError as se:
        return {"ok": False, "error": f"syntax_error: {se.msg} (line {se.lineno})"}
    bad = _validate_calc_ast(tree)
    if bad:
        return {"ok": False, "error": "sandbox_blocked", "message": bad}

    out_buf = io.StringIO()

    def _safe_print(*args, **kwargs):
        sep = kwargs.get("sep", " ")
        end = kwargs.get("end", "\n")
        if out_buf.tell() < 8000:
            out_buf.write(sep.join(str(a) for a in args) + end)

    builtins_copy = dict(_SAFE_BUILTINS)
    builtins_copy["print"] = _safe_print
    builtins_copy["__import__"] = _safe_import

    ns: dict[str, Any] = {
        "__builtins__": builtins_copy,
        "data": copy.deepcopy(data),
        "math": math,
        "statistics": statistics,
        "json": json,
        "datetime": dt,
        "collections": collections,
        "itertools": itertools,
        "re": re,
        "result": None,
    }
    box: dict[str, Any] = {"ok": False, "error": "timeout"}

    def _exec_target():
        try:
            exec(compile(tree, "<research_calc>", "exec"), ns, ns)
            res = ns.get("result")
            try:
                res_json = json.loads(json.dumps(res, ensure_ascii=False, default=str))
            except Exception:
                res_json = str(res)[:2000]
            box["ok"] = True
            box["result"] = res_json
            box["stdout"] = out_buf.getvalue()[:4000]
            box.pop("error", None)
        except Exception as exc:
            box["ok"] = False
            box["error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
            box["stdout"] = out_buf.getvalue()[:2000]

    th = threading.Thread(target=_exec_target, daemon=True)
    th.start()
    th.join(max(0.5, min(float(timeout_sec or 5.0), 10.0)))
    if th.is_alive():
        return {"ok": False, "error": "calc_timeout", "message": f"计算超时（>{timeout_sec:.1f}s）"}
    return box


# ---------------------------------------------------------------------------
# Isolated Adversarial Reviewer #2
# ---------------------------------------------------------------------------

def _extract_json_obj(text: str) -> dict[str, Any] | None:
    s = str(text or "").strip()
    if not s:
        return None
    m_f = re.search(r"```(?:json)?\s*\r?\n([\s\S]*?)\r?\n```", s, re.I)
    if m_f:
        s = m_f.group(1).strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m_b = re.search(r"\{[\s\S]*\}", s)
    if m_b:
        try:
            obj = json.loads(m_b.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
    return None


def run_red_team_review(
    brain: dict[str, Any],
    genome: dict[str, Any],
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]],
    hypothesis_ids: list[str] | None = None,
    focus: str = "",
    current_step: int = 0,
) -> dict[str, Any]:
    hyps = brain.get("hypotheses") or []
    if not hyps:
        return {"ok": False, "error": "no_hypotheses", "message": "研究大脑中暂无待审查假设；请先用 research_brain(action='add_hypothesis') 录入核心判断再调用红队审稿。"}

    bmin_rt = int(brain.get("budget_min") or 15)
    max_rt_h = _budget_targets(bmin_rt, genome)["max_rt_per_hyp"]
    if hypothesis_ids:
        want = {str(x).strip() for x in hypothesis_ids}
        targets = [h for h in hyps if str(h.get("id") or "") in want]
    else:
        targets = [
            h for h in hyps
            if h.get("status") not in ("refuted",)
            and h.get("verdict") != "settled_conditional"
            and int(h.get("red_team_rounds") or 0) < max_rt_h
            and (h.get("needs_re_review") or int(h.get("red_team_rounds") or 0) < 4)
        ]
        targets.sort(key=lambda h: (0 if h.get("needs_re_review") else 1, -int(h.get("confidence") or 0), int(h.get("red_team_rounds") or 0)))
        targets = targets[:4]
    if not targets:
        return {"ok": True, "skipped": True, "message": "所有活跃假设均已完成红队审查（或已证伪）。", "reviews": []}

    ev_by_id = {str(e.get("id") or ""): e for e in (brain.get("evidence") or [])}
    dossier_lines = [f"研究目标：{brain.get('goal') or '（未填）'}"]
    if focus:
        dossier_lines.append(f"本次重点审查视角：{focus}")
    dossier_lines.append("\n### 待审查假设清单")
    for h in targets:
        sup = [ev_by_id[eid] for eid in (h.get("supporting") or []) if eid in ev_by_id]
        ref = [ev_by_id[eid] for eid in (h.get("refuting") or []) if eid in ev_by_id]
        explicit_ids = {str(e.get("id")) for e in sup + ref}
        rel_evs = [e for e in _related_evidence_for_hyp(h, brain) if str(e.get("id")) not in explicit_ids and e.get("tier") in ("T1", "T2")][:6]
        dossier_lines.append(
            f"\n[{h['id']}] 状态={h.get('status')} | 自报置信度={h.get('confidence')}% | 方向={h.get('direction_id')}"
            f" | 红队已审轮次={int(h.get('red_team_rounds') or 0)} | 上轮裁决={h.get('verdict') or 'pending'}\n"
            f"  论断：{h.get('statement')}\n"
            f"  决胜观测点(Crux)：{h.get('crux') or '（未填写——这本身就是薄弱点！）'}"
        )
        if sup:
            dossier_lines.append("  支撑证据：" + "；".join(f"[{e['id']}|{e['tier']}] {e['claim']} ({e.get('url','')})" for e in sup))
        elif rel_evs:
            dossier_lines.append("  支撑证据：显式挂接 0 条（详见下方同方向实读证据）")
        else:
            dossier_lines.append("  支撑证据：无！")
        if rel_evs:
            dossier_lines.append("  同方向实读证据（自动聚合）：" + "；".join(f"[{e['id']}|{e['tier']}] {e['claim']} ({e.get('url','')})" for e in rel_evs))
        if ref:
            dossier_lines.append("  反方证据：" + "；".join(f"[{e['id']}|{e['tier']}] {e['claim']} ({e.get('url','')})" for e in ref))

    directives = "\n".join(f"- {d}" for d in (genome.get("red_team_directives") or DEFAULT_GENOME["red_team_directives"]))
    sys_msg = (
        "你是顶会级冷血红队审稿人（Reviewer #2）。你完全看不到探索者的思考过程，只看下面打包好的「论断 + 证据」。\n"
        "你的唯一职责是**证伪、找漏洞、查偷换口径、拆穿单一二手来源与幸存者偏差**。\n"
        "重要准则：confidence_suggested 必须是 15~95 之间的整数，反映真实证据强度（除非被彻底证伪否则绝不要填 0）。"
        "若某假设已历经 >=2 轮审稿、核心盲点已被新 T1 证据覆盖或在论断中补充了限定条件边界，应果断给出 accept（附条件成立），避免无限要求完美导致无法收敛。\n"
        f"审稿准则：\n{directives}\n"
        "请严格只输出一个 JSON 对象，不要附加解释：\n"
        '{"reviews":[{"hypothesis_id":"H1","verdict":"accept|major_revision|reject",'
        '"confidence_suggested":65,"blind_spots":["具体盲点"],"counter_queries":["用于证伪的短搜索词"],'
        '"missing_t1_checks":["需要核实的一手来源"]}],"global_gaps":["全局缺失视角"]}'
    )
    # Strictly isolated 2-message context: zero Explorer conversation history!
    isolated_msgs = [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n".join(dossier_lines)},
    ]
    resp = llm_call_fn(isolated_msgs, False)
    raw_txt = str(((resp or {}).get("message") or {}).get("content") or "").strip()
    parsed = _extract_json_obj(raw_txt)
    if not parsed or not isinstance(parsed.get("reviews"), list):
        retry_msgs = isolated_msgs + [
            {"role": "assistant", "content": raw_txt[:400] or "（未返回有效JSON）"},
            {"role": "user", "content": "请严格只输出合法 JSON 对象，不要 markdown 解释或思考过程。"},
        ]
        resp = llm_call_fn(retry_msgs, False)
        raw_txt = str(((resp or {}).get("message") or {}).get("content") or "").strip()
        parsed = _extract_json_obj(raw_txt)
        if not parsed or not isinstance(parsed.get("reviews"), list):
            return {"ok": False, "error": "bad_reviewer_json", "raw": raw_txt[:400]}

    applied = []
    new_questions = []
    now = _now_iso()
    for rv in parsed["reviews"]:
        if not isinstance(rv, dict):
            continue
        hid = str(rv.get("hypothesis_id") or "").strip()
        h = next((x for x in hyps if str(x.get("id") or "") == hid), None)
        if not h:
            continue
        verdict = str(rv.get("verdict") or "major_revision").strip().lower()
        if verdict not in ("accept", "major_revision", "reject"):
            verdict = "major_revision"
        prev_cf = int(h.get("confidence") or 50)
        prev_st = str(h.get("status") or "untested")
        sugg_cf = int(_clamp(rv.get("confidence_suggested", prev_cf), 0, 100, prev_cf))
        if verdict == "major_revision" and sugg_cf <= 5:
            sugg_cf = max(35, min(prev_cf if prev_cf >= 20 else 55, 65))
        elif verdict == "reject" and sugg_cf <= 5:
            sugg_cf = 25
        elif verdict == "accept" and sugg_cf <= 5:
            sugg_cf = max(65, prev_cf if prev_cf >= 50 else 75)
        bmin_now = int(brain.get("budget_min") or 15)
        max_rt_h = _budget_targets(bmin_now, genome)["max_rt_per_hyp"]
        h["red_team_rounds"] = int(h.get("red_team_rounds") or 0) + 1
        h["verdict"] = verdict
        distinct_doms = _distinct_domains_for_hyp(h, ev_by_id, brain=brain)
        bs_clean = [str(x)[:500] for x in (rv.get("blind_spots") or []) if x][:5]
        settled_by_cap = False
        if int(h["red_team_rounds"]) >= max_rt_h and verdict in ("major_revision", "reject"):
            # Overnight anti-tunnel-vision cap: auto-settle saturated hypothesis so attention rotates to uncovered modules
            h["needs_re_review"] = False
            h["locked_max_conf"] = min(65, max(35, int(h.get("confidence") or 45)))
            h["status"] = "conditional"
            h["verdict"] = "settled_conditional"
            h["confidence"] = max(35, min(prev_cf if prev_cf >= 30 else 48, sugg_cf if sugg_cf >= 30 else 45, 65))
            h["risk_boundaries"] = bs_clean[:3] if bs_clean else list(h.get("risk_boundaries") or [])[:3]
            verdict = "settled_conditional"
            settled_by_cap = True
        elif int(h["red_team_rounds"]) >= 3 and verdict in ("major_revision", "reject"):
            if len(h.get("refuting") or []) > len(h.get("supporting") or []) and sugg_cf <= 30:
                h["needs_re_review"] = False
                h["locked_max_conf"] = 100
                h["status"] = "refuted"
                h["verdict"] = "refuted"
                h["confidence"] = min(prev_cf if prev_cf > 0 else 30, sugg_cf)
                h["risk_boundaries"] = bs_clean[:3]
                verdict = "refuted"
            elif len(distinct_doms) >= 2:
                # v0.51.0 bounded convergence: prevent infinite Phase-3 deadlock for BOTH major_revision and reject
                h["needs_re_review"] = False
                h["locked_max_conf"] = 80
                h["status"] = "conditional"
                h["verdict"] = "conditional_accept"
                h["confidence"] = max(40, min(prev_cf if prev_cf >= 30 else 58, sugg_cf if sugg_cf >= 35 else 55, 78))
                h["risk_boundaries"] = bs_clean[:3]
                verdict = "conditional_accept"
            elif verdict == "reject":
                h["needs_re_review"] = True
                h["locked_max_conf"] = 55
                h["status"] = "contested"
                h["confidence"] = min(prev_cf if prev_cf > 0 else 50, sugg_cf, 35)
            else:
                h["needs_re_review"] = True
                h["locked_max_conf"] = 75
                if h["status"] == "supported":
                    h["status"] = "conditional"
                h["confidence"] = min(prev_cf if prev_cf > 0 else 65, sugg_cf, 75)
        elif verdict == "reject":
            h["needs_re_review"] = True
            h["locked_max_conf"] = 55
            h["status"] = "contested"
            h["confidence"] = min(prev_cf if prev_cf > 0 else 50, sugg_cf, 35)
        elif verdict == "major_revision":
            h["needs_re_review"] = True
            h["locked_max_conf"] = 75
            if h["status"] == "supported":
                h["status"] = "conditional"
            h["confidence"] = min(prev_cf if prev_cf > 0 else 65, sugg_cf, 75)
        else:
            # v0.52.0 hypothesis calibration: accept with low confidence (<60%) downgrades to conditional;
            # accept with >=60% confidence clears stale risk_boundaries from earlier revision rounds.
            h["needs_re_review"] = False
            h["locked_max_conf"] = 100
            h["confidence"] = sugg_cf
            if sugg_cf < 60:
                h["status"] = "conditional"
                h["verdict"] = "conditional_accept"
                h["risk_boundaries"] = bs_clean[:2] if bs_clean else list(h.get("risk_boundaries") or [])[:2]
                verdict = "conditional_accept"
            else:
                h["status"] = "supported"
                h["risk_boundaries"] = []
        bs = bs_clean
        cqs = [str(x)[:120] for x in (rv.get("counter_queries") or []) if x][:4]
        h.setdefault("revisions", []).append({
            "round": len(h.get("revisions") or []) + 1,
            "prev_status": prev_st,
            "new_status": h["status"],
            "prev_conf": prev_cf,
            "new_conf": h["confidence"],
            "reason": f"[Reviewer #2: {verdict}] " + ("；".join(bs[:2]) or "已完成独立审稿"),
            "evidence_ids": [],
            "ts": now,
        })
        if verdict in ("reject", "major_revision"):
            d = next((x for x in brain["directions"] if str(x.get("id") or "") == str(h.get("direction_id") or "")), None)
            if d:
                d["contradictions_found"] = int(d.get("contradictions_found") or 0) + 1
            # Anti-snowball: Round 1 spawns up to 2 high-priority questions; Round 2+ caps total high-prio RT Qs per hyp at 2
            q_prefix = f"[红队证伪 {hid}]"
            existing_high_for_h = sum(
                1 for q in brain["questions"]
                if str(q.get("question") or "").startswith(q_prefix) and int(q.get("priority") or 0) >= 7
            )
            rt_round_now = int(h.get("red_team_rounds") or 1)
            if rt_round_now <= 1:
                spawn_cqs = cqs[:2]
                spawn_prio = 9 if verdict == "reject" else 8
            elif existing_high_for_h < 2:
                spawn_cqs = cqs[:max(0, 2 - existing_high_for_h)]
                spawn_prio = 8
            else:
                spawn_cqs = cqs[:1]
                spawn_prio = 6
            for cq in spawn_cqs:
                qid = _next_id(brain, "Q", "questions")
                brain["questions"].append({
                    "id": qid,
                    "direction_id": str(h.get("direction_id") or ""),
                    "question": f"{q_prefix} {cq}",
                    "kind": "falsify",
                    "priority": spawn_prio,
                    "target_hint": "；".join((rv.get("missing_t1_checks") or [])[:2]),
                    "status": "open",
                    "answer_summary": "",
                    "created_at": now,
                })
                new_questions.append(qid)
        applied.append({
            "hypothesis_id": hid,
            "verdict": verdict,
            "prev_conf": prev_cf,
            "new_conf": h["confidence"],
            "blind_spots": bs,
            "counter_queries": cqs,
            **({"settled_by_cap": True, "cap_note": f"已达单假设红队上限（{max_rt_h}轮），自动结案为附条件成立，请立刻转向其他未覆盖模块建新假设并深挖"} if settled_by_cap else {}),
        })

    brain["last_red_team_step"] = int(current_step or 0)
    log_entry = {
        "ts": now,
        "model": (resp or {}).get("_model") or "",
        "reviews": applied,
        "global_gaps": [str(x)[:200] for x in (parsed.get("global_gaps") or []) if x][:5],
        "spawned_questions": new_questions,
    }
    brain.setdefault("red_team_logs", []).append(log_entry)
    compute_uct_scores(brain, genome)
    record_wave_snapshot(brain, genome, label=f"红队审稿 #{len(brain['red_team_logs'])}", event_kind="red_team")
    return {"ok": True, "reviewer": "Reviewer #2 (isolated)", "reviews": applied, "global_gaps": log_entry["global_gaps"], "spawned_questions": new_questions}


def record_wave_snapshot(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    label: str = "",
    event_kind: str = "wave",
) -> None:
    """Append a compact, real state snapshot for true Time-Travel Scrubber replay."""
    try:
        g = genome or DEFAULT_GENOME
        evs = brain.get("evidence") or []
        hyps = brain.get("hypotheses") or []
        dirs = brain.get("directions") or []
        rt_logs = brain.get("red_team_logs") or []
        wave_no = int(brain.get("wave_index") or 1)
        ev_total = len(evs)
        rt_total = len(rt_logs)
        dir_total = len(dirs)
        snaps = brain.setdefault("wave_snapshots", [])
        if snaps:
            last = snaps[-1]
            lc = last.get("counts") or {}
            if (
                int(last.get("wave_index") or 0) == wave_no
                and str(last.get("event_kind") or "") == str(event_kind or "wave")
                and int(lc.get("evidence_total") or 0) == ev_total
                and int(lc.get("red_team_runs") or 0) == rt_total
                and int(lc.get("directions_total") or 0) == dir_total
            ):
                return
        gate = check_convergence_gate(brain, g)
        revs = sum(len(h.get("revisions") or []) for h in hyps)
        snap = {
            "ts": _now_iso(),
            "wave_index": wave_no,
            "phase": int(gate.get("phase") or brain.get("phase") or 1),
            "label": str(label or f"第 {wave_no} 波")[:60],
            "event_kind": str(event_kind or "wave"),
            "fetched_count": len(brain.get("fetched_urls") or []),
            "calc_count": len(brain.get("calc_logs") or []),
            "counts": {
                "directions_total": dir_total,
                "directions_deep": sum(1 for d in dirs if d.get("status") == "deep_dive"),
                "directions_pruned": sum(1 for d in dirs if d.get("status") == "pruned"),
                "evidence_total": ev_total,
                "t1": sum(1 for e in evs if e.get("tier") == "T1"),
                "t2": sum(1 for e in evs if e.get("tier") == "T2"),
                "t3": sum(1 for e in evs if e.get("tier") == "T3"),
                "hypotheses": len(hyps),
                "revisions": revs,
                "red_team_runs": rt_total,
                "open_questions": sum(1 for q in (brain.get("questions") or []) if q.get("status") == "open"),
            },
            "directions": [
                {
                    "id": str(d.get("id") or ""),
                    "parent_id": str(d.get("parent_id") or ""),
                    "depth": int(d.get("depth") or 1),
                    "title": str(d.get("title") or "")[:90],
                    "status": str(d.get("status") or "candidate"),
                    "uct_score": d.get("uct_score"),
                    "rationale": str(d.get("rationale") or "")[:120],
                    "t1_hits": int(d.get("t1_hits") or 0),
                    "contradictions_found": int(d.get("contradictions_found") or 0),
                }
                for d in sorted(dirs, key=lambda x: (-float(x.get("uct_score") or 0), str(x.get("id") or "")))[:24]
            ],
            "hypotheses": [
                {
                    "id": str(h.get("id") or ""),
                    "direction_id": str(h.get("direction_id") or ""),
                    "statement": str(h.get("statement") or "")[:200],
                    "status": str(h.get("status") or "untested"),
                    "confidence": int(h.get("confidence") or 0),
                    "verdict": str(h.get("verdict") or "pending"),
                    "red_team_rounds": int(h.get("red_team_rounds") or 0),
                    "supporting": [str(x) for x in (h.get("supporting") or [])[:12]],
                    "refuting": [str(x) for x in (h.get("refuting") or [])[:12]],
                }
                for h in hyps[:12]
            ],
        }
        snaps.append(snap)
        if len(snaps) > 18:
            brain["wave_snapshots"] = snaps[-18:]
    except Exception:
        return


# ---------------------------------------------------------------------------
# Hard Convergence Gate & In-Loop Cognitive Wave Meta-Optimizer (v0.48.0)
# ---------------------------------------------------------------------------

def _related_evidence_for_hyp(h: dict[str, Any], brain: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Aggregate explicitly linked evidence plus verified T1/T2 evidence under the hypothesis's direction tree."""
    if not isinstance(brain, dict):
        return []
    evs = brain.get("evidence") or []
    ev_by_id = {str(e.get("id") or ""): e for e in evs}
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for eid in list(h.get("supporting") or []) + list(h.get("refuting") or []):
        seid = str(eid)
        if seid in ev_by_id and seid not in seen:
            seen.add(seid)
            out.append(ev_by_id[seid])
    root_did = str(h.get("direction_id") or "").strip()
    if root_did:
        dir_ids = {root_did}
        dirs = brain.get("directions") or []
        for _ in range(2):
            added = False
            for d in dirs:
                did = str(d.get("id") or "").strip()
                pid = str(d.get("parent_id") or "").strip()
                if pid in dir_ids and did and did not in dir_ids:
                    dir_ids.add(did)
                    added = True
            if not added:
                break
        for e in evs:
            eid = str(e.get("id") or "")
            if eid in seen:
                continue
            if str(e.get("direction_id") or "").strip() in dir_ids and e.get("tier") in ("T1", "T2") and e.get("provenance_verified", True):
                seen.add(eid)
                out.append(e)
    return out


def _distinct_domains_for_hyp(h: dict[str, Any], ev_by_id: dict[str, dict[str, Any]], brain: dict[str, Any] | None = None) -> set[str]:
    doms: set[str] = set()
    ev_items: list[dict[str, Any]] = []
    if isinstance(brain, dict):
        ev_items = _related_evidence_for_hyp(h, brain)
    else:
        for eid in list(h.get("supporting") or []) + list(h.get("refuting") or []):
            ev = ev_by_id.get(str(eid))
            if ev:
                ev_items.append(ev)
    for ev in ev_items:
        host = str(ev.get("host") or _host_of(str(ev.get("url") or ""))).lower().strip()
        if host.startswith("www."):
            host = host[4:]
        if host:
            doms.add(host)
    return doms


def _is_unresolved_reject(h: dict[str, Any]) -> bool:
    st = str(h.get("status") or "")
    vd = str(h.get("verdict") or "")
    if st == "refuted" or vd in ("conditional_accept", "settled_conditional", "refuted"):
        return False
    if int(h.get("red_team_rounds") or 0) >= 3 and not h.get("needs_re_review"):
        return False
    if int(h.get("red_team_rounds") or 0) >= 3 and vd == "major_revision" and len(h.get("supporting") or []) >= 2:
        return False
    return bool(h.get("needs_re_review")) or vd in ("reject", "major_revision")


def _budget_targets(budget_min: int, genome: dict[str, Any]) -> dict[str, int]:
    min_rt_g = int(genome.get("min_red_team_rounds") or 2)
    if budget_min <= 15:
        return {"min_ev": 10, "min_rt": 1, "min_deep": 2, "min_l2": 0, "min_hyps": 2, "q_prio_cut": 8, "max_rt_per_hyp": 4}
    if budget_min <= 45:
        return {"min_ev": 20, "min_rt": max(2, min_rt_g), "min_deep": 3, "min_l2": 1, "min_hyps": 3, "q_prio_cut": 7, "max_rt_per_hyp": 4}
    if budget_min <= 120:
        return {"min_ev": 32, "min_rt": max(3, min_rt_g), "min_deep": 4, "min_l2": 2, "min_hyps": 4, "q_prio_cut": 7, "max_rt_per_hyp": 5}
    if budget_min < 240:
        return {"min_ev": 48, "min_rt": max(4, min_rt_g), "min_deep": 5, "min_l2": 3, "min_hyps": 4, "q_prio_cut": 7, "max_rt_per_hyp": 5}
    return {"min_ev": 100, "min_rt": max(8, min_rt_g), "min_deep": 8, "min_l2": 6, "min_hyps": 6, "q_prio_cut": 7, "max_rt_per_hyp": 5}


def compute_research_phase(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    elapsed_sec: float = 0.0,
    budget_sec: float = 0.0,
) -> dict[str, Any]:
    """4-phase cognitive escalation state machine (v0.48.1)."""
    g = genome or DEFAULT_GENOME
    b_sec = float(budget_sec or 0.0) or float(brain.get("budget_min") or 15) * 60.0
    budget_min = max(1, int(round(b_sec / 60.0)))
    tgt = _budget_targets(budget_min, g)

    dirs = brain.get("directions") or []
    hyps = brain.get("hypotheses") or []
    qs = brain.get("questions") or []
    evs = brain.get("evidence") or []
    rt_logs = brain.get("red_team_logs") or []
    ev_by_id = {str(e.get("id") or ""): e for e in evs}

    l2_dirs = [d for d in dirs if str(d.get("parent_id") or "").strip() or int(d.get("depth") or 1) >= 2]
    t1_count = sum(1 for e in evs if e.get("tier") == "T1")
    min_t1_p2 = max(4, tgt["min_ev"] // 3)
    unresolved = sum(1 for h in hyps if _is_unresolved_reject(h))
    open_high_q = sum(1 for q in qs if q.get("status") == "open" and int(q.get("priority") or 0) >= tgt["q_prio_cut"])
    single_src = sum(
        1 for h in hyps
        if str(h.get("status") or "") != "refuted" and len(_distinct_domains_for_hyp(h, ev_by_id, brain=brain)) < 2
    ) if evs else 0

    if len(dirs) < 3 or len(hyps) < 2:
        phase, name = 1, "广度建图"
    elif len(evs) < tgt["min_ev"] or len(l2_dirs) < tgt["min_l2"] or t1_count < min_t1_p2:
        phase, name = 2, "一手L2深钻"
    elif len(rt_logs) < tgt["min_rt"] or unresolved > 0 or single_src > 0 or open_high_q > 0:
        phase, name = 3, "红队对抗"
    else:
        phase, name = 4, "终审闭环"
    brain["phase"] = phase
    return {"phase": phase, "phase_name": name, "targets": tgt, "min_t1_p2": min_t1_p2, "t1_count": t1_count}


def _solution_loop_coverage(brain: dict[str, Any]) -> dict[str, Any]:
    """Check whether second-order solution derivation axes are covered across directions/questions."""
    axes = {
        "how": ("落地", "路径", "方案", "执行", "框架", "机制", "playbook", "how", "roadmap", "实施", "动作"),
        "benchmark": ("标杆", "案例", "对标", "竞品", "参考", "复盘", "benchmark", "case", "迁移", "成败"),
        "stress": ("反例", "证伪", "击穿", "伪护城河", "失效", "局限", "风险", "stress", "falsif", "脆"),
        "whitespace": ("非共识", "盲区", "白地", "未定价", "机会", "套利", "蓝海", "white space", "contrarian"),
        "scenario": ("推演", "情景", "未来", "预测", "预警", "哨兵", "拐点", "scenario", "forecast", "trigger"),
    }
    texts = [
        f"{d.get('title') or ''} {d.get('rationale') or ''}" for d in (brain.get("directions") or [])
    ] + [
        f"{q.get('question') or ''}" for q in (brain.get("questions") or [])
    ]
    blob = "\n".join(texts).lower()
    hit = [k for k, kws in axes.items() if any(w in blob for w in kws)]
    missing = [k for k in axes if k not in hit]
    return {"covered": len(hit), "hit": hit, "missing": missing}


def check_convergence_gate(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    elapsed_sec: float = 0.0,
    budget_sec: float = 0.0,
    steps_count: int = 0,
) -> dict[str, Any]:
    """Return strict convergence check determining whether research may conclude."""
    g = genome or DEFAULT_GENOME
    b_sec = float(budget_sec or 0.0) or float(brain.get("budget_min") or 15) * 60.0
    budget_min = max(1, int(round(b_sec / 60.0)))
    ph = compute_research_phase(brain, g, elapsed_sec=elapsed_sec, budget_sec=b_sec)
    tgt = ph["targets"]
    min_ev = tgt["min_ev"]
    min_rt = tgt["min_rt"]
    min_deep = tgt["min_deep"]
    min_l2 = tgt["min_l2"]
    q_prio_cut = tgt["q_prio_cut"]

    dirs = brain.get("directions") or []
    hyps = brain.get("hypotheses") or []
    qs = brain.get("questions") or []
    evs = brain.get("evidence") or []
    rt_logs = brain.get("red_team_logs") or []
    ev_by_id = {str(e.get("id") or ""): e for e in evs}

    unresolved = [h for h in hyps if _is_unresolved_reject(h)]
    open_high_q = [q for q in qs if q.get("status") == "open" and int(q.get("priority") or 0) >= q_prio_cut]
    l2_dirs = [d for d in dirs if str(d.get("parent_id") or "").strip() or int(d.get("depth") or 1) >= 2]
    deep_active = [d for d in dirs if d.get("status") in ("deep_dive", "done")]
    single_src = [
        h for h in hyps
        if str(h.get("status") or "") != "refuted" and len(_distinct_domains_for_hyp(h, ev_by_id, brain=brain)) < 2
    ] if evs else []

    blockers: list[dict[str, Any]] = []
    if unresolved:
        hids = [str(h.get("id")) for h in unresolved]
        blockers.append({
            "kind": "unresolved_rejects",
            "count": len(unresolved),
            "ids": hids,
            "detail": f"仍有 {len(unresolved)} 条假设被红队打回/待复审（{', '.join(hids[:6])}），必须补充新的一手证据并重新调用 research_red_team 复审（或证伪标 refuted）。",
        })
    if open_high_q:
        qs_s = sorted(open_high_q, key=lambda x: -int(x.get("priority") or 0))
        qids = [str(q.get("id")) for q in qs_s]
        blockers.append({
            "kind": "open_high_questions",
            "count": len(open_high_q),
            "ids": qids,
            "detail": f"仍有 {len(open_high_q)} 个高优追问（P>={q_prio_cut}）未回答（{', '.join(qids[:6])}），请逐个取证后带 evidence_ids 调用 research_brain(action='answer_question') 销项。",
        })
    if not hyps:
        blockers.append({
            "kind": "missing_hypotheses",
            "count": 1,
            "ids": [],
            "detail": "研究大脑中尚无核心假设，请先用 research_brain(action='add_hypothesis') 录入可证伪假设与决胜观测点。",
        })
    elif len(rt_logs) < min_rt:
        blockers.append({
            "kind": "missing_red_team",
            "count": min_rt - len(rt_logs),
            "ids": [],
            "detail": f"红队独立审稿轮次不足（当前 {len(rt_logs)} / 目标 >= {min_rt} 轮），请继续调用 research_red_team 执行对抗复审。",
        })
    if len(evs) < min_ev:
        blockers.append({
            "kind": "shallow_evidence",
            "count": min_ev - len(evs),
            "ids": [],
            "detail": f"证据体量不足（当前 {len(evs)} / 本档位目标 >= {min_ev} 条），请继续并发抓取 T1 一手源与反方证据。",
        })
    if budget_min >= 25 and (len(deep_active) < min_deep or len(l2_dirs) < min_l2):
        miss = []
        if len(deep_active) < min_deep:
            miss.append(f"深钻方向 {len(deep_active)}/{min_deep}")
        if len(l2_dirs) < min_l2:
            miss.append(f"L2 细分子方向 {len(l2_dirs)}/{min_l2}（add_direction 传 parent_id）")
        blockers.append({
            "kind": "low_direction_depth",
            "count": 1,
            "ids": [],
            "detail": "方向探索深度不足：" + "；".join(miss) + "。",
        })
    if single_src:
        sids = [str(h.get("id")) for h in single_src]
        blockers.append({
            "kind": "single_source_hypotheses",
            "count": len(single_src),
            "ids": sids,
            "detail": f"仍有 {len(single_src)} 条活跃假设缺乏 >=2 个独立域名交叉验证（{', '.join(sids[:6])}）。",
        })
    min_hyps = int(tgt.get("min_hyps") or 2)
    if hyps and budget_min >= 120 and len(hyps) < min_hyps and len(dirs) >= min_hyps:
        covered_l1 = {str(h.get("direction_id") or "") for h in hyps if h.get("direction_id")}
        uncov_ids = [
            str(d.get("id") or "") for d in dirs
            if not str(d.get("parent_id") or "").strip() and int(d.get("depth") or 1) < 2
            and d.get("status") != "pruned" and str(d.get("id") or "") not in covered_l1
        ][:6]
        blockers.append({
            "kind": "insufficient_hypotheses",
            "count": min_hyps - len(hyps),
            "ids": uncov_ids,
            "detail": (
                f"核心假设数量不足（当前 {len(hyps)} / 目标 >= {min_hyps}），禁止只围着少数假设反复审稿！"
                + (f"请优先为未覆盖模块（{', '.join(uncov_ids)}）建立独立可证伪假设。" if uncov_ids else "请为其余核心模块建立独立可证伪假设。")
            ),
        })
    if budget_min >= 120:
        l1_active = [
            d for d in dirs
            if not str(d.get("parent_id") or "").strip() and int(d.get("depth") or 1) < 2 and d.get("status") != "pruned"
        ]
        if len(l1_active) >= 4:
            dir_parent = {str(d.get("id") or ""): str(d.get("parent_id") or "").strip() for d in dirs if d.get("id")}
            def _root_of(did: str) -> str:
                seen_r = set()
                cur_r = did
                while cur_r and cur_r in dir_parent and cur_r not in seen_r:
                    seen_r.add(cur_r)
                    pr = dir_parent[cur_r]
                    if pr and pr in dir_parent:
                        cur_r = pr
                    else:
                        break
                return cur_r
            ev_per_l1: dict[str, int] = {}
            for _ev in evs:
                if _ev.get("provenance_verified", True):
                    _rk = _root_of(str(_ev.get("direction_id") or ""))
                    ev_per_l1[_rk] = ev_per_l1.get(_rk, 0) + 1
            under_cov = [d for d in l1_active if ev_per_l1.get(str(d.get("id") or ""), 0) < 2]
            if under_cov:
                u_ids = [str(d.get("id") or "") for d in under_cov[:6]]
                blockers.append({
                    "kind": "module_coverage_gap",
                    "count": len(under_cov),
                    "ids": u_ids,
                    "detail": f"仍有 {len(under_cov)} 个活跃 L1 模块实读证据不足 2 条（{', '.join(u_ids)}），请均衡深挖所有模块。",
                })
    if budget_min >= 90 and len(evs) >= min_ev and len(rt_logs) >= min_rt and not brain.get("solution_loop_done"):
        sol_cov = _solution_loop_coverage(brain)
        if sol_cov["covered"] < 2:
            blockers.append({
                "kind": "solution_derivation_gap",
                "count": 2 - sol_cov["covered"],
                "ids": sol_cov["missing"],
                "detail": (
                    f"第二环「结论驱动的方案衍生与自毁检验」覆盖不足（{sol_cov['covered']}/5 维），"
                    "请围绕当前核心结论继续派生二阶方向并实读取证：落地执行机制 / 标杆正反拆解（可抄 vs 不可抄）/ 方案自毁反攻 / 非共识白地打法 / 2–5 年多情景推演。"
                ),
            })
    # Phase 4 budget utilization escalation for long-budget research (>=45m)
    wave_no = int(brain.get("wave_index") or 1)
    min_waves_long = 8 if budget_min >= 240 else (4 if budget_min >= 120 else 3)
    if (
        not blockers
        and budget_min >= 45
        and b_sec > 0
        and float(elapsed_sec or 0.0) < b_sec * 0.45
        and wave_no < min_waves_long
        and int(brain.get("no_new_evidence_waves") or 0) < 2
    ):
        el_m = int(round(float(elapsed_sec or 0.0) / 60.0))
        blockers.append({
            "kind": "budget_underutilized",
            "count": 1,
            "ids": [],
            "detail": (
                f"当前仅使用约 {el_m}/{budget_min} 分钟（第 {wave_no} 波 / 目标 >= {min_waves_long} 波），"
                "距离本档位深度探索目标仍有充裕预算。请自动升级进入二阶深挖（如：L2/L3 细分技术/商业边界、"
                "近 30 天最新反例、跨行业/竞品对照或定量敏感性验算），切勿草率结束。"
            ),
        })

    summary = "；".join(b["detail"] for b in blockers) if blockers else "所有收敛门控已达标，允许成稿收尾。"
    return {
        "converged": len(blockers) == 0,
        "phase": ph["phase"],
        "phase_name": ph["phase_name"],
        "blockers": blockers,
        "unresolved_rejects": len(unresolved),
        "open_high_questions": len(open_high_q),
        "l2_directions": len(l2_dirs),
        "targets": {
            "budget_min": budget_min,
            "min_ev": min_ev,
            "min_rt": min_rt,
            "min_deep": min_deep,
            "min_l2": min_l2,
            "min_hyps": min_hyps,
            "q_prio_cut": q_prio_cut,
        },
        "summary": summary,
    }


def run_wave_meta_optimizer(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    current_step: int = 0,
    elapsed_sec: float = 0.0,
    budget_sec: float = 0.0,
    triggered_by_empty_exit: bool = False,
) -> dict[str, Any]:
    """Inner-loop meta-optimizer executed between cognitive waves inside the same run."""
    g = genome or DEFAULT_GENOME
    evs = brain.get("evidence") or []
    hyps = brain.get("hypotheses") or []
    dirs = brain.get("directions") or []
    qs = brain.get("questions") or []
    rt_logs = brain.get("red_team_logs") or []

    prev_ev = int(brain.get("last_wave_ev_count") or 0)
    prev_rt = int(brain.get("last_wave_rt_count") or 0)
    prev_steps = int(brain.get("last_wave_step_count") or 0)
    steps_delta = max(0, int(current_step or 0) - prev_steps)

    empty_warn = ""
    if triggered_by_empty_exit and steps_delta < 3:
        # Empty-talk exit attempt: NEVER advance no_new_evidence_waves!
        brain["empty_exit_strikes"] = int(brain.get("empty_exit_strikes") or 0) + 1
        empty_warn = (
            f"【警告：检测到空嘴尝试收尾（连续 {brain['empty_exit_strikes']} 次 · 上轮仅执行 {steps_delta} 步工具）】"
            "严禁空谈总结，本轮必须立刻并发调用 web_search / web_fetch_batch / browser_read / research_red_team 推进实际缺口！"
        )
    else:
        brain["empty_exit_strikes"] = 0
        if steps_delta >= 3 and len(evs) <= prev_ev and len(rt_logs) <= prev_rt:
            brain["no_new_evidence_waves"] = int(brain.get("no_new_evidence_waves") or 0) + 1
        elif len(evs) > prev_ev or len(rt_logs) > prev_rt:
            brain["no_new_evidence_waves"] = 0

    brain["last_wave_ev_count"] = len(evs)
    brain["last_wave_rt_count"] = len(rt_logs)
    brain["last_wave_step_count"] = int(current_step or 0)
    brain["wave_index"] = int(brain.get("wave_index") or 1) + 1
    wave_no = int(brain["wave_index"])
    record_wave_snapshot(brain, genome, label=f"第 {wave_no} 波", event_kind="wave")

    now = _now_iso()
    pruned_now: list[str] = []
    for d in dirs:
        if d.get("status") in ("pruned", "done"):
            continue
        visits = max(0, int(d.get("visits") or 0))
        t1_h = max(0, int(d.get("t1_hits") or 0))
        contra = max(0, int(d.get("contradictions_found") or 0))
        d["yield_rate"] = round((t1_h * 1.5 + contra * 2.0) / max(1, visits), 3)
        if visits >= 4 and t1_h == 0 and contra == 0:
            d["status"] = "pruned"
            pruned_now.append(str(d.get("id") or ""))
            brain.setdefault("rsi_events", []).append({
                "ts": now,
                "loop": "inner",
                "kind": "direction_pruned_low_yield",
                "direction_id": d.get("id"),
                "reason": f"已探索 {visits} 次但 T1 命中与证伪发现均为 0，波次优化器自动剪枝。",
            })

    ranked = compute_uct_scores(brain, g)
    has_child = {str(d.get("parent_id") or "").strip() for d in dirs if str(d.get("parent_id") or "").strip()}
    contested_dids = {str(h.get("direction_id") or "") for h in hyps if h.get("status") in ("contested", "refuted") or _is_unresolved_reject(h)}
    drill_targets = [
        d for d in ranked
        if str(d.get("id") or "") not in has_child and (d.get("status") == "deep_dive" or str(d.get("id") or "") in contested_dids or d == ranked[0])
    ][:3]

    gate = check_convergence_gate(brain, g, elapsed_sec=elapsed_sec, budget_sec=budget_sec, steps_count=current_step)
    b_sec = float(budget_sec or 0.0) or float(brain.get("budget_min") or 15) * 60.0
    rem_min = max(0, int(round(max(0.0, b_sec - float(elapsed_sec or 0.0)) / 60.0)))
    el_min = max(0, int(round(float(elapsed_sec or 0.0) / 60.0)))
    t1_n = sum(1 for e in evs if e.get("tier") == "T1")
    t1_pct = int(round((t1_n / len(evs)) * 100)) if evs else 0

    lines = [
        f"【第 {wave_no} 波 · P{gate['phase']} {gate['phase_name']}（Wave Compaction 已折叠上波原始返回，完整证据在 ResearchBrain）】",
        f"进度：已用 {el_min}m / 剩余约 {rem_min}m | 步数 {int(current_step or 0)} | 方向 {len(dirs)}（活跃 {len(ranked)}）| 证据 {len(evs)}（T1 {t1_pct}%）| 假设 {len(hyps)} | 红队 {len(rt_logs)} 轮 | 有效空转波次 {brain['no_new_evidence_waves']}",
    ]
    if empty_warn:
        lines.insert(0, empty_warn)
    if gate["blockers"]:
        lines.append("\n■ 本波必须清零的收敛缺口：")
        for idx, blk in enumerate(gate["blockers"], 1):
            lines.append(f"  {idx}. [{blk['kind']}] {blk['detail']}")
    open_qs = sorted([q for q in qs if q.get("status") == "open"], key=lambda x: -int(x.get("priority") or 0))
    if open_qs:
        lines.append("\n■ 待销项高优追问（取证后带 evidence_ids 调用 answer_question）：")
        for q in open_qs[:6]:
            lines.append(f"  - {q['id']} [P{q.get('priority',5)}|{q.get('kind','deepen')}] {str(q.get('question') or '')[:110]}")
    unres = [h for h in hyps if _is_unresolved_reject(h)]
    if unres:
        lines.append("\n■ 被红队打回/锁定待复审假设（补新 T1 证据后必须重跑 research_red_team）：")
        for h in unres[:5]:
            lines.append(f"  - {h['id']} [{h.get('verdict')}|{h.get('confidence')}%|RT={h.get('red_team_rounds',0)}] {str(h.get('statement') or '')[:100]}")
    if drill_targets:
        lines.append("\n■ 推荐派生 L2 细分子方向（add_direction 传 parent_id）：" + "；".join(
            f"{d['id']}「{str(d.get('title') or '')[:32]}」(UCT={d.get('uct_score')})" for d in drill_targets
        ))
    recent_evs = [e for e in evs if e.get("provenance_verified", True)][-10:]
    if recent_evs:
        lines.append("■ 最近可用证据 ID（销项 answer_questions 或 revise_hypothesis 可直接引用）：" + ", ".join(
            f"{e.get('id')}({e.get('direction_id') or '-'}|{e.get('tier')})" for e in reversed(recent_evs)
        ))
    if pruned_now:
        lines.append("\n■ 内环 RSI 已自动剪枝低产出方向：" + ", ".join(pruned_now))
    if brain.get("demoted_hosts"):
        lines.append("■ 已降级浏览器优先域名（勿再 web_fetch）：" + ", ".join(brain["demoted_hosts"][:8]))
    if brain.get("unreachable_hosts"):
        lines.append("■ 本轮网络不可达黑名单（严禁再用 browser_open/web_fetch，改搜镜像或 GitHub）：" + ", ".join(brain["unreachable_hosts"][:8]))
    if len(evs) >= max(8, gate["targets"]["min_ev"] // 2) or gate["phase"] >= 3:
        sol_cov = _solution_loop_coverage(brain)
        lines.append(
            f"\n■ 第二环：结论驱动的五维方案衍生与自毁检验（已覆盖 {sol_cov['covered']}/5 维 · 缺口：{', '.join(sol_cov['missing']) or '无'}）："
            "\n  别只停在诊断问题！围绕刚形成的核心结论继续递归派生 5 类二阶子方向并实读取证："
            "① 落地机制拆解（How：最小可行路径、成本与周期门槛）；"
            "② 标杆正反解剖（Who：真实成败案例中可迁移机制 vs 绝对不可抄基因）；"
            "③ 方案自毁红队（凭什么它是真最优解/真壁垒？技术或周期再快 10 倍会不会被击穿？）；"
            "④ 市场未定价的非共识白地打法（必须有早期信号或跨行业锚点）；"
            "⑤ 2–5 年多情景未来推演与可公开追踪的预警哨兵。"
        )
    lines.append(
        "\n■ 本波效率要求：1) 宽并发取证——一次并行发多条 web_search 或用 web_fetch_batch(最多 6 个 URL)；"
        "2) 实读验真——T1 证据必须先经 web_fetch/web_fetch_batch/browser_read 实读全文，否则会被自动降级为 T3；"
        "3) answer_question 销项高优追问必须附带 evidence_ids；"
        "4) 对已补新证据的待复审假设重跑 research_red_team，清零全部缺口后再调 research_compile_report。"
    )
    wave_brief = "\n".join(lines)[:2600]
    return {
        "wave_index": wave_no,
        "phase": gate["phase"],
        "phase_name": gate["phase_name"],
        "empty_exit_strikes": int(brain.get("empty_exit_strikes") or 0),
        "no_new_evidence_waves": int(brain["no_new_evidence_waves"]),
        "pruned_now": pruned_now,
        "drill_targets": [d.get("id") for d in drill_targets],
        "gate": gate,
        "wave_brief": wave_brief,
    }


# ---------------------------------------------------------------------------
# Outer-Loop RSI: Evaluate Run, Mutate Genome, Verify Against History, Promote
# ---------------------------------------------------------------------------

def evaluate_run(brain: dict[str, Any], steps_count: int = 0, genome: dict[str, Any] | None = None) -> dict[str, Any]:
    evs = brain.get("evidence") or []
    hyps = brain.get("hypotheses") or []
    dirs = brain.get("directions") or []
    qs = brain.get("questions") or []
    hstats = brain.get("host_stats") or {}
    g = genome or DEFAULT_GENOME

    budget_min = max(1, int(brain.get("budget_min") or 15))
    ev_target = max(10, min(40, int(budget_min * 0.55) + 4))

    t1_n = sum(1 for e in evs if e.get("tier") == "T1")
    t1_ratio = (t1_n / len(evs)) if evs else 0.0
    t1_score = min(20.0, (t1_ratio / max(0.25, float(g.get("min_t1_ratio") or 0.45))) * 20.0) * min(1.0, len(evs) / 6.0)

    ev_by_id = {str(e.get("id") or ""): e for e in evs}
    cv_n = sum(
        1 for h in hyps
        if len(_distinct_domains_for_hyp(h, ev_by_id, brain=brain)) >= 2 and not h.get("needs_re_review")
    )
    cv_ratio = (cv_n / len(hyps)) if hyps else 0.0
    cv_score = min(20.0, cv_ratio * 20.0)

    # Red-team closure (max 25.0): requires multi-round review AND closing rejects
    rt_runs = len(brain.get("red_team_logs") or [])
    rev_n = sum(len(h.get("revisions") or []) for h in hyps)
    rt_pts = min(15.0, (8.0 if rt_runs >= 1 else 0.0) + (7.0 if rt_runs >= 2 else 0.0))
    closed_n = sum(
        1 for h in hyps
        if (str(h.get("verdict") or "") == "accept" and not h.get("needs_re_review")) or str(h.get("status") or "") == "refuted"
    )
    closure_pts = (closed_n / len(hyps)) * 10.0 if hyps else 0.0
    fals_score = min(25.0, rt_pts + closure_pts)

    # Evidence & L2 depth scaled by budget (max 20.0)
    l2_n = sum(1 for d in dirs if str(d.get("parent_id") or "").strip() or int(d.get("depth") or 1) >= 2)
    depth_score = min(14.0, (len(evs) / float(ev_target)) * 14.0) + min(6.0, l2_n * 3.0)

    # Fetch efficiency & quantitative verification (max 15.0)
    tot_ok = sum(int(v.get("ok") or 0) for v in hstats.values())
    tot_fail = sum(int(v.get("fail") or 0) for v in hstats.values())
    tot_fetch = tot_ok + tot_fail
    fetch_eff = (tot_ok / tot_fetch) if tot_fetch else 0.85
    quant_score = fetch_eff * 10.0 + min(5.0, len(brain.get("calc_logs") or []) * 2.5)

    # Strict anti-inflation penalties
    unresolved_rejects_n = sum(1 for h in hyps if _is_unresolved_reject(h))
    open_high_q_n = sum(1 for q in qs if q.get("status") == "open" and int(q.get("priority") or 0) >= 7)
    pen_reject = min(18.0, unresolved_rejects_n * 4.0)
    pen_q = min(15.0, open_high_q_n * 2.0)

    raw_total = t1_score + cv_score + fals_score + depth_score + quant_score
    fitness = round(max(0.0, min(100.0, raw_total - pen_reject - pen_q)), 1)

    chronic_403 = [
        h for h, s in hstats.items()
        if int(s.get("http_403") or 0) >= 2 or (int(s.get("fail") or 0) >= 2 and int(s.get("ok") or 0) == 0)
    ]
    weak_points = []
    if t1_ratio < float(g.get("min_t1_ratio") or 0.45):
        weak_points.append("low_t1_ratio")
    if chronic_403:
        weak_points.append("chronic_fetch_blocks")
    if hyps and rt_runs == 0:
        weak_points.append("missing_red_team")
    if unresolved_rejects_n > 0:
        weak_points.append("unresolved_rejects")
    if open_high_q_n > 0:
        weak_points.append("high_open_questions")
    if len(evs) < ev_target or (budget_min >= 20 and l2_n == 0):
        weak_points.append("shallow_depth")
    if hyps and cv_ratio < float(g.get("min_cross_verified_ratio") or 0.5):
        weak_points.append("low_cross_verify")

    res = {
        "ts": _now_iso(),
        "run_id": brain.get("run_id"),
        "steps_count": int(steps_count or 0),
        "evidence_total": len(evs),
        "ev_target": ev_target,
        "t1_count": t1_n,
        "t1_ratio": round(t1_ratio, 3),
        "cross_verified_ratio": round(cv_ratio, 3),
        "red_team_runs": rt_runs,
        "revisions_count": rev_n,
        "unresolved_rejects": unresolved_rejects_n,
        "open_high_questions": open_high_q_n,
        "l2_directions": l2_n,
        "fetch_efficiency": round(fetch_eff, 3),
        "chronic_403_hosts": sorted(chronic_403),
        "weak_points": weak_points,
        "fitness_score": fitness,
    }
    brain["last_eval"] = res
    return res


def _replay_genome_score(genome: dict[str, Any], history_runs: list[dict[str, Any]]) -> float:
    """Estimate expected fitness of a genome across recorded historical runs."""
    if not history_runs:
        return 0.0
    bf = {str(x).lower() for x in (genome.get("browser_first_hosts") or [])}
    min_rt_r = int(genome.get("min_red_team_rounds") or 2)
    rt_every = int(genome.get("red_team_every_steps") or 8)
    anom_b = float(genome.get("anomaly_bonus") or 0.85)
    uct_c = float(genome.get("uct_c") or 1.35)
    wc_steps = int(genome.get("wave_compact_steps") or 24)
    min_cv = float(genome.get("min_cross_verified_ratio") or 0.50)

    scores = []
    for hr in history_runs[-12:]:
        base = float(hr.get("fitness_score") or 0.0)
        wp = set(hr.get("weak_points") or [])
        blocked = [str(h).lower() for h in (hr.get("chronic_403_hosts") or [])]
        saved_hosts = sum(1 for h in blocked if h in bf or any(h.endswith("." + x) for x in bf))
        bonus = min(8.0, saved_hosts * 2.5)
        if int(hr.get("red_team_runs") or 0) == 0 and rt_every <= 6:
            bonus += 3.0
        if ("unresolved_rejects" in wp or int(hr.get("unresolved_rejects") or 0) > 0) and (rt_every <= 6 or min_rt_r >= 2):
            bonus += 3.5 + max(0, min_rt_r - 2) * 1.0 + max(0, 8 - rt_every) * 0.5
        if ("high_open_questions" in wp or int(hr.get("open_high_questions") or 0) > 0) and anom_b >= 1.0:
            bonus += min(4.0, (anom_b - 0.85) * 8.0)
        if "shallow_depth" in wp and (uct_c >= 1.45 or wc_steps <= 22):
            bonus += min(4.0, max(0.0, uct_c - 1.35) * 6.0 + max(0, 24 - wc_steps) * 0.4)
        if "low_cross_verify" in wp and min_cv >= 0.55:
            bonus += min(3.0, (min_cv - 0.50) * 15.0)
        if float(hr.get("t1_ratio") or 0) < 0.45 and float(genome.get("min_t1_ratio") or 0.45) >= 0.50:
            bonus += 2.0
        scores.append(min(100.0, base + bonus))
    return round(sum(scores) / len(scores), 2)


def evolve_genome(store_dir: str, eval_res: dict[str, Any], brain: dict[str, Any] | None = None) -> dict[str, Any]:
    with _LOCK:
        cur = load_genome(store_dir)
        hist = _read_json(_history_path(store_dir), [])
        if not isinstance(hist, list):
            hist = []
        hist.append(copy.deepcopy(eval_res))
        hist = hist[-50:]
        _atomic_write_json(_history_path(store_dir), hist)

        parent_ver = int(cur.get("version") or 1)
        cand = copy.deepcopy(cur)
        mutations = []

        # Mutation 1: promote chronically blocked hosts to browser_first_hosts
        bf = list(cand.get("browser_first_hosts") or [])
        bf_low = {str(x).lower() for x in bf}
        for h in (eval_res.get("chronic_403_hosts") or []):
            hl = str(h).lower()
            if hl and hl not in bf_low:
                bf.append(hl)
                bf_low.add(hl)
                mutations.append(f"+browser_first:{hl}")
        cand["browser_first_hosts"] = bf

        # Mutation 2: tighten red-team cadence if skipped
        wp = eval_res.get("weak_points") or []
        if "missing_red_team" in wp and int(cand.get("red_team_every_steps") or 8) > 5:
            cand["red_team_every_steps"] = max(5, int(cand.get("red_team_every_steps") or 8) - 2)
            mutations.append(f"red_team_every_steps->{cand['red_team_every_steps']}")

        # Mutation 3: raise T1 ratio target and info_gain weight if T1 share is low
        if "low_t1_ratio" in wp:
            new_min = round(min(0.65, float(cand.get("min_t1_ratio") or 0.45) + 0.05), 2)
            if new_min != float(cand.get("min_t1_ratio") or 0.45):
                cand["min_t1_ratio"] = new_min
                mutations.append(f"min_t1_ratio->{new_min}")
            tw = dict(cand.get("triage_weights") or DEFAULT_GENOME["triage_weights"])
            tw["verifiability"] = round(min(0.35, float(tw.get("verifiability") or 0.20) + 0.03), 2)
            tw["info_gain"] = round(max(0.20, 1.0 - tw["verifiability"] - float(tw.get("relevance") or 0.30) - float(tw.get("novelty") or 0.15)), 2)
            cand["triage_weights"] = tw
            mutations.append(f"verifiability_w->{tw['verifiability']}")

        # Mutation 4: tighten red-team re-verification when rejected hypotheses stayed unclosed
        if "unresolved_rejects" in wp:
            new_rt_every = max(6, int(cand.get("red_team_every_steps") or 8) - 1)
            if new_rt_every != int(cand.get("red_team_every_steps") or 8):
                cand["red_team_every_steps"] = new_rt_every
                mutations.append(f"red_team_every_steps->{new_rt_every}")
            new_min_rt = max(2, min(4, int(cand.get("min_red_team_rounds") or 2) + (1 if int(eval_res.get("red_team_runs") or 0) >= 2 else 0)))
            if new_min_rt != int(cand.get("min_red_team_rounds") or 2) or int(cand.get("min_red_team_rounds") or 2) < 2:
                cand["min_red_team_rounds"] = new_min_rt
                mutations.append(f"min_red_team_rounds->{new_min_rt}")
            rdirs = list(cand.get("red_team_directives") or [])
            d_rule = "For any previously rejected hypothesis, require at least one new T1 primary source before upgrading verdict to accept."
            if d_rule not in rdirs:
                rdirs.append(d_rule)
                cand["red_team_directives"] = rdirs[:8]
                mutations.append("+rt_directive:re_review_t1")

        # Mutation 5: boost anomaly bonus when high-priority open questions remained unanswered
        if "high_open_questions" in wp:
            new_anom = round(min(1.6, float(cand.get("anomaly_bonus") or 0.85) + 0.15), 2)
            if new_anom != float(cand.get("anomaly_bonus") or 0.85):
                cand["anomaly_bonus"] = new_anom
                mutations.append(f"anomaly_bonus->{new_anom}")

        # Mutation 6: encourage deeper exploration and earlier wave compaction on shallow runs
        if "shallow_depth" in wp:
            new_uct = round(min(2.2, float(cand.get("uct_c") or 1.35) + 0.15), 2)
            if new_uct != float(cand.get("uct_c") or 1.35):
                cand["uct_c"] = new_uct
                mutations.append(f"uct_c->{new_uct}")
            new_wc = max(20, int(cand.get("wave_compact_steps") or 24) - 2)
            if new_wc != int(cand.get("wave_compact_steps") or 24):
                cand["wave_compact_steps"] = new_wc
                mutations.append(f"wave_compact_steps->{new_wc}")

        # Mutation 7: tighten cross-verification requirement when single-source claims persisted
        if "low_cross_verify" in wp:
            new_cv = round(min(0.80, float(cand.get("min_cross_verified_ratio") or 0.50) + 0.05), 2)
            if new_cv != float(cand.get("min_cross_verified_ratio") or 0.50):
                cand["min_cross_verified_ratio"] = new_cv
                mutations.append(f"min_cross_verified_ratio->{new_cv}")

        # Update fitness snapshot on current genome if no mutation proposed
        if not mutations:
            cur["fitness_score"] = eval_res.get("fitness_score")
            save_genome(store_dir, cur, push_lineage=True)
            return {
                "ok": True,
                "promoted": False,
                "genome_version": parent_ver,
                "fitness_score": eval_res.get("fitness_score"),
                "mutations": [],
                "message": f"策略基因 v{parent_ver} 保持不变（本次得分 {eval_res.get('fitness_score')}）",
            }

        parent_replay = _replay_genome_score(cur, hist)
        cand_replay = _replay_genome_score(cand, hist)
        if cand_replay >= parent_replay:
            cand["version"] = parent_ver + 1
            cand["parent_version"] = parent_ver
            cand["created_at"] = _now_iso()
            cand["fitness_score"] = eval_res.get("fitness_score")
            cand["note"] = "Auto-RSI: " + ", ".join(mutations[:4])
            save_genome(store_dir, cand, push_lineage=True)
            ev_rec = {
                "ts": _now_iso(),
                "loop": "outer",
                "promoted": True,
                "from_version": parent_ver,
                "to_version": cand["version"],
                "parent_replay_score": parent_replay,
                "cand_replay_score": cand_replay,
                "mutations": mutations,
            }
            if isinstance(brain, dict):
                brain.setdefault("rsi_events", []).append(ev_rec)
                brain["genome_version"] = cand["version"]
            return {
                "ok": True,
                "promoted": True,
                "from_version": parent_ver,
                "genome_version": cand["version"],
                "fitness_score": eval_res.get("fitness_score"),
                "parent_replay_score": parent_replay,
                "cand_replay_score": cand_replay,
                "mutations": mutations,
                "message": f"RSI 外环已验证晋级策略基因 v{parent_ver} → v{cand['version']}（回放分 {parent_replay} → {cand_replay}）",
            }
        return {
            "ok": True,
            "promoted": False,
            "genome_version": parent_ver,
            "fitness_score": eval_res.get("fitness_score"),
            "parent_replay_score": parent_replay,
            "cand_replay_score": cand_replay,
            "mutations": mutations,
            "message": f"候选变异未跑赢父代（{cand_replay} < {parent_replay}），保持 v{parent_ver}",
        }


# ---------------------------------------------------------------------------
# Prompt Brief & UI Payload
# ---------------------------------------------------------------------------

def render_brain_prompt_tail(brain: dict[str, Any], genome: dict[str, Any], current_step: int = 0) -> str:
    ranked = compute_uct_scores(brain, genome)
    dirs = brain.get("directions") or []
    hyps = brain.get("hypotheses") or []
    qs = [q for q in (brain.get("questions") or []) if q.get("status") == "open"]
    evs = brain.get("evidence") or []
    t1_n = sum(1 for e in evs if e.get("tier") == "T1")
    t2_n = sum(1 for e in evs if e.get("tier") == "T2")
    t3_n = sum(1 for e in evs if e.get("tier") == "T3")

    gate = check_convergence_gate(brain, genome, steps_count=current_step)
    lines = [
        "\n【研究大脑状态（v0.48.0）】"
        f"基因 v{genome.get('version', 1)} | 第 {int(brain.get('wave_index') or 1)} 波 | 方向 {len(dirs)}（活跃 {len(ranked)} / 剪枝 {sum(1 for d in dirs if d.get('status')=='pruned')}）"
        f" | 证据 {len(evs)}（T1:{t1_n} T2:{t2_n} T3:{t3_n}）| 假设 {len(hyps)}（待复审 {gate['unresolved_rejects']}）| 待追问 {len(qs)}（高优 {gate['open_high_questions']}）"
    ]
    try:
        import research_profiles as _rp
        _pf = _rp.match_profile(str(brain.get("goal") or ""), str(brain.get("profile_id") or ""))
        lines.append(
            f"【研究模板：{_pf.get('name') or _pf.get('id')}】优先检索包：{','.join(_pf.get('preferred_search_packs') or ['multi'])}"
            f" | 必覆维度：{'、'.join((_pf.get('core_dimensions') or [])[:3])}"
            f" | 红队重点：{'；'.join((_pf.get('red_team_focus') or [])[:2])}"
        )
    except Exception:
        pass
    if not gate["converged"]:
        lines.append("收敛门控未通过（严禁提前成稿）：" + "；".join(b["kind"] for b in gate["blockers"][:5]))
    if ranked:
        lines.append("MCTS/UCT 最高优先方向：" + "；".join(
            f"{d['id']}[{d['status']}|UCT={d['uct_score']}] {d['title'][:40]}" for d in ranked[:4]
        ))
    if hyps:
        lines.append("活跃假设：" + "；".join(
            f"{h['id']}[{h['status']}|{h['confidence']}%|RT={h.get('red_team_rounds',0)}] {h['statement'][:42]}"
            for h in hyps[:6]
        ))
    if qs:
        qs_sorted = sorted(qs, key=lambda x: -int(x.get("priority") or 5))
        lines.append("高优自问：" + "；".join(f"{q['id']}[{q['kind']}|P{q['priority']}] {q['question'][:46]}" for q in qs_sorted[:4]))
    recent_evs = [e for e in evs if e.get("provenance_verified", True)][-10:]
    if recent_evs:
        lines.append("最近可用证据 ID（销项 answer_questions / 修订假设可直接引用）：" + ", ".join(
            f"{e.get('id')}({e.get('direction_id') or '-'}|{e.get('tier')})" for e in reversed(recent_evs)
        ))
    if brain.get("demoted_hosts"):
        lines.append("本轮自动降级（勿再 web_fetch，直走 browser_read）：" + ", ".join(brain["demoted_hosts"][:8]))
    if brain.get("unreachable_hosts"):
        lines.append("本轮网络不可达黑名单（严禁再用 browser_open/web_fetch，立即改搜镜像或 GitHub）：" + ", ".join(brain["unreachable_hosts"][:8]))

    unconsumed = [s for s in (brain.get("steering_notes") or []) if not s.get("consumed")]
    if unconsumed:
        lines.append("【用户中途递纸条（立即采纳）】" + "；".join(s["note"] for s in unconsumed[-3:]))
        for s in unconsumed:
            s["consumed"] = True

    rt_every = max(4, int(genome.get("red_team_every_steps") or 8))
    if hyps and (int(current_step or 0) - int(brain.get("last_red_team_step") or 0)) >= rt_every:
        lines.append(f"【元认知提醒：该做红队审查了】距上次红队审稿已过 ≥{rt_every} 步，请立刻调用 research_red_team 对置信度最高的假设进行独立挑刺与证伪！")
    return "\n".join(lines)


def brain_ui_payload(brain: dict[str, Any], genome: dict[str, Any] | None = None) -> dict[str, Any]:
    g = genome or DEFAULT_GENOME
    compute_uct_scores(brain, g)
    evs = brain.get("evidence") or []
    hyps = brain.get("hypotheses") or []
    dirs = brain.get("directions") or []
    revs = sum(len(h.get("revisions") or []) for h in hyps)
    gate = check_convergence_gate(brain, g)
    host_counts: dict[str, int] = {}
    for _e in evs:
        _h = str(_e.get("host") or "").strip().lower()
        if _h:
            host_counts[_h] = host_counts.get(_h, 0) + 1
    top_hosts = [
        {"host": h, "count": cnt}
        for h, cnt in sorted(host_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    ]
    calc_logs_raw = brain.get("calc_logs") or []
    calc_logs_ui = []
    for _idx, _c in enumerate(calc_logs_raw[-8:]):
        if not isinstance(_c, dict):
            continue
        _res_s = ""
        if _c.get("result") is not None:
            try:
                _res_s = json.dumps(_c.get("result"), ensure_ascii=False)[:600]
            except Exception:
                _res_s = str(_c.get("result"))[:600]
        calc_logs_ui.append({
            "label": str(_c.get("label") or _c.get("title") or f"定量验算 #{max(1, len(calc_logs_raw) - 8 + _idx + 1)}")[:90],
            "result": _res_s,
            "stdout": str(_c.get("stdout") or "")[:600],
            "error": str(_c.get("error") or "")[:240],
            "ts": str(_c.get("ts") or ""),
        })
    return {
        "run_id": brain.get("run_id"),
        "goal": str(brain.get("goal") or "")[:160],
        "goal_full": str(brain.get("goal") or "")[:900],
        "genome_version": int(g.get("version") or brain.get("genome_version") or 1),
        "wave_index": int(brain.get("wave_index") or 1),
        "phase": int(gate.get("phase") or brain.get("phase") or 1),
        "phase_name": str(gate.get("phase_name") or "广度建图"),
        "unresolved_rejects": int(gate.get("unresolved_rejects") or 0),
        "open_high_q": int(gate.get("open_high_questions") or 0),
        "converged": bool(gate.get("converged")),
        "gate_summary": str(gate.get("summary") or "")[:240],
        "gate_blockers": [
            {
                "kind": str(b.get("kind") or ""),
                "count": int(b.get("count") or 0),
                "ids": [str(x) for x in (b.get("ids") or [])[:6]],
                "detail": str(b.get("detail") or "")[:200],
            }
            for b in (gate.get("blockers") or [])[:8]
            if isinstance(b, dict)
        ],
        "counts": {
            "directions_total": len(dirs),
            "directions_deep": sum(1 for d in dirs if d.get("status") == "deep_dive"),
            "directions_pruned": sum(1 for d in dirs if d.get("status") == "pruned"),
            "evidence_total": len(evs),
            "t1": sum(1 for e in evs if e.get("tier") == "T1"),
            "t2": sum(1 for e in evs if e.get("tier") == "T2"),
            "t3": sum(1 for e in evs if e.get("tier") == "T3"),
            "hypotheses": len(hyps),
            "revisions": revs,
            "red_team_runs": len(brain.get("red_team_logs") or []),
            "open_questions": sum(1 for q in (brain.get("questions") or []) if q.get("status") == "open"),
            "unresolved_rejects": int(gate.get("unresolved_rejects") or 0),
            "open_high_q": int(gate.get("open_high_questions") or 0),
            "wave_index": int(brain.get("wave_index") or 1),
        },
        "directions": [
            {
                "id": d.get("id"),
                "parent_id": d.get("parent_id", ""),
                "depth": int(d.get("depth") or 1),
                "title": d.get("title"),
                "status": d.get("status"),
                "uct_score": d.get("uct_score"),
                "rationale": d.get("rationale"),
                "t1_hits": d.get("t1_hits", 0),
                "contradictions_found": d.get("contradictions_found", 0),
            }
            for d in sorted(dirs, key=lambda x: (-float(x.get("uct_score") or 0), str(x.get("id") or "")))[:24]
        ],
        "hypotheses": [
            {
                "id": h.get("id"),
                "direction_id": str(h.get("direction_id") or ""),
                "statement": h.get("statement"),
                "crux": str(h.get("crux") or "")[:260],
                "status": h.get("status"),
                "confidence": h.get("confidence"),
                "verdict": h.get("verdict"),
                "needs_re_review": bool(h.get("needs_re_review")),
                "red_team_rounds": h.get("red_team_rounds", 0),
                "risk_boundaries": [str(x)[:200] for x in (h.get("risk_boundaries") or [])[:3]],
                "supporting": [str(x) for x in (h.get("supporting") or [])[:12]],
                "refuting": [str(x) for x in (h.get("refuting") or [])[:12]],
                "revisions": [
                    {
                        "round": r.get("round"),
                        "prev_status": str(r.get("prev_status") or ""),
                        "new_status": str(r.get("new_status") or ""),
                        "prev_conf": r.get("prev_conf"),
                        "new_conf": r.get("new_conf"),
                        "reason": str(r.get("reason") or "")[:220],
                        "ts": str(r.get("ts") or ""),
                    }
                    for r in (h.get("revisions") or [])[-8:]
                    if isinstance(r, dict)
                ],
                "last_revision": (h.get("revisions") or [None])[-1],
            }
            for h in hyps[:12]
        ],
        "demoted_hosts": list(brain.get("demoted_hosts") or [])[:12],
        "unreachable_hosts": list(brain.get("unreachable_hosts") or [])[:12],
        "rsi_events": list(brain.get("rsi_events") or [])[-5:],
        "last_eval": brain.get("last_eval"),
        "compiled_reports": list(brain.get("compiled_reports") or [])[-3:],
        "latest_evidence": [
            {
                "id": e.get("id"), "tier": e.get("tier"), "title": str(e.get("title") or e.get("host") or "")[:90],
                "claim": str(e.get("claim") or "")[:320], "url": str(e.get("url") or "")[:300],
                "host": e.get("host") or "", "direction_id": str(e.get("direction_id") or ""),
                "added_at": str(e.get("added_at") or ""),
                "provenance_verified": bool(e.get("provenance_verified", True)),
            }
            for e in reversed(evs[-48:])
        ],
        "top_hosts": top_hosts,
        "calc_logs": calc_logs_ui,
        "steering_notes": [
            {
                "note": str(s.get("note") or "")[:200],
                "ts": str(s.get("ts") or ""),
                "consumed": bool(s.get("consumed")),
            }
            for s in (brain.get("steering_notes") or [])[-8:]
            if isinstance(s, dict)
        ],
        "fetched_count": len(brain.get("fetched_urls") or []),
        "calc_count": len(calc_logs_raw),
        "lanes_state": brain.get("lanes_state") or {},
        "wave_snapshots": list(brain.get("wave_snapshots") or [])[-18:],
        "timeline_events": sorted(
            (
                [
                    {
                        "kind": "evidence",
                        "id": str(e.get("id") or ""),
                        "ts": str(e.get("added_at") or e.get("ts") or ""),
                        "tier": str(e.get("tier") or ""),
                        "direction_id": str(e.get("direction_id") or ""),
                        "label": str(e.get("title") or e.get("claim") or "")[:48],
                    }
                    for e in evs[-32:]
                ]
                + [
                    {
                        "kind": "red_team",
                        "id": str(h.get("id") or ""),
                        "ts": str(r.get("ts") or ""),
                        "direction_id": str(h.get("direction_id") or ""),
                        "label": f"{h.get('id')} {r.get('prev_conf', '?')}%→{r.get('new_conf', '?')}%",
                    }
                    for h in hyps[:12]
                    for r in (h.get("revisions") or [])[-6:]
                    if isinstance(r, dict)
                ]
                + [
                    {
                        "kind": "steer",
                        "id": "STEER",
                        "ts": str(s.get("ts") or ""),
                        "direction_id": "",
                        "label": str(s.get("note") or "")[:48],
                    }
                    for s in (brain.get("steering_notes") or [])[-8:]
                    if isinstance(s, dict)
                ]
                + [
                    {
                        "kind": "calc",
                        "id": "PY",
                        "ts": str(c.get("ts") or ""),
                        "direction_id": "",
                        "label": str(c.get("label") or c.get("title") or "Python 验算")[:48],
                    }
                    for c in calc_logs_raw[-8:]
                    if isinstance(c, dict)
                ]
                + [
                    {
                        "kind": "rsi",
                        "id": str(ev.get("host") or ev.get("kind") or "RSI"),
                        "ts": str(ev.get("ts") or ""),
                        "direction_id": "",
                        "label": str(ev.get("reason") or ev.get("message") or "")[:48],
                    }
                    for ev in (brain.get("rsi_events") or [])[-6:]
                    if isinstance(ev, dict)
                ]
            ),
            key=lambda x: str(x.get("ts") or ""),
        )[-48:],
        "budget_min": int(brain.get("budget_min") or 15),
        "created_at": str(brain.get("created_at") or ""),
        "updated_at": str(brain.get("updated_at") or ""),
        "open_questions_list": [
            {
                "id": q.get("id"),
                "priority": int(q.get("priority") or 5),
                "direction_id": str(q.get("direction_id") or ""),
                "question": str(q.get("question") or "")[:140],
            }
            for q in sorted(
                [x for x in (brain.get("questions") or []) if x.get("status") == "open"],
                key=lambda x: -int(x.get("priority") or 0),
            )[:10]
        ],
    }


from research_templates import (
    _effective_hyp_status,
    _esc,
    _format_calc_pretty,
    _hyp_confidence_meter_html,
    _render_inline_md,
    _render_quant_charts_html,
    render_editorial_report_html,
    render_live_stage_html,
)

# ---------------------------------------------------------------------------
# Dual-Deliverable Compiler: 2-Stage Editorial Research Report Engine
# ---------------------------------------------------------------------------

from research_editorial import (  # noqa: E402
    _fallback_executive_brief,
    _safe_num_val,
    _sanitize_chart_spec,
    clean_thesis_text,
    group_evidence_by_l1,
    synthesize_executive_brief as _synthesize_executive_brief_impl,
    synthesize_report_chapters,
)


def synthesize_executive_brief(
    brain: dict[str, Any],
    genome: dict[str, Any] | None = None,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return _synthesize_executive_brief_impl(
        brain, genome=genome, llm_call_fn=llm_call_fn, extract_json_fn=_extract_json_obj,
    )


def compile_brain_deliverables(
    brain: dict[str, Any],
    genome: dict[str, Any],
    create_artifact_fn: Callable[..., dict[str, Any]],
    title: str = "",
    subtitle: str = "",
    steps_count: int = 0,
    llm_call_fn: Callable[[list[dict[str, Any]], bool], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    compute_uct_scores(brain, genome)
    eff_steps = int(steps_count or brain.get("last_wave_step_count") or 0)
    ev_eval = evaluate_run(brain, steps_count=eff_steps, genome=genome)
    goal = str(brain.get("goal") or "深度调研报告")
    rpt_title = str(title or f"深度调研报告 · {goal[:36]}").strip()
    rpt_sub = str(subtitle or f"基因 v{genome.get('version',1)} · 综合质量分 {ev_eval['fitness_score']}/100 · 一手源 T1 占比 {int(ev_eval['t1_ratio']*100)}%").strip()

    dirs = brain.get("directions") or []
    hyps = brain.get("hypotheses") or []
    evs = brain.get("evidence") or []
    calcs = brain.get("calc_logs") or []
    qs = brain.get("questions") or []
    known_eids = {str(e.get("id") or "") for e in evs if e.get("id")}
    verified_t1_n = sum(1 for e in evs if e.get("tier") == "T1" and e.get("provenance_verified", True))

    brief = synthesize_executive_brief(brain, genome, llm_call_fn=llm_call_fn)

    html_doc = render_editorial_report_html(brain, genome, ev_eval, brief, rpt_title, rpt_sub)

    html_art = create_artifact_fn(kind="html", title=rpt_title, subtitle=rpt_sub, html_content=html_doc, readonly_report=True)

    excel_art = None
    try:
        excel_art = create_artifact_fn(
            kind="excel",
            title=f"{rpt_title} · 证据明细表",
            subtitle=rpt_sub,
            sheets=[
                {
                    "name": "假设与自我推翻演化",
                    "headers": ["假设ID", "方向ID", "状态", "置信度%", "红队轮次", "裁决", "论断", "决胜观测点", "风险边界", "演化记录"],
                    "rows": [
                        [
                            h.get("id"), h.get("direction_id"), h.get("status"), h.get("confidence"),
                            h.get("red_team_rounds", 0), h.get("verdict"), h.get("statement"), h.get("crux"),
                            "；".join(str(x) for x in (h.get("risk_boundaries") or [])),
                            " | ".join(f"R{r.get('round')}:{r.get('prev_status')}({r.get('prev_conf')}%)->{r.get('new_status')}({r.get('new_conf')}%) {r.get('reason')}" for r in (h.get("revisions") or [])),
                        ]
                        for h in hyps
                    ] or [["—", "", "", "", "", "", "暂无假设", "", "", ""]],
                },
                {
                    "name": "分级证据明细",
                    "headers": ["证据ID", "方向ID", "等级", "时间", "核心事实", "原文摘录", "标题", "URL"],
                    "rows": [
                        [e.get("id"), e.get("direction_id"), e.get("tier"), e.get("published_at"), e.get("claim"), e.get("quote"), e.get("title"), e.get("url")]
                        for e in evs
                    ] or [["—", "", "", "", "暂无证据", "", "", ""]],
                },
                {
                    "name": "方向评估与剪枝记录",
                    "headers": ["方向ID", "方向名称", "状态", "UCT分", "访问次数", "T1命中", "发现矛盾", "取舍/剪枝理由"],
                    "rows": [
                        [d.get("id"), d.get("title"), d.get("status"), d.get("uct_score"), d.get("visits", 0), d.get("t1_hits", 0), d.get("contradictions_found", 0), d.get("rationale")]
                        for d in dirs
                    ] or [["—", "暂无方向", "", "", "", "", "", ""]],
                },
            ],
        )
    except Exception:
        excel_art = None

    rec_meta = {
        "ts": _now_iso(),
        "html_id": (html_art or {}).get("id") if isinstance(html_art, dict) else "",
        "excel_id": (excel_art or {}).get("id") if isinstance(excel_art, dict) else "",
        "fitness_score": ev_eval["fitness_score"],
    }
    brain.setdefault("compiled_reports", []).append(rec_meta)
    record_wave_snapshot(brain, genome, label="收敛成稿", event_kind="compiled")
    return {
        "ok": bool(isinstance(html_art, dict) and html_art.get("ok")),
        "html_artifact": html_art,
        "excel_artifact": excel_art,
        "eval": ev_eval,
        "brief_source": brief.get("_source"),
        "chart_count": len(brief.get("charts") or []),
        "summary": f"已基于研究大脑生成杂志级编辑报告与证据 Excel（质量分 {ev_eval['fitness_score']}/100，T1 证据 {ev_eval['t1_count']}/{ev_eval['evidence_total']}，红队审稿 {ev_eval['red_team_runs']} 次，自我修正 {ev_eval['revisions_count']} 次，定量图 {len(brief.get('charts') or [])} 张）。",
    }
