# -*- coding: utf-8 -*-
"""Declarative Research Profiles loader and matcher (Horizon-inspired).

Loads built-in JSON profiles from `<repo>/profiles/*.json` and optional user-defined
profiles from `<research_dir>/custom_profiles/*.json` without changing Python code.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,48}$")
_DEFAULT_PROFILES_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "profiles"))

_FALLBACK_DEFAULT: dict[str, Any] = {
    "id": "default",
    "name": "通用深度认知尽调",
    "tagline": "适用于跨行业战略、新趋势判断与复杂命题的系统证伪研究",
    "match_keywords": [],
    "preferred_search_packs": ["multi", "news", "academic", "cn"],
    "core_dimensions": [
        "一手事实与行业夸大剥离",
        "关键机制与因果链拆解",
        "正反标杆案例对比",
        "定量算账与压力测试",
        "分阶段落地蓝图与预警红线",
    ],
    "red_team_focus": [
        "核查是否存在幸存者偏差或单一软文来源",
        "检验核心数字的时间口径与单位边界",
        "寻找最强的公开反例与失败复盘",
    ],
    "editorial_rubric": "结论先行，用清晰对照与硬数字直击本质，所有判断附带成立边界与可盯盘红线。",
    "calc_focus": "用 Python 沙盒验证核心比例、单位经济学或基准/最坏情景对比。",
    "builtin": True,
}


def default_profiles_dir() -> str:
    return _DEFAULT_PROFILES_DIR


def _clean_str_list(vals: Any, max_items: int = 16, max_len: int = 160) -> list[str]:
    if isinstance(vals, str):
        raw = [x.strip() for x in re.split(r"[,，\n;；]+", vals) if x.strip()]
    elif isinstance(vals, list):
        raw = [str(x or "").strip() for x in vals if str(x or "").strip()]
    else:
        raw = []
    out: list[str] = []
    seen = set()
    for item in raw:
        s = item[:max_len]
        k = s.lower()
        if s and k not in seen:
            seen.add(k)
            out.append(s)
        if len(out) >= max_items:
            break
    return out


def _normalize_profile(raw: Any, *, builtin: bool = False, fallback_id: str = "") -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("id") or fallback_id or "").strip().lower()
    if not _SAFE_ID_RE.match(pid):
        return None
    name = str(raw.get("name") or pid).strip()[:48]
    return {
        "id": pid,
        "name": name,
        "tagline": str(raw.get("tagline") or "").strip()[:120],
        "match_keywords": _clean_str_list(raw.get("match_keywords"), max_items=40, max_len=32),
        "preferred_search_packs": _clean_str_list(raw.get("preferred_search_packs"), max_items=8, max_len=24) or ["multi"],
        "core_dimensions": _clean_str_list(raw.get("core_dimensions"), max_items=8, max_len=120),
        "red_team_focus": _clean_str_list(raw.get("red_team_focus"), max_items=8, max_len=140),
        "editorial_rubric": str(raw.get("editorial_rubric") or "").strip()[:400],
        "calc_focus": str(raw.get("calc_focus") or "").strip()[:260],
        "builtin": bool(builtin),
    }


def _load_dir(folder: str, *, builtin: bool) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    if not folder or not os.path.isdir(folder):
        return found
    for fn in sorted(os.listdir(folder)):
        if not fn.lower().endswith(".json"):
            continue
        fp = os.path.join(folder, fn)
        if not os.path.isfile(fp):
            continue
        try:
            with open(fp, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            prof = _normalize_profile(raw, builtin=builtin, fallback_id=os.path.splitext(fn)[0].lower())
            if prof:
                found[prof["id"]] = prof
        except Exception:
            continue
    return found


def list_profiles(profiles_dir: str | None = None, custom_dir: str | None = None) -> list[dict[str, Any]]:
    """Hot-load built-in and custom JSON profiles, returning a merged sorted list."""
    pdir = profiles_dir or _DEFAULT_PROFILES_DIR
    merged = _load_dir(pdir, builtin=True)
    if "default" not in merged:
        merged["default"] = dict(_FALLBACK_DEFAULT)
    if custom_dir:
        custom = _load_dir(custom_dir, builtin=False)
        for pid, prof in custom.items():
            if pid in merged and merged[pid].get("builtin"):
                prof["overrides_builtin"] = True
            merged[pid] = prof
    return sorted(merged.values(), key=lambda x: (0 if x["id"] == "default" else (1 if x.get("builtin") else 2), x["id"]))


def get_profile(profile_id: str, profiles_dir: str | None = None, custom_dir: str | None = None) -> dict[str, Any]:
    want = str(profile_id or "").strip().lower()
    all_p = list_profiles(profiles_dir=profiles_dir, custom_dir=custom_dir)
    for p in all_p:
        if p["id"] == want:
            return p
    for p in all_p:
        if p["id"] == "default":
            return p
    return dict(_FALLBACK_DEFAULT)


def match_profile(
    goal: str,
    profile_id: str = "",
    profiles_dir: str | None = None,
    custom_dir: str | None = None,
) -> dict[str, Any]:
    """Match the best profile for a research goal (explicit `profile_id` wins)."""
    all_p = list_profiles(profiles_dir=profiles_dir, custom_dir=custom_dir)
    by_id = {p["id"]: p for p in all_p}
    want = str(profile_id or "").strip().lower()
    if want and want in by_id:
        return by_id[want]
    g_low = str(goal or "").lower()
    if not g_low:
        return by_id.get("default") or dict(_FALLBACK_DEFAULT)
    best_prof = by_id.get("default") or dict(_FALLBACK_DEFAULT)
    best_score = 0
    for p in all_p:
        if p["id"] == "default":
            continue
        kws = p.get("match_keywords") or []
        score = sum(2 if len(k) >= 3 else 1 for k in kws if k.lower() in g_low)
        if score > best_score:
            best_score = score
            best_prof = p
    return best_prof


def save_custom_profile(custom_dir: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and save a custom profile JSON file (never overwrites built-in repo files)."""
    if not custom_dir:
        return {"ok": False, "error": "invalid_custom_dir", "detail": "未指定自定义模板目录"}
    raw_id = str((payload or {}).get("id") or "").strip().lower()
    if not _SAFE_ID_RE.match(raw_id):
        return {"ok": False, "error": "invalid_profile_id", "detail": "模板 ID 需为 2–49 位小写字母/数字/连字符/下划线，且以字母或数字开头"}
    prof = _normalize_profile(payload, builtin=False, fallback_id=raw_id)
    if not prof:
        return {"ok": False, "error": "invalid_profile", "detail": "模板内容不合法"}
    os.makedirs(custom_dir, exist_ok=True)
    fp = os.path.join(custom_dir, f"{prof['id']}.json")
    tmp = fp + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(prof, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, fp)
    return {"ok": True, "profile": prof}


