# -*- coding: utf-8 -*-
"""Durable RunManager (v0.53.0): separates Session (conversation_id) from Run (run_id) and Brain (brain_id).

Pure standard-library Python + WAL SQLite (`runs.db`).
Every user execution (chat turn, browser task, deep research) owns an immutable `run_id` row with:
- durable status lifecycle: running -> completed | stopped | failed | interrupted_by_restart
- non-ephemeral event log (`run_events`) so SSE reconnects and history inspection survive process restarts
- explicit `brain_id` link so multiple research topics in the same chat session never overwrite each other
- atomic per-session cancellation (`cancel_event`) replacing timestamp races.
"""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Any

EPHEMERAL_EVENTS = frozenset(("delta", "think_delta"))
FINAL_STATUSES = frozenset(("completed", "stopped", "failed", "interrupted_by_restart"))
MAX_MEM_EVENTS = 2500


def new_run_id() -> str:
    return "run_" + uuid.uuid4().hex[:14]


def _safe_json(obj: Any, limit: int = 32000) -> str:
    try:
        s = json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        s = json.dumps({"value": str(obj)[:1000]}, ensure_ascii=False)
    if len(s) > limit:
        s = json.dumps({"truncated": True, "preview": s[: min(limit - 120, 4000)]}, ensure_ascii=False)
    return s


class _ReplayHandle:
    """Read-only handle reconstructed from SQLite for historical / post-restart SSE replay."""

    def __init__(self, row: dict[str, Any], manager: "RunManager"):
        self._row = dict(row or {})
        self._mgr = manager
        self.run_id = str(self._row.get("run_id") or "")
        self.session_id = str(self._row.get("session_id") or "")
        self.cid = self.session_id
        self.client_id = str(self._row.get("client_id") or "")
        self.goal = str(self._row.get("goal") or "")
        self.mode = str(self._row.get("mode") or "chat")
        self.deep_research = bool(self._row.get("deep_research"))
        self.brain_id = str(self._row.get("brain_id") or "")
        self.status = str(self._row.get("status") or "completed")
        self.running = False
        self.started = float(self._row.get("started_at") or 0.0)
        self.finished_at = float(self._row.get("finished_at") or 0.0)
        self.step_count = int(self._row.get("step_count") or 0)
        self.last_seq = int(self._row.get("last_seq") or 0)
        self.seq = self.last_seq
        self.last_step_label = str(self._row.get("last_step_label") or "")
        self.last_step_tool = str(self._row.get("last_step_tool") or "")
        self.incomplete_reason = str(self._row.get("incomplete_reason") or "")
        self.cancel_event = threading.Event()
        self.events = []

    def cancel(self) -> None:
        self.cancel_event.set()

    def summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "conversation_id": self.session_id,
            "session_id": self.session_id,
            "brain_id": self.brain_id,
            "client_id": self.client_id,
            "goal": self.goal,
            "mode": self.mode,
            "deep_research": self.deep_research,
            "status": self.status,
            "running": False,
            "started": self.started,
            "finished_at": self.finished_at,
            "steps": self.step_count,
            "last_seq": self.last_seq,
            "last_step_label": self.last_step_label,
            "last_step_tool": self.last_step_tool,
            "incomplete_reason": self.incomplete_reason,
            "persisted": True,
        }

    def stream_to(self, sse, after_seq: int = 0) -> None:
        for ev_row in self._mgr.get_events(self.run_id, after_seq=int(after_seq or 0), limit=2000):
            if getattr(sse, "dead", False):
                return
            payload = dict(ev_row.get("payload") or {})
            payload["_seq"] = int(ev_row.get("seq") or 0)
            payload["_run_id"] = self.run_id
            sse(str(ev_row.get("event_type") or "step"), payload)


