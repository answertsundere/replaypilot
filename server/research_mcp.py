# -*- coding: utf-8 -*-
"""Standard MCP Server (JSON-RPC 2.0 over stdio, protocol 2024-11-05).

Exposes multi-source research search (16 sources), smart readers (V2EX/Bilibili/YouTube),
historical deep-research reports, declarative profiles, and sentinel radar checks to
any MCP-capable host (Claude Code, Cursor, Windsurf, OpenClaw, etc.).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import research_engine  # noqa: E402
import research_library  # noqa: E402
import research_profiles  # noqa: E402
import research_radar  # noqa: E402
import web_tools  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "browserpilot-research-mcp", "version": "0.58.0"}

TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "research_search",
        "description": "Multi-source web/community/video/academic/finance search across 16 free connectors (bing, duckduckgo, baidu, bing_news, google_news, hn, github, sec, eastmoney, crossref, pubmed, arxiv, wiki, bilibili, v2ex, agent_reach) and 7 concurrent packs (multi, news, academic, finance, tech, cn, social).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query keywords."},
                "engine": {"type": "string", "description": "Engine or pack name. Default: multi.", "default": "multi"},
                "max_results": {"type": "integer", "description": "Max items (1-20).", "default": 8},
            },
            "required": ["query"],
        },
    },
    {
        "name": "research_read",
        "description": "Read a webpage or extract structured content from V2EX threads (with replies), Bilibili videos (metadata + top comments), or YouTube videos (metadata + captions).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "HTTP/HTTPS URL to read."},
                "max_chars": {"type": "integer", "default": 16000},
                "offset": {"type": "integer", "default": 0},
            },
            "required": ["url"],
        },
    },
    {
        "name": "research_list_reports",
        "description": "List historical deep-research runs with quality score, evidence counts, and compiled versions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "research_get_report",
        "description": "Get distilled BLUF verdict, canonical facts, playbook phases, moat stress tests, and early-warning redlines for a historical run_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "description": "Research run ID."},
            },
            "required": ["run_id"],
        },
    },
    {
        "name": "research_list_profiles",
        "description": "List all built-in and custom declarative JSON research profiles.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "research_radar_check",
        "description": "List sentinel radar monitors or execute an incremental check on a specific monitor_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "monitor_id": {"type": "string", "description": "Optional monitor ID to check immediately; omit to list all monitors."},
            },
        },
    },
]


class ResearchMcpServer:
    def __init__(self, research_dir: str, artifact_dir: str, profiles_dir: str | None = None):
        self.research_dir = research_dir
        self.artifact_dir = artifact_dir
        self.profiles_dir = profiles_dir or research_profiles.default_profiles_dir()
        self.custom_profiles_dir = os.path.join(research_dir, "custom_profiles")

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        a = args if isinstance(args, dict) else {}
        if name == "research_search":
            return web_tools.t_web_search(
                a.get("query") or "",
                max_results=int(a.get("max_results") or 8),
                engine=str(a.get("engine") or "multi"),
            )
        if name == "research_read":
            return web_tools.t_web_fetch(
                a.get("url") or "",
                max_chars=int(a.get("max_chars") or 16000),
                offset=int(a.get("offset") or 0),
            )
        if name == "research_list_reports":
            payload = research_library.build_library_payload(
                self.research_dir, self.artifact_dir, active_runs=[], limit=int(a.get("limit") or 20),
            )
            return {"ok": True, "stats": payload.get("stats"), "runs": payload.get("runs")}
        if name == "research_get_report":
            rid = str(a.get("run_id") or "").strip()
            fp = os.path.join(self.research_dir, "runs", f"{rid}.json")
            if not rid or not os.path.isfile(fp):
                return {"ok": False, "error": "run_not_found", "run_id": rid}
            b = research_engine.load_brain(self.research_dir, rid)
            brief = b.get("executive_brief") if isinstance(b.get("executive_brief"), dict) else {}
            pb = brief.get("strategic_playbook") if isinstance(brief.get("strategic_playbook"), dict) else {}
            return {
                "ok": True,
                "run_id": rid,
                "goal": b.get("goal"),
                "profile_id": b.get("profile_id") or "default",
                "headline": brief.get("headline") or "",
                "bluf_card": pb.get("bluf_card") or {},
                "canonical_facts": brief.get("canonical_facts") or [],
                "decision_matrix": brief.get("decision_matrix") or {},
                "how_to_execute": pb.get("how_to_execute") or [],
                "solution_stress_test": pb.get("solution_stress_test") or [],
                "early_warnings": ((pb.get("future_scenarios") or {}).get("early_warnings") or []),
                "evidence_count": len(b.get("evidence") or []),
            }
        if name == "research_list_profiles":
            return {
                "ok": True,
                "profiles": research_profiles.list_profiles(self.profiles_dir, self.custom_profiles_dir),
            }
        if name == "research_radar_check":
            mid = str(a.get("monitor_id") or "").strip()
            if not mid:
                return {"ok": True, "monitors": research_radar.list_monitors(self.research_dir)}
            return research_radar.run_monitor_check(self.research_dir, mid, notify=False)
        raise ValueError(f"Unknown tool: {name}")

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = str(msg.get("method") or "")
        mid = msg.get("id")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

        if method == "notifications/initialized" or (mid is None and method.startswith("notifications/")):
            return None
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": mid, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS_SCHEMA}}
        if method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            try:
                res = self.call_tool(tname, targs)
                return {
                    "jsonrpc": "2.0",
                    "id": mid,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": mid,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)}],
                        "isError": True,
                    },
                }
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def _auto_detect_dir(env_key: str, candidates: list[str], fallback: str) -> str:
    env_val = str(os.environ.get(env_key) or "").strip()
    if env_val:
        return env_val
    for cand in candidates:
        full = os.path.normpath(os.path.join(HERE, cand))
        if os.path.isdir(full):
            return full
    return os.path.normpath(os.path.join(HERE, fallback))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BrowserPilot Research MCP Server (stdio)")
    parser.add_argument("--research-dir", default=_auto_detect_dir("BP_RESEARCH_DIR", ["research_data", "data/research", "../research_data", "../data/research"], "data/research"))
    parser.add_argument("--artifact-dir", default=_auto_detect_dir("BP_ARTIFACT_DIR", ["artifacts", "data/artifacts", "../artifacts", "../data/artifacts"], "data/artifacts"))
    parser.add_argument("--profiles-dir", default=os.environ.get("BP_PROFILES_DIR") or research_profiles.default_profiles_dir())
    args = parser.parse_args(argv)

    srv = ResearchMcpServer(args.research_dir, args.artifact_dir, args.profiles_dir)
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except Exception:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        if isinstance(msg, dict):
            out = srv.handle_message(msg)
            if out is not None:
                sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