def delete_custom_profile(custom_dir: str, profile_id: str, profiles_dir: str | None = None) -> dict[str, Any]:
    """Delete a user-defined custom profile JSON file (refuses to delete built-in profiles)."""
    pid = str(profile_id or "").strip().lower()
    if not _SAFE_ID_RE.match(pid):
        return {"ok": False, "error": "invalid_profile_id", "detail": "无效的模板 ID"}
    if not custom_dir:
        return {"ok": False, "error": "invalid_custom_dir", "detail": "未指定自定义模板目录"}
    fp = os.path.join(custom_dir, f"{pid}.json")
    if os.path.isfile(fp):
        os.remove(fp)
        return {"ok": True, "deleted": pid}
    builtins = _load_dir(profiles_dir or _DEFAULT_PROFILES_DIR, builtin=True)
    if pid in builtins:
        return {"ok": False, "error": "cannot_delete_builtin", "detail": "内置模板不可删除，可通过「复制并自定义」覆盖"}
    return {"ok": False, "error": "profile_not_found", "detail": f"未找到自定义模板：{pid}"}


def format_profile_guidance(profile: dict[str, Any] | None) -> str:
    """Format a concise Chinese guidance block for Stage 1 planning and editorial synthesis."""
    p = profile if isinstance(profile, dict) else _FALLBACK_DEFAULT
    dims = "、".join(p.get("core_dimensions") or [])
    rt = "；".join(p.get("red_team_focus") or [])
    packs = ", ".join(p.get("preferred_search_packs") or ["multi"])
    parts = [f"### 研究模板：{p.get('name') or p.get('id')}（{p.get('id')}）"]
    if dims:
        parts.append(f"- 必覆分析维度：{dims}")
    if rt:
        parts.append(f"- 审查证伪重点：{rt}")
    if p.get("calc_focus"):
        parts.append(f"- 定量算账重心：{p['calc_focus']}")
    if p.get("editorial_rubric"):
        parts.append(f"- 总编成稿标准：{p['editorial_rubric']}")
    parts.append(f"- 推荐优先检索包：{packs}")
    return "\n".join(parts)