class RunHandle:
    """In-memory live execution handle backed by RunManager SQLite persistence."""

    def __init__(
        self,
        manager: "RunManager",
        run_id: str,
        session_id: str,
        client_id: str = "",
        goal: str = "",
        mode: str = "chat",
        deep_research: bool = False,
        brain_id: str = "",
        started: float | None = None,
    ):
        self._mgr = manager
        self.run_id = str(run_id)
        self.session_id = str(session_id or "")
        self.cid = self.session_id  # compatibility alias
        self.client_id = str(client_id or "")[:64]
        self.goal = str(goal or "")[:140]
        self.mode = str(mode or "chat")
        self.deep_research = bool(deep_research)
        self.brain_id = str(brain_id or "")
        self.status = "running"
        self.started = float(started if started is not None else time.time())
        self.finished_at = 0.0
        self.running = True
        self.step_count = 0
        self.last_step_label = ""
        self.last_step_tool = ""
        self.incomplete_reason = ""
        self.artifacts: list[dict[str, Any]] = []
        self.seq = 0
        self.events: list[tuple[int, str, dict[str, Any]]] = []
        self.cond = threading.Condition()
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def set_brain_id(self, brain_id: str) -> None:
        bid = str(brain_id or "").strip()
        with self.cond:
            self.brain_id = bid
        self._mgr._persist_brain_id(self.run_id, bid)

    def push(self, ev: str, data: Any = None) -> int:
        ev_name = str(ev)
        now = time.time()
        with self.cond:
            self.seq += 1
            sq = self.seq
            if isinstance(data, dict):
                payload = dict(data)
            else:
                payload = {"value": data}
            payload["_seq"] = sq
            payload["_run_id"] = self.run_id
            if ev_name == "step" and isinstance(data, dict):
                if data.get("label"):
                    self.last_step_label = str(data.get("label"))[:120]
                if data.get("tool"):
                    self.last_step_tool = str(data.get("tool"))[:40]
                if data.get("status") != "running" and data.get("seq") != "wait_lock":
                    self.step_count += 1
            elif ev_name == "artifact" and isinstance(data, dict) and data.get("id"):
                self.artifacts.append({
                    "id": str(data.get("id")),
                    "kind": str(data.get("kind") or "html"),
                    "title": str(data.get("title") or "")[:100],
                    "readonly_report": bool(data.get("readonly_report")),
                })
            elif ev_name == "research_brain" and isinstance(data, dict) and data.get("run_id"):
                if not self.brain_id:
                    self.brain_id = str(data.get("run_id"))
            self.events.append((sq, ev_name, payload))
            if len(self.events) > MAX_MEM_EVENTS:
                overflow = len(self.events) - MAX_MEM_EVENTS
                kept = []
                dropped = 0
                for item in self.events:
                    if dropped < overflow and item[1] in EPHEMERAL_EVENTS:
                        dropped += 1
                        continue
                    kept.append(item)
                if len(kept) > MAX_MEM_EVENTS:
                    del kept[:-MAX_MEM_EVENTS]
                self.events = kept
            snap_step = self.step_count
            snap_lbl = self.last_step_label
            snap_tool = self.last_step_tool
            snap_brain = self.brain_id
            snap_arts = list(self.artifacts) if ev_name == "artifact" else None
            self.cond.notify_all()
        if ev_name not in EPHEMERAL_EVENTS:
            self._mgr._persist_event(
                run_id=self.run_id,
                seq=sq,
                ev_name=ev_name,
                payload=payload,
                ts=now,
                step_count=snap_step,
                last_step_label=snap_lbl,
                last_step_tool=snap_tool,
                brain_id=snap_brain,
                artifacts=snap_arts,
            )
        return sq

    def finish(self, status: str = "completed", incomplete_reason: str = "") -> None:
        st = str(status or "completed").strip().lower()
        if st not in FINAL_STATUSES:
            st = "completed"
        now = time.time()
        reason = str(incomplete_reason or "")[:300]
        with self.cond:
            if not self.running:
                return
            self.running = False
            self.status = st
            self.finished_at = now
            if reason:
                self.incomplete_reason = reason
            snap = (self.seq, self.step_count, self.last_step_label, self.last_step_tool, self.brain_id, list(self.artifacts))
            self.cond.notify_all()
        self._mgr._persist_finish(
            run_id=self.run_id,
            status=st,
            finished_at=now,
            incomplete_reason=self.incomplete_reason,
            last_seq=snap[0],
            step_count=snap[1],
            last_step_label=snap[2],
            last_step_tool=snap[3],
            brain_id=snap[4],
            artifacts=snap[5],
        )

    def make_emitter(self):
        handle = self

        def _bus_emit(ev, data=None):
            handle.push(ev, data)

        _bus_emit.dead = False
        _bus_emit.run_id = handle.run_id
        return _bus_emit

    def summary(self) -> dict[str, Any]:
        with self.cond:
            return {
                "run_id": self.run_id,
                "conversation_id": self.session_id,
                "session_id": self.session_id,
                "brain_id": self.brain_id,
                "client_id": self.client_id,
                "goal": self.goal,
                "mode": self.mode,
                "deep_research": self.deep_research,
                "status": self.status,
                "running": self.running,
                "started": self.started,
                "finished_at": self.finished_at,
                "steps": self.step_count,
                "last_seq": self.seq,
                "last_step_label": self.last_step_label,
                "last_step_tool": self.last_step_tool,
                "incomplete_reason": self.incomplete_reason,
            }

    def stream_to(self, sse, after_seq: int = 0) -> None:
        cursor = int(after_seq or 0)
        while not getattr(sse, "dead", False):
            batch = []
            done_now = False
            with self.cond:
                for item in self.events:
                    if item[0] > cursor:
                        batch.append(item)
                if not batch:
                    if not self.running:
                        done_now = True
                    else:
                        self.cond.wait(timeout=1.0)
                        for item in self.events:
                            if item[0] > cursor:
                                batch.append(item)
                        if not batch and not self.running:
                            done_now = True
            for sq, ev_name, payload in batch:
                cursor = sq
                sse(ev_name, payload)
                if getattr(sse, "dead", False):
                    return
            if done_now:
                return


