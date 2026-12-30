# -*- coding: utf-8 -*-
"""ReplayPilot v0.55.0 verification tests: Deep Research, Live Cognitive Instrument,
Editorial Report v3, independent editor_model routing, zero-fallback Markdown rescue,
browser-first defaults, and SQLite RunManager."""
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRV = os.path.join(ROOT, "server")
if SRV not in sys.path:
    sys.path.insert(0, SRV)

import ext_api
import research_editorial
import research_engine
import research_templates
import run_manager


def test_editor_model_routing():
    orig_m, orig_ed, orig_r = ext_api.CFG.get("model"), ext_api.CFG.get("editor_model"), dict(ext_api.CFG.get("model_routes") or {})
    orig_mode = getattr(ext_api._TL, "mode", "")
    try:
        ext_api.CFG["model"] = "main-test"
        ext_api.CFG["editor_model"] = ""
        ext_api.CFG["model_routes"] = {}
        ext_api._TL.mode = "editor"
        assert ext_api._route_model(False) == "main-test"
        ext_api.CFG["editor_model"] = "editor-pro"
        assert ext_api._route_model(False) == "editor-pro"
        ext_api.CFG["model_routes"] = {"editor": "route-editor"}
        assert ext_api._route_model(False) == "route-editor"
    finally:
        ext_api.CFG["model"] = orig_m
        ext_api.CFG["editor_model"] = orig_ed
        ext_api.CFG["model_routes"] = orig_r
        ext_api._TL.mode = orig_mode
    assert callable(ext_api._editor_llm_call)
    print("PASS test_editor_model_routing")


def test_zero_fallback_markdown_rescue():
    brain = {
        "goal": "Browser Agent Architecture Benchmark",
        "directions": [
            {"id": "D1", "title": "Native CDP Input Fidelity", "status": "deep_dive", "depth": 1, "uct_score": 2.9},
            {"id": "D2", "title": "Deterministic Skill Replay", "status": "deep_dive", "depth": 1, "uct_score": 2.6},
        ],
        "hypotheses": [
            {"id": "H1", "direction_id": "D1", "status": "supported", "confidence": 80, "statement": "CDP input lowers challenge rates."},
        ],
        "evidence": [
            {"id": "E1", "direction_id": "D1", "tier": "T1", "claim": "Same-IP ablation shows 3.1x fewer challenges for CDP input."},
            {"id": "E2", "direction_id": "D2", "tier": "T1", "claim": "Compiled skills run in 4.2s with 0 LLM tokens."},
        ],
    }

    def _mock_llm(msgs, tools=False):
        if "纯 Markdown" in msgs[0]["content"]:
            return {
                "message": {
                    "content": (
                        "# Native Input and Compiled Skills Cut Cost and Risk\n"
                        "> Combining trusted browser input with deterministic replay transforms agent economics [E1].\n\n"
                        "## Why Same-IP Input Fidelity Matters\n"
                        "Controlled benchmarks holding IP reputation constant confirm that synthetic click events trigger 3.1x more challenge banners than native CDP sequences [E1].\n\n"
                        "## Zero-Token Deterministic Replay\n"
                        "Once a workflow succeeds, compiling its trace into a selector skill cuts runtime to 4.2 seconds with zero recurring LLM token calls [E2].\n"
                    )
                }
            }
        return {"message": {"content": "invalid json {{"}}

    chapters = research_editorial.synthesize_report_chapters(brain, brief={"headline": "Benchmark"}, llm_call_fn=_mock_llm)
    assert len(chapters) == 2
    assert sum(1 for c in chapters if not c.get("_llm")) == 0
    for ch in chapters:
        assert ch["subsections"] and ch["subsections"][0]["paragraphs"]
    print("PASS test_zero_fallback_markdown_rescue")


def test_genome_browser_first_union():
    with tempfile.TemporaryDirectory() as tmp:
        gp = os.path.join(tmp, "research_genome.json")
        with open(gp, "w", encoding="utf-8") as fh:
            json.dump({
                "version": 5,
                "triage_weights": {"info_gain": 0.4, "relevance": 0.3, "novelty": 0.1, "verifiability": 0.2},
                "browser_first_hosts": ["custom.example"],
            }, fh)
        g = research_engine.load_genome(tmp)
        hosts = set(g["browser_first_hosts"])
        assert g["version"] == 5
        assert "custom.example" in hosts
        for h in ("reddit.com", "www.reddit.com", "v2ex.com", "www.v2ex.com", "x.com", "reuters.com", "www.reuters.com", "sec.gov", "www.sec.gov"):
            assert h in hosts, f"missing {h}"
    print("PASS test_genome_browser_first_union")


def test_stage_and_line_cap():
    html = research_templates.render_live_stage_html("demo-cid", "run_demo")
    assert "live cognitive instrument" in html.lower()
    assert "btn-theme" in html
    assert "tt-play" in html
    with open(os.path.join(SRV, "research_engine.py"), encoding="utf-8") as fh:
        lines = sum(1 for _ in fh)
    assert lines < 3000, f"research_engine.py too long: {lines}"
    print("PASS test_stage_and_line_cap")


