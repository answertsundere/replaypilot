# -*- coding: utf-8 -*-
"""Dual-track concurrent research coordinator & cross-site pipelined browser scout (v0.59.0).

Responsibilities:
  1. Group consecutive safe read-only tool calls (web_search, web_fetch, web_fetch_batch,
     research_python_run) into parallel batches and execute them concurrently while
     propagating thread-local run context.
  2. Maintain a single background BrowserScout daemon thread that drains browser-required
     URLs across distinct hosts with per-host anti-bot cooldowns and 2-tab pipelined
     preloading (`pipeline_read`), falling back cleanly to `open` + `read_text` on older
     extensions.
  3. Arbitrate browser ownership cleanly so foreground LLM `browser_*` tools always have
     immediate priority over background scouting.
  4. Emit compact 3-lane telemetry (`api` / `browser` / `analysis`) to both sidepanel SSE
     and the Cognitive Instrument stage page.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import copy
import datetime as dt
import json
import re
import threading
import time
import urllib.parse
from typing import Any, Callable

PARALLEL_READ_TOOLS = frozenset({
    "web_search",
    "web_fetch",
    "web_fetch_batch",
    "research_calc",
})

STRICT_COOLDOWN_HOSTS = frozenset({
    "zhihu.com",
    "xiaohongshu.com",
    "x.com",
    "twitter.com",
    "weibo.com",
    "taobao.com",
    "tmall.com",
    "mp.weixin.qq.com",
    "reddit.com",
    "linkedin.com",
})

_QUEUE_CAP = 18
_HARVEST_CAP = 24
_DEFAULT_COOLDOWN_SEC = 4.0
_STRICT_COOLDOWN_SEC = 8.0
_MIN_EMIT_INTERVAL = 0.25


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _host_of(url: str) -> str:
    try:
        h = str(urllib.parse.urlparse(str(url or "")).hostname or "").lower().strip()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


def _norm_url(url: str) -> str:
    u = str(url or "").strip()
    if not u:
        return ""
    try:
        p = urllib.parse.urlparse(u)
        if p.scheme not in ("http", "https") or not p.netloc:
            return ""
        path = re.sub(r"/+$", "", p.path or "/") or "/"
        return f"{p.scheme.lower()}://{p.netloc.lower()}{path}" + (f"?{p.query}" if p.query else "")
    except Exception:
        return u.split("#", 1)[0].rstrip("/")


def _is_strict_host(host: str) -> bool:
    h = (host or "").lower().strip()
    if not h:
        return False
    return any(h == s or h.endswith("." + s) for s in STRICT_COOLDOWN_HOSTS)


def _host_cooldown_sec(host: str) -> float:
    return _STRICT_COOLDOWN_SEC if _is_strict_host(host) else _DEFAULT_COOLDOWN_SEC


def plan_call_batches(
    calls: list[dict[str, Any]],
    safe_names: frozenset[str] | set[str] = PARALLEL_READ_TOOLS,
) -> list[tuple[bool, list[tuple[int, dict[str, Any]]]]]:
    """Group consecutive safe read-only calls into parallel batches while preserving order."""
    out: list[tuple[bool, list[tuple[int, dict[str, Any]]]]] = []
    cur: list[tuple[int, dict[str, Any]]] = []

    def _flush() -> None:
        if not cur:
            return
        if len(cur) >= 2:
            out.append((True, list(cur)))
        else:
            out.append((False, list(cur)))
        cur.clear()

    for idx, tc in enumerate(calls or []):
        fn = (tc or {}).get("function") or {}
        name = str(fn.get("name") or "")
        if name in safe_names:
            cur.append((idx, tc))
        else:
            _flush()
            out.append((False, [(idx, tc)]))
    _flush()
    return out


def snapshot_thread_local(tl: Any, attrs: tuple[str, ...] = (
    "brain_id", "emit", "mode", "plan", "swarm", "client_id",
    "rsv_active", "rsv_strict", "rsv_deadline", "rsv_total", "step_count",
)) -> dict[str, Any]:
    snap: dict[str, Any] = {}
    for k in attrs:
        if hasattr(tl, k):
            snap[k] = getattr(tl, k)
    return snap


def run_parallel_batch(
    items: list[tuple[int, dict[str, Any]]],
    runner_fn: Callable[[int, dict[str, Any]], Any],
    max_workers: int = 4,
    tl: Any = None,
    tl_attrs: tuple[str, ...] = (
        "brain_id", "emit", "mode", "plan", "swarm", "client_id",
        "rsv_active", "rsv_strict", "rsv_deadline", "rsv_total", "step_count",
    ),
) -> list[tuple[int, Any]]:
    """Run [(tc_idx, tc), ...] concurrently with thread-local context propagation, sorted by tc_idx."""
    if not items:
        return []
    base_tl = snapshot_thread_local(tl, tl_attrs) if tl is not None else {}

    def _wrapped(pair: tuple[int, dict[str, Any]]) -> tuple[int, Any]:
        tc_idx, tc = pair
        if tl is not None and base_tl:
            for k, v in base_tl.items():
                try:
                    setattr(tl, k, v)
                except Exception:
                    pass
        try:
            return tc_idx, runner_fn(tc_idx, tc)
        finally:
            if tl is not None and base_tl:
                for k in base_tl:
                    try:
                        delattr(tl, k)
                    except Exception:
                        pass

    workers = max(1, min(int(max_workers or 4), len(items)))
    results: list[tuple[int, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_wrapped, pair) for pair in items]
        for fut in futs:
            results.append(fut.result())
    results.sort(key=lambda x: x[0])
    return results


def _parse_json_obj(raw: str) -> dict[str, Any] | None:
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.S | re.I)
    if m:
        s = m.group(1)
    else:
        i = s.find("{")
        j = s.rfind("}")
        if i != -1 and j > i:
            s = s[i:j + 1]
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


class ResearchSwarmCoordinator:
    """Per-run coordinator uniting parallel API calls, BrowserScout, and 3-lane telemetry."""

    def __init__(
        self,
        *,
        brain: dict[str, Any],
        genome: dict[str, Any],
        research_dir: str,
        client_id: str,
        conv_key: str,
        emit: Callable[[str, dict[str, Any]], Any] | None,
        relay_fn: Callable[..., dict[str, Any]],
        research_engine_mod: Any,
        fast_llm_fn: Callable[[list[dict[str, str]]], dict[str, Any]] | None = None,
        stop_check: Callable[[], bool] | None = None,
    ) -> None:
        self.brain = brain
        self.genome = genome
        self.research_dir = research_dir
        self.client_id = str(client_id or "").strip()
        self.conv_key = str(conv_key or "").strip()
        self.emit = emit
        self.relay_fn = relay_fn
        self.re = research_engine_mod
        self.fast_llm_fn = fast_llm_fn
        self._ext_stop_check = stop_check

        self._lock = threading.RLock()
        self.browser_lock = threading.Lock()
        self._main_wants_browser = threading.Event()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

        self._browser_queue: list[dict[str, Any]] = []
        self._seen_urls: set[str] = set()
        self._host_last_at: dict[str, float] = {}
        self._last_host: str = ""
        self._harvest: list[dict[str, Any]] = []
        self._last_emit_at: float = 0.0
        self._scout_fallback_legacy: bool = False

        self._lanes: dict[str, Any] = {
            "api": {
                "status": "idle",
                "active_workers": 0,
                "completed": 0,
                "label": "待命",
            },
            "browser": {
                "status": "idle",
                "queue_len": 0,
                "completed": 0,
                "active_host": "",
                "active_url": "",
                "preloading_url": "",
                "tab_id": 0,
                "label": "空闲 · 可自由使用",
            },
            "analysis": {
                "status": "idle",
                "active_kind": "",
                "completed": 0,
                "label": "待命",
            },
            "updated_at": _now_iso(),
        }

    def _stopped(self) -> bool:
        if self._stop.is_set():
            return True
        if self._ext_stop_check is not None:
            try:
                if bool(self._ext_stop_check()):
                    return True
            except Exception:
                pass
        return False

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._sync_brain_lanes_locked()
            if self.client_id:
                self._thread = threading.Thread(
                    target=self._browser_scout_loop,
                    daemon=True,
                    name=f"bp-scout-{self.conv_key[:8] or 'run'}",
                )
                self._thread.start()
        self.emit_lanes(force=True)

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
        th = self._thread
        if th is not None and th.is_alive() and th is not threading.current_thread():
            try:
                th.join(timeout=timeout)
            except Exception:
                pass
        with self._lock:
            self._lanes["api"]["status"] = "idle"
            self._lanes["api"]["active_workers"] = 0
            self._lanes["api"]["label"] = "已结束"
            self._lanes["browser"]["status"] = "idle"
            self._lanes["browser"]["active_host"] = ""
            self._lanes["browser"]["active_url"] = ""
            self._lanes["browser"]["preloading_url"] = ""
            self._lanes["browser"]["label"] = "空闲 · 可自由使用"
            self._lanes["analysis"]["status"] = "idle"
            self._lanes["analysis"]["active_kind"] = ""
            self._lanes["analysis"]["label"] = "已结束"
            self._sync_brain_lanes_locked()
        self.emit_lanes(force=True)

    def _sync_brain_lanes_locked(self) -> dict[str, Any]:
        self._lanes["updated_at"] = _now_iso()
        snap = copy.deepcopy(self._lanes)
        if isinstance(self.brain, dict):
            self.brain["lanes_state"] = snap
        return snap

    def status_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._sync_brain_lanes_locked()

    def emit_lanes(self, force: bool = False) -> None:
        if not self.emit:
            return
        now = time.time()
        with self._lock:
            if not force and (now - self._last_emit_at) < _MIN_EMIT_INTERVAL:
                return
            self._last_emit_at = now
            snap = self._sync_brain_lanes_locked()
        try:
            self.emit("research_lanes", snap)
        except Exception:
            pass

    def _emit_brain(self) -> None:
        if not self.emit or not isinstance(self.brain, dict):
            return
        try:
            self.emit("research_brain", self.re.brain_ui_payload(self.brain, self.genome))
        except Exception:
            pass

    def _save_brain(self) -> None:
        if not isinstance(self.brain, dict) or not self.research_dir:
            return
        try:
            self.re.save_brain(self.research_dir, self.brain)
        except Exception:
            pass

    def mark_api_start(self, workers: int, label: str) -> None:
        with self._lock:
            self._lanes["api"]["status"] = "running"
            self._lanes["api"]["active_workers"] = max(1, int(workers or 1))
            self._lanes["api"]["label"] = str(label or "并发检索中")[:48]
        self.emit_lanes(force=True)

    def mark_api_done(self, completed_delta: int = 1) -> None:
        with self._lock:
            self._lanes["api"]["completed"] = int(self._lanes["api"].get("completed") or 0) + max(0, int(completed_delta))
            self._lanes["api"]["active_workers"] = 0
            self._lanes["api"]["status"] = "idle"
            self._lanes["api"]["label"] = "待命"
        self.emit_lanes(force=True)

    def mark_analysis_start(self, kind: str, label: str) -> None:
        with self._lock:
            self._lanes["analysis"]["status"] = "running"
            self._lanes["analysis"]["active_kind"] = str(kind or "analysis")[:24]
            self._lanes["analysis"]["label"] = str(label or "分析计算中")[:48]
        self.emit_lanes(force=True)

    def mark_analysis_done(self, completed_delta: int = 1) -> None:
        with self._lock:
            self._lanes["analysis"]["completed"] = int(self._lanes["analysis"].get("completed") or 0) + max(0, int(completed_delta))
            self._lanes["analysis"]["status"] = "idle"
            self._lanes["analysis"]["active_kind"] = ""
            self._lanes["analysis"]["label"] = "待命"
        self.emit_lanes(force=True)

    @contextlib.contextmanager
    def acquire_main_browser(self, label: str, host: str = "", url: str = ""):
        """Give foreground LLM `browser_*` calls immediate priority over background BrowserScout."""
        self._main_wants_browser.set()
        acquired = False
        try:
            self.browser_lock.acquire()
            acquired = True
            h = (host or _host_of(url))[:40]
            with self._lock:
                self._lanes["browser"]["status"] = "acting"
                self._lanes["browser"]["active_host"] = h
                self._lanes["browser"]["active_url"] = str(url or "")[:240]
                self._lanes["browser"]["label"] = str(label or (f"主线程操控 · {h}" if h else "主线程操控浏览器"))[:56]
            self.emit_lanes(force=True)
            yield
        finally:
            if acquired:
                try:
                    self.browser_lock.release()
                except Exception:
                    pass
            self._main_wants_browser.clear()
            with self._lock:
                qlen = len(self._browser_queue)
                self._lanes["browser"]["status"] = "idle"
                self._lanes["browser"]["queue_len"] = qlen
                self._lanes["browser"]["active_host"] = ""
                self._lanes["browser"]["active_url"] = ""
                self._lanes["browser"]["label"] = "空闲 · 可自由使用" if qlen == 0 else f"空闲 · 后台排队 {qlen} 页"
            self.emit_lanes(force=True)
            self._wake.set()

    def enqueue_browser_urls(self, urls: list[str], source: str = "web_fetch_batch") -> int:
        if not self.client_id or self._stopped():
            return 0
        fetched_set = {str(x).strip() for x in ((self.brain or {}).get("fetched_urls") or [])}
        added = 0
        with self._lock:
            for raw in (urls or []):
                if len(self._browser_queue) >= _QUEUE_CAP:
                    break
                nu = _norm_url(raw)
                if not nu or nu in self._seen_urls or nu in fetched_set or str(raw or "").strip() in fetched_set:
                    continue
                if self.re.is_unreachable_host(self.brain, nu):
                    continue
                h = _host_of(nu)
                if not h:
                    continue
                self._seen_urls.add(nu)
                self._browser_queue.append({
                    "url": str(raw).strip(),
                    "norm_url": nu,
                    "host": h,
                    "source": str(source or "queue")[:32],
                    "enqueued_at": time.time(),
                })
                added += 1
            self._lanes["browser"]["queue_len"] = len(self._browser_queue)
            if self._lanes["browser"]["status"] == "idle" and self._browser_queue:
                self._lanes["browser"]["label"] = f"排队采集 {len(self._browser_queue)} 页"
        if added > 0:
            self.emit_lanes(force=False)
            self._wake.set()
        return added

    def enqueue_from_search_result(
        self,
        search_result: Any,
        genome: dict[str, Any] | None = None,
        brain: dict[str, Any] | None = None,
        max_add: int = 3,
    ) -> int:
        if not isinstance(search_result, dict):
            return 0
        g = genome or self.genome
        b = brain or self.brain
        items = search_result.get("results") or search_result.get("items") or []
        if not isinstance(items, list):
            return 0
        picks: list[str] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            u = str(it.get("url") or it.get("link") or "").strip()
            if not u.startswith(("http://", "https://")):
                continue
            h = _host_of(u)
            if h and self.re._is_browser_first_host(h, g, b):
                picks.append(u)
                if len(picks) >= max(1, int(max_add or 3)):
                    break
        return self.enqueue_browser_urls(picks, source="web_search") if picks else 0

    def pop_harvest_brief(self, max_items: int = 5) -> str:
        with self._lock:
            if not self._harvest:
                return ""
            take = self._harvest[:max(1, int(max_items or 5))]
            del self._harvest[:len(take)]
        lines = [f"[🌐 浏览器专员后台已完成 {len(take)} 页实读并解锁 T1 验真，无需重复打开]"]
        for it in take:
            ev_s = f"（已自动提炼 {', '.join(it['distilled_ev_ids'])}）" if it.get("distilled_ev_ids") else ""
            lines.append(
                f"- [{it['host']}] {it['title'][:64]} | {it['chars']}字{ev_s} | {it['url']}\n"
                f"  摘要：{it['snippet'][:200]}"
            )
        return "\n".join(lines)

    def _pick_next_item(self) -> tuple[dict[str, Any] | None, str, float]:
        """Select a ready item preferring a host different from `_last_host`, plus a cross-site preload URL."""
        now = time.time()
        with self._lock:
            if not self._browser_queue:
                return None, "", 0.0
            ready_indices: list[int] = []
            min_wait = 999.0
            for i, it in enumerate(self._browser_queue):
                h = it["host"]
                last_t = self._host_last_at.get(h, 0.0)
                cd = _host_cooldown_sec(h)
                rem = cd - (now - last_t)
                if rem <= 0:
                    ready_indices.append(i)
                else:
                    min_wait = min(min_wait, rem)
            if not ready_indices:
                return None, "", max(0.15, min(1.0, min_wait))
            chosen_idx = next(
                (i for i in ready_indices if self._browser_queue[i]["host"] != self._last_host),
                ready_indices[0],
            )
            chosen = self._browser_queue.pop(chosen_idx)
            # Peek next item on a DIFFERENT host that is not in cooldown for 2-tab pipelined preloading
            next_url = ""
            for cand in self._browser_queue:
                if cand["host"] == chosen["host"]:
                    continue
                if (now - self._host_last_at.get(cand["host"], 0.0)) >= _host_cooldown_sec(cand["host"]):
                    next_url = cand["url"]
                    break
            self._lanes["browser"]["queue_len"] = len(self._browser_queue)
            return chosen, next_url, 0.0

    def _try_distill_evidence(self, url: str, host: str, title: str, text: str) -> list[str]:
        if self.fast_llm_fn is None or len(text) < 400 or self._stopped():
            return []
        goal_head = str((self.brain or {}).get("goal") or "")[:360]
        prompt = (
            "你是深度调研证据提炼员。请从下方刚读取的网页正文中提炼 1~2 条最关键、可核查、含具体数字/政策/案例/结论的一手事实。\n"
            f"调研目标：{goal_head}\n"
            f"来源：{title[:80]} ({url})\n"
            "仅输出 JSON 对象：{\"items\":[{\"claim\":\"40-160字精确事实与数字\",\"tier\":\"T1\",\"quote\":\"原文关键句\"}]}。"
            "若正文是登录墙/无实质信息，输出 {\"items\":[]}。\n\n"
            f"正文片段：\n{text[:3200]}"
        )
        try:
            resp = self.fast_llm_fn([{"role": "user", "content": prompt}])
            raw = str(((resp or {}).get("message") or {}).get("content") or "")
            parsed = _parse_json_obj(raw)
            items = (parsed or {}).get("items") or []
        except Exception:
            return []
        added_ids: list[str] = []
        for it in items[:2]:
            if not isinstance(it, dict):
                continue
            claim = str(it.get("claim") or "").strip()
            if len(claim) < 20:
                continue
            try:
                res = self.re.apply_brain_action(
                    self.brain,
                    "add_evidence",
                    {
                        "url": url,
                        "title": title[:90] or host,
                        "tier": "T1",
                        "claim": claim[:320],
                        "quote": str(it.get("quote") or "")[:200],
                    },
                    genome=self.genome,
                )
                eid = str((res or {}).get("id") or "")
                if eid:
                    added_ids.append(eid)
            except Exception:
                continue
        return added_ids

    def _run_scout_read(self, url: str, next_url: str, host: str) -> dict[str, Any]:
        sc = lambda: self._stopped() or self._main_wants_browser.is_set()
        if not self._scout_fallback_legacy:
            job = {
                "kind": "browser",
                "request": {
                    "op": "pipeline_read",
                    "url": url,
                    "next_url": next_url,
                    "max_chars": 14000,
                    "background": True,
                },
            }
            rr = self.relay_fn(self.client_id, job, None, f"后台采集 {host}", conv_key=self.conv_key, stop_check=sc)
            err_l = (str((rr or {}).get("error") or "") + " " + str((rr or {}).get("message") or "")).lower()
            if isinstance(rr, dict) and not rr.get("ok") and "unknown op" in err_l:
                self._scout_fallback_legacy = True
            else:
                return rr if isinstance(rr, dict) else {"ok": False, "error": "empty_relay_response"}

        # Graceful fallback for pre-v0.59.0 extensions
        open_job = {"kind": "browser", "request": {"op": "open", "action": "goto", "url": url, "active": False, "reuse": True}}
        ro = self.relay_fn(self.client_id, open_job, None, f"后台打开 {host}", conv_key=self.conv_key, stop_check=sc)
        if not isinstance(ro, dict) or not ro.get("ok"):
            return ro if isinstance(ro, dict) else {"ok": False, "error": "open_failed"}
        tid = ro.get("tab_id") or ((ro.get("tab") or {}).get("id") if isinstance(ro.get("tab"), dict) else None)
        read_job = {"kind": "browser", "request": {"op": "read_text", "tab_id": tid, "max_chars": 14000, "offset": 0}}
        return self.relay_fn(self.client_id, read_job, None, f"后台精读 {host}", conv_key=self.conv_key, stop_check=sc)

    def _browser_scout_loop(self) -> None:
        while not self._stopped():
            if self._main_wants_browser.is_set():
                time.sleep(0.15)
                continue
            item, next_url, wait_sec = self._pick_next_item()
            if item is None:
                if wait_sec > 0:
                    self._wake.wait(timeout=wait_sec)
                    self._wake.clear()
                else:
                    self._wake.wait(timeout=0.8)
                    self._wake.clear()
                continue
            url = item["url"]
            host = item["host"]
            if self._main_wants_browser.is_set() or not self.browser_lock.acquire(blocking=False):
                # Requeue cleanly at front so foreground main browser call is never blocked
                with self._lock:
                    self._browser_queue.insert(0, item)
                    self._lanes["browser"]["queue_len"] = len(self._browser_queue)
                time.sleep(0.2)
                continue
            t0 = time.time()
            try:
                with self._lock:
                    self._lanes["browser"]["status"] = "acting"
                    self._lanes["browser"]["active_host"] = host
                    self._lanes["browser"]["active_url"] = url[:240]
                    self._lanes["browser"]["preloading_url"] = next_url[:240]
                    self._lanes["browser"]["label"] = f"后台采集 · {host}" + ("（双页预载）" if next_url else "")
                self.emit_lanes(force=True)

                rr = self._run_scout_read(url, next_url, host)
                ms = int((time.time() - t0) * 1000)
                with self._lock:
                    self._host_last_at[host] = time.time()
                    self._last_host = host
                txt = str((rr or {}).get("text") or "").strip()
                ok = bool((rr or {}).get("ok")) and len(txt) >= 180
                landed = str((rr or {}).get("landed_url") or (rr or {}).get("url") or "")
                title = str((rr or {}).get("title") or host)[:90]
                if (rr or {}).get("tab_id"):
                    with self._lock:
                        self._lanes["browser"]["tab_id"] = int((rr or {}).get("tab_id") or 0)
                if ok:
                    try:
                        self.re.record_fetched_url(self.brain, url)
                        if landed:
                            self.re.record_fetched_url(self.brain, landed)
                        self.re.record_fetch_outcome(self.brain, url, True, "", ms)
                    except Exception:
                        pass
                    ev_ids = self._try_distill_evidence(landed or url, host, title, txt)
                    snippet = re.sub(r"\s+", " ", txt)[:220]
                    with self._lock:
                        self._harvest.append({
                            "url": landed or url,
                            "host": host,
                            "title": title,
                            "chars": len(txt),
                            "snippet": snippet,
                            "distilled_ev_ids": ev_ids,
                            "at": _now_iso(),
                        })
                        if len(self._harvest) > _HARVEST_CAP:
                            del self._harvest[:-_HARVEST_CAP]
                        self._lanes["browser"]["completed"] = int(self._lanes["browser"].get("completed") or 0) + 1
                    self._save_brain()
                    self._emit_brain()
                else:
                    err_s = str((rr or {}).get("error") or "") + " " + str((rr or {}).get("message") or "")
                    try:
                        self.re.record_unreachable_host(self.brain, url, err_s)
                    except Exception:
                        pass
            except Exception:
                pass
            finally:
                try:
                    self.browser_lock.release()
                except Exception:
                    pass
                with self._lock:
                    qlen = len(self._browser_queue)
                    self._lanes["browser"]["status"] = "idle"
                    self._lanes["browser"]["queue_len"] = qlen
                    self._lanes["browser"]["active_host"] = ""
                    self._lanes["browser"]["active_url"] = ""
                    self._lanes["browser"]["preloading_url"] = ""
                    self._lanes["browser"]["label"] = "空闲 · 可自由使用" if qlen == 0 else f"空闲 · 后台排队 {qlen} 页"
                self.emit_lanes(force=True)