class RunManager:
    """Thread-safe durable run registry backed by SQLite WAL."""

    def __init__(self, db_path: str | None = None):
        self._lock = threading.RLock()
        self._db_lock = threading.RLock()
        self._db_path = db_path or ""
        self._conn: sqlite3.Connection | None = None
        self._conn_pid = 0
        self._by_run_id: dict[str, RunHandle] = {}
        self._by_session: dict[str, RunHandle] = {}
        if self._db_path:
            self._ensure_conn()

    @property
    def active_by_session(self) -> dict[str, RunHandle]:
        """Compatibility dict mapping session_id -> latest RunHandle."""
        return self._by_session

    def configure(self, db_path: str) -> None:
        with self._db_lock:
            if self._conn is not None:
                with contextlib.suppress(Exception):
                    self._conn.close()
            self._conn = None
            self._conn_pid = 0
            self._db_path = str(db_path or "")
            if self._db_path:
                self._ensure_conn()

    def _ensure_conn(self) -> sqlite3.Connection | None:
        if not self._db_path:
            return None
        pid = os.getpid()
        with self._db_lock:
            if self._conn is not None and self._conn_pid == pid:
                return self._conn
            os.makedirs(os.path.dirname(os.path.abspath(self._db_path)), exist_ok=True)
            c = sqlite3.connect(self._db_path, check_same_thread=False, timeout=10)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    client_id TEXT DEFAULT '',
                    mode TEXT DEFAULT 'chat',
                    deep_research INTEGER DEFAULT 0,
                    goal TEXT DEFAULT '',
                    brain_id TEXT DEFAULT '',
                    status TEXT DEFAULT 'running',
                    step_count INTEGER DEFAULT 0,
                    last_seq INTEGER DEFAULT 0,
                    last_step_label TEXT DEFAULT '',
                    last_step_tool TEXT DEFAULT '',
                    incomplete_reason TEXT DEFAULT '',
                    artifacts_json TEXT DEFAULT '[]',
                    started_at REAL,
                    updated_at REAL,
                    finished_at REAL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_runs_session ON runs(session_id, started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_runs_client ON runs(client_id, started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
                CREATE TABLE IF NOT EXISTS run_events (
                    run_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    ts REAL NOT NULL,
                    PRIMARY KEY (run_id, seq)
                );
                """
            )
            c.commit()
            self._conn = c
            self._conn_pid = pid
            return c

    def recover_on_startup(self) -> int:
        c = self._ensure_conn()
        if c is None:
            return 0
        now = time.time()
        with self._db_lock:
            cur = c.execute(
                "UPDATE runs SET status='interrupted_by_restart', finished_at=?, updated_at=?, "
                "incomplete_reason=CASE WHEN incomplete_reason='' THEN '服务重启中断了本轮' ELSE incomplete_reason END "
                "WHERE status IN ('running','queued')",
                (now, now),
            )
            c.commit()
            return int(cur.rowcount or 0)

    def _persist_create(self, h: RunHandle) -> None:
        c = self._ensure_conn()
        if c is None:
            return
        now = h.started
        with self._db_lock:
            c.execute(
                "INSERT OR REPLACE INTO runs "
                "(run_id, session_id, client_id, mode, deep_research, goal, brain_id, status, "
                "step_count, last_seq, last_step_label, last_step_tool, incomplete_reason, artifacts_json, "
                "started_at, updated_at, finished_at) "
                "VALUES (?,?,?,?,?,?,?,?,0,0,'','','','[]',?,?,0)",
                (
                    h.run_id, h.session_id, h.client_id, h.mode, 1 if h.deep_research else 0,
                    h.goal, h.brain_id, h.status, now, now,
                ),
            )
            c.commit()

    def _persist_brain_id(self, run_id: str, brain_id: str) -> None:
        c = self._ensure_conn()
        if c is None:
            return
        with self._db_lock:
            c.execute("UPDATE runs SET brain_id=?, updated_at=? WHERE run_id=?", (brain_id, time.time(), run_id))
            c.commit()

    def _persist_event(
        self,
        run_id: str,
        seq: int,
        ev_name: str,
        payload: dict[str, Any],
        ts: float,
        step_count: int,
        last_step_label: str,
        last_step_tool: str,
        brain_id: str,
        artifacts: list[dict[str, Any]] | None = None,
    ) -> None:
        c = self._ensure_conn()
        if c is None:
            return
        with self._db_lock:
            with contextlib.suppress(sqlite3.Error):
                c.execute(
                    "INSERT OR REPLACE INTO run_events (run_id, seq, event_type, payload_json, ts) VALUES (?,?,?,?,?)",
                    (run_id, seq, ev_name, _safe_json(payload), ts),
                )
                if artifacts is not None:
                    c.execute(
                        "UPDATE runs SET last_seq=?, step_count=?, last_step_label=?, last_step_tool=?, "
                        "brain_id=?, artifacts_json=?, updated_at=? WHERE run_id=?",
                        (seq, step_count, last_step_label, last_step_tool, brain_id, _safe_json(artifacts, 16000), ts, run_id),
                    )
                else:
                    c.execute(
                        "UPDATE runs SET last_seq=?, step_count=?, last_step_label=?, last_step_tool=?, "
                        "brain_id=?, updated_at=? WHERE run_id=?",
                        (seq, step_count, last_step_label, last_step_tool, brain_id, ts, run_id),
                    )
                c.commit()

    def _persist_finish(
        self,
        run_id: str,
        status: str,
        finished_at: float,
        incomplete_reason: str,
        last_seq: int,
        step_count: int,
        last_step_label: str,
        last_step_tool: str,
        brain_id: str,
        artifacts: list[dict[str, Any]],
    ) -> None:
        c = self._ensure_conn()
        if c is None:
            return
        with self._db_lock:
            with contextlib.suppress(sqlite3.Error):
                c.execute(
                    "UPDATE runs SET status=?, finished_at=?, updated_at=?, incomplete_reason=?, "
                    "last_seq=?, step_count=?, last_step_label=?, last_step_tool=?, brain_id=?, artifacts_json=? "
                    "WHERE run_id=?",
                    (
                        status, finished_at, finished_at, incomplete_reason,
                        last_seq, step_count, last_step_label, last_step_tool, brain_id,
                        _safe_json(artifacts, 16000), run_id,
                    ),
                )
                c.commit()

    def _prune_locked(self, now: float | None = None) -> None:
        now_t = float(now or time.time())
        done_ids = [rid for rid, h in self._by_run_id.items() if not h.running and (now_t - h.finished_at) > 3600]
        for rid in done_ids:
            h = self._by_run_id.pop(rid, None)
            if h and self._by_session.get(h.session_id) is h:
                self._by_session.pop(h.session_id, None)
        if len(self._by_run_id) > 80:
            done_sorted = sorted(
                ((h.finished_at, rid) for rid, h in self._by_run_id.items() if not h.running)
            )
            for _, rid in done_sorted[: max(0, len(self._by_run_id) - 60)]:
                h = self._by_run_id.pop(rid, None)
                if h and self._by_session.get(h.session_id) is h:
                    self._by_session.pop(h.session_id, None)

    def create_run(
        self,
        session_id: str,
        client_id: str = "",
        goal: str = "",
        mode: str = "chat",
        deep_research: bool = False,
        brain_id: str = "",
        min_started_floor: float = 0.0,
    ) -> tuple[RunHandle, RunHandle | None]:
        sid = str(session_id or "").strip() or uuid.uuid4().hex
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            old = self._by_session.get(sid)
            old_running = old if (old is not None and old.running) else None
            floor_st = float(min_started_floor or 0.0)
            if old_running is not None:
                old_running.cancel()
                floor_st = max(floor_st, old_running.started)
            started = now if now > floor_st else (floor_st + 1e-4)
            handle = RunHandle(
                manager=self,
                run_id=new_run_id(),
                session_id=sid,
                client_id=client_id,
                goal=goal,
                mode=mode,
                deep_research=deep_research,
                brain_id=brain_id,
                started=started,
            )
            self._by_run_id[handle.run_id] = handle
            self._by_session[sid] = handle
        self._persist_create(handle)
        return handle, old_running

    def _row_to_summary(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        d = dict(row)
        try:
            arts = json.loads(d.pop("artifacts_json") or "[]")
        except Exception:
            arts = []
        d["conversation_id"] = d.get("session_id") or ""
        d["deep_research"] = bool(d.get("deep_research"))
        d["running"] = str(d.get("status") or "") == "running"
        d["started"] = float(d.get("started_at") or 0.0)
        d["steps"] = int(d.get("step_count") or 0)
        d["artifacts"] = arts
        return d

    def get_run(self, run_id: str) -> RunHandle | _ReplayHandle | None:
        rid = str(run_id or "").strip()
        if not rid:
            return None
        with self._lock:
            h = self._by_run_id.get(rid)
            if h is not None:
                return h
        c = self._ensure_conn()
        if c is None:
            return None
        with self._db_lock:
            r = c.execute("SELECT * FROM runs WHERE run_id=?", (rid,)).fetchone()
        return _ReplayHandle(dict(r), self) if r is not None else None

    def get_session_run(self, session_id: str) -> RunHandle | _ReplayHandle | None:
        sid = str(session_id or "").strip()
        if not sid:
            return None
        with self._lock:
            h = self._by_session.get(sid)
            if h is not None:
                return h
        c = self._ensure_conn()
        if c is None:
            return None
        with self._db_lock:
            r = c.execute("SELECT * FROM runs WHERE session_id=? ORDER BY started_at DESC LIMIT 1", (sid,)).fetchone()
        return _ReplayHandle(dict(r), self) if r is not None else None

    def resolve(self, run_id: str = "", session_id: str = "") -> RunHandle | _ReplayHandle | None:
        if run_id:
            h = self.get_run(run_id)
            if h is not None:
                return h
        if session_id:
            return self.get_session_run(session_id)
        return None

    def cancel_run(self, run_id: str) -> RunHandle | None:
        rid = str(run_id or "").strip()
        if not rid:
            return None
        with self._lock:
            h = self._by_run_id.get(rid)
            if h is not None:
                h.cancel()
                return h
        return None

    def cancel_session(self, session_id: str) -> list[RunHandle]:
        sid = str(session_id or "").strip()
        if not sid:
            return []
        hit: list[RunHandle] = []
        with self._lock:
            for h in self._by_run_id.values():
                if h.session_id == sid and h.running:
                    h.cancel()
                    hit.append(h)
        return hit

    def get_latest_brain_id(self, session_id: str) -> str:
        sid = str(session_id or "").strip()
        if not sid:
            return ""
        with self._lock:
            h = self._by_session.get(sid)
            if h is not None and h.brain_id:
                return h.brain_id
            candidates = [x for x in self._by_run_id.values() if x.session_id == sid and x.brain_id]
            if candidates:
                candidates.sort(key=lambda x: -x.started)
                return candidates[0].brain_id
        c = self._ensure_conn()
        if c is None:
            return ""
        with self._db_lock:
            r = c.execute(
                "SELECT brain_id FROM runs WHERE session_id=? AND brain_id != '' ORDER BY started_at DESC LIMIT 1",
                (sid,),
            ).fetchone()
        return str(r["brain_id"]) if r else ""

    def list_active(self, client_id: str = "", recent_sec: float = 600.0) -> list[dict[str, Any]]:
        cli_f = str(client_id or "").strip()
        now_t = time.time()
        with self._lock:
            self._prune_locked(now_t)
            rows = [
                h.summary()
                for h in self._by_run_id.values()
                if (not cli_f or h.client_id == cli_f) and (h.running or (now_t - h.finished_at) <= recent_sec)
            ]
        rows.sort(key=lambda r: (0 if r["running"] else 1, -float(r["started"] or 0)))
        return rows

    def list_history(self, session_id: str = "", client_id: str = "", limit: int = 30) -> list[dict[str, Any]]:
        c = self._ensure_conn()
        if c is None:
            return self.list_active(client_id=client_id, recent_sec=86400)
        lim = max(1, min(int(limit or 30), 200))
        clauses = []
        params: list[Any] = []
        if session_id:
            clauses.append("session_id=?")
            params.append(str(session_id).strip())
        if client_id:
            clauses.append("client_id=?")
            params.append(str(client_id).strip())
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(lim)
        with self._db_lock:
            rows = c.execute(
                f"SELECT * FROM runs {where} ORDER BY started_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._row_to_summary(r) for r in rows]

    def get_events(self, run_id: str, after_seq: int = 0, limit: int = 500) -> list[dict[str, Any]]:
        rid = str(run_id or "").strip()
        if not rid:
            return []
        c = self._ensure_conn()
        if c is None:
            return []
        lim = max(1, min(int(limit or 500), 2500))
        with self._db_lock:
            rows = c.execute(
                "SELECT seq, event_type, payload_json, ts FROM run_events "
                "WHERE run_id=? AND seq>? ORDER BY seq ASC LIMIT ?",
                (rid, int(after_seq or 0), lim),
            ).fetchall()
        out = []
        for r in rows:
            try:
                pl = json.loads(r["payload_json"] or "{}")
            except Exception:
                pl = {}
            out.append({
                "seq": int(r["seq"]),
                "event_type": str(r["event_type"]),
                "payload": pl,
                "ts": float(r["ts"]),
            })
        return out