def test_run_manager_isolation():
    import shutil
    tmp = tempfile.mkdtemp(prefix="bp_rm_")
    rm = None
    try:
        rm = run_manager.RunManager(os.path.join(tmp, "runs.db"))
        h1, prev1 = rm.create_run("sess-1", client_id="client-a", goal="Topic A", mode="research", deep_research=True, brain_id="brain-1")
        assert prev1 is None
        h1.finish(status="completed")
        h2, prev2 = rm.create_run("sess-1", client_id="client-a", goal="Topic B", mode="research", deep_research=True, brain_id="brain-2")
        assert prev2 is None
        assert h1.run_id != h2.run_id
        assert h1.brain_id == "brain-1"
        assert h2.brain_id == "brain-2"
        h2.finish(status="completed")
        rows = rm.list_history(session_id="sess-1")
        assert len(rows) == 2
        print("PASS test_run_manager_isolation")
    finally:
        try:
            if rm is not None and getattr(rm, "_conn", None) is not None:
                rm._conn.close()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def test_editor_independent_endpoint_cross_origin():
    orig = {k: ext_api.CFG.get(k) for k in ("ai_url", "ai_api_key", "ai_protocol", "editor_ai_url", "editor_api_key", "editor_protocol")}
    orig_chat = ext_api._ollama_chat
    seen = []
    try:
        ext_api.CFG["ai_url"] = "http://127.0.0.1:8610"
        ext_api.CFG["ai_api_key"] = "sk-main"
        ext_api.CFG["ai_protocol"] = "openai"
        ext_api._ollama_chat = lambda msgs, tools=False: (seen.append((ext_api._eff_ai_url(), ext_api._eff_ai_api_key(), ext_api._use_openai())), {"message": {"content": "{}"}})[1]
        ext_api.CFG["editor_ai_url"] = "https://api.example.com"
        ext_api.CFG["editor_api_key"] = "sk-ed"
        ext_api.CFG["editor_protocol"] = "openai"
        ext_api._editor_llm_call([{"role": "user", "content": "hi"}])
        assert seen[-1] == ("https://api.example.com", "sk-ed", True)
        ext_api.CFG["editor_api_key"] = ""
        ext_api._editor_llm_call([{"role": "user", "content": "hi"}])
        assert seen[-1] == ("https://api.example.com", "", True)
        ext_api.CFG["editor_ai_url"] = "http://127.0.0.1:8610/v1"
        ext_api._editor_llm_call([{"role": "user", "content": "hi"}])
        assert seen[-1] == ("http://127.0.0.1:8610/v1", "sk-main", True)
        print("PASS test_editor_independent_endpoint_cross_origin")
    finally:
        ext_api.CFG.update(orig)
        ext_api._ollama_chat = orig_chat


def test_quotes_truncation_and_cite_scrub():
    seg = '"paragraphs": ["Official docs describe the agent as a "shopping expert", narrowing results.[E1]"]'
    paras = research_editorial._extract_json_str_list_after(seg, "paragraphs")
    assert len(paras) == 1 and "shopping expert" in paras[0]
    broken = '{"title":"T","lead":"L.[E1]","subsections":[{"heading":"H","paragraphs":["Cut off mid sentence"]}]}'
    assert research_editorial._rescue_chapter_from_prose(broken) is None
    html_cite = research_templates._render_inline_md("See [E24note] and [E1, E2]", {"E1", "E2", "E24"})
    assert 'data-eid="E24"' in html_cite and 'data-eid="E1"' in html_cite and "note" not in html_cite
    lbl = research_templates._clean_reader_label("Sensitivity (回应红队第12轮盲点) · T1 84%")
    assert "T1" not in lbl and "红队第" not in lbl and "一手实证 84%" in lbl
    print("PASS test_quotes_truncation_and_cite_scrub")


def test_dual_loop_and_pyramid_playbook():
    brain = {
        "goal": "AI era moats",
        "budget_min": 120,
        "phase": 4,
        "wave_index": 5,
        "directions": [{"id": "D1", "title": "Profit pool", "status": "deep_dive", "depth": 1, "visits": 2, "t1_hits": 2}],
        "hypotheses": [{"id": "H1", "direction_id": "D1", "status": "supported", "confidence": 80, "statement": "Retention locks margin.", "supporting": ["E1"]}],
        "questions": [],
        "evidence": [{"id": f"E{i}", "direction_id": "D1", "tier": "T1", "url": f"https://d{i}.example/a", "claim": f"fact {i}", "provenance_verified": True} for i in range(1, 18)],
        "red_team_logs": [{"id": "RT1"}],
    }
    wm = research_engine.run_wave_meta_optimizer(brain, research_engine.DEFAULT_GENOME, current_step=20, elapsed_sec=1200, budget_sec=7200)
    assert "第二环：结论驱动的五维方案衍生与自毁检验" in wm["wave_brief"]
    fb = research_editorial._fallback_strategic_playbook(brain, {"headline": "Test Headline", "key_findings": [], "pitfalls": [], "recommendation": {"steps": ["s1"]}})
    assert fb["bluf_card"]["verdict"]
    brief = {"headline": "H", "executive_summary": "S", "executive_paragraphs": ["S"], "key_findings": [], "pitfalls": [], "recommendation": {}, "chapters": [], "strategic_playbook": fb, "_source": "llm"}
    html = research_templates.render_editorial_report_html(brain, research_engine.DEFAULT_GENOME, research_engine.evaluate_run(brain, steps_count=20), brief, "Title", "Sub")
    assert 'id="sec-bluf"' in html and 'id="sec-playbook"' in html
    assert html.index('id="sec-bluf"') < html.index('class="kpis"')
    print("PASS test_dual_loop_and_pyramid_playbook")


def main():
    test_editor_model_routing()
    test_editor_independent_endpoint_cross_origin()
    test_zero_fallback_markdown_rescue()
    test_quotes_truncation_and_cite_scrub()
    test_dual_loop_and_pyramid_playbook()
    test_genome_browser_first_union()
    test_stage_and_line_cap()
    test_run_manager_isolation()
    print("ALL v0.57.0 RESEARCH TESTS PASS (8/8)")


if __name__ == "__main__":
    main()
