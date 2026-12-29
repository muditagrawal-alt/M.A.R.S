from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from mars_api import main
from mars_api.connectors import _validate_public_url
from mars_api.models import ModelGateway, ProviderResult, TokenUsage
from mars_api.research import validate_citations
from mars_api.tool_broker import compute_tool_action_hash


def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "mars-test.sqlite3")
    monkeypatch.setattr(main, "_registered_data_dir", None)
    return TestClient(main.app, client=("testclient", 50000))


def test_tool_broker_enforces_sandbox_and_r3_single_use_hash_bound_approval(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        # Traversal outside workspace MUST fail cleanly.
        escape = client.post(
            "/api/v1/tools/execute",
            json={"tool_name": "fs_read_text", "arguments": {"path": "../../etc/passwd"}},
        )
        assert escape.status_code == 200
        assert escape.json()["call"]["status"] == "failed"
        assert "escapes" in (escape.json()["call"]["error"] or "").lower()

        # R2 draft write succeeds inside sandbox.
        wrote = client.post(
            "/api/v1/tools/execute",
            json={"tool_name": "fs_write_draft", "arguments": {"path": "notes/hello.txt", "content": "Hello M.A.R.S"}},
        )
        assert wrote.json()["call"]["status"] == "succeeded"

        # R3 delete without approval MUST be blocked as approval_required.
        no_ap = client.post(
            "/api/v1/tools/execute",
            json={"tool_name": "fs_delete", "arguments": {"path": "notes/hello.txt"}},
        )
        assert no_ap.json()["call"]["status"] == "approval_required"
        assert (tmp_path / "workspace" / "notes" / "hello.txt").exists()

        # Create & approve a hash-bound approval for WRONG args -> tamper rejected!
        wrong_hash = compute_tool_action_hash(tool_name="fs_delete", arguments={"path": "notes/other.txt"})
        ap_wrong = client.post("/api/v1/approval-requests", json={"title": "Delete wrong"}).json()
        with main.connect_db() as connection:
            connection.execute("UPDATE approval_requests SET action_hash = ? WHERE id = ?", (wrong_hash, ap_wrong["id"]))
        client.post(f"/api/v1/approval-requests/{ap_wrong['id']}/approve")
        tampered = client.post(
            "/api/v1/tools/execute",
            json={"tool_name": "fs_delete", "arguments": {"path": "notes/hello.txt"}, "approval_id": ap_wrong["id"]},
        )
        assert tampered.json()["call"]["status"] == "blocked"
        assert "hash" in (tampered.json()["call"]["error"] or "").lower()
        assert (tmp_path / "workspace" / "notes" / "hello.txt").exists()

        # Create & approve matching hash -> succeeds once, then replay blocked!
        good_hash = compute_tool_action_hash(tool_name="fs_delete", arguments={"path": "notes/hello.txt"})
        ap_good = client.post("/api/v1/approval-requests", json={"title": "Delete hello"}).json()
        with main.connect_db() as connection:
            connection.execute("UPDATE approval_requests SET action_hash = ? WHERE id = ?", (good_hash, ap_good["id"]))
        client.post(f"/api/v1/approval-requests/{ap_good['id']}/approve")
        ok = client.post(
            "/api/v1/tools/execute",
            json={"tool_name": "fs_delete", "arguments": {"path": "notes/hello.txt"}, "approval_id": ap_good["id"]},
        )
        assert ok.json()["call"]["status"] == "succeeded"
        assert not (tmp_path / "workspace" / "notes" / "hello.txt").exists()

        replay = client.post(
            "/api/v1/tools/execute",
            json={"tool_name": "fs_delete", "arguments": {"path": "notes/hello.txt"}, "approval_id": ap_good["id"]},
        )
        assert replay.json()["call"]["status"] == "blocked"
        assert "consumed" in (replay.json()["call"]["error"] or "").lower()


def test_ssrf_guard_blocks_loopback_private_and_metadata_urls():
    for bad_url in [
        "http://127.0.0.1:8000/health",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "file:///etc/passwd",
    ]:
        with pytest.raises(ValueError):
            _validate_public_url(bad_url)


def test_extension_manager_lifecycle_requires_approval_before_verify(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        catalog = client.get("/api/v1/extensions/catalog")
        assert catalog.status_code == 200
        assert any(item["id"] == "playwright_cli" for item in catalog.json())

        # Reject unknown extension
        bad = client.post("/api/v1/extensions/propose", json={"extension_id": "curl|bash"})
        assert bad.status_code == 400

        prop = client.post("/api/v1/extensions/propose", json={"extension_id": "ffmpeg"})
        assert prop.status_code == 201
        proposal = prop.json()
        assert proposal["approval_id"] is not None

        # Cannot verify before approval
        too_early = client.post(f"/api/v1/extensions/proposals/{proposal['id']}/verify")
        assert too_early.status_code == 409

        # Approve then verify (detects local ffmpeg on Mac!)
        client.post(f"/api/v1/approval-requests/{proposal['approval_id']}/approve")
        verified = client.post(f"/api/v1/extensions/proposals/{proposal['id']}/verify")
        assert verified.status_code == 200
        if shutil.which("ffmpeg"):
            assert verified.json()["status"] == "installed_verified"

        removed = client.post(f"/api/v1/extensions/proposals/{proposal['id']}/remove")
        assert removed.status_code == 200
        assert removed.json()["status"] == "removed"


def test_mcp_client_rejects_shell_chars_and_discovers_real_stdio_server(tmp_path, monkeypatch):
    # Create a tiny safe mock MCP stdio server script using current Python executable.
    script = tmp_path / "mock_mcp.py"
    script.write_text(
        """import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    method = req.get("method")
    rid = req.get("id")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}}}), flush=True)
    elif method == "tools/list":
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "echo_ping", "description": "Echo input", "inputSchema": {"type": "object", "properties": {"msg": {"type": "string"}}}}]}}), flush=True)
    elif method == "tools/call":
        msg = req.get("params", {}).get("arguments", {}).get("msg", "")
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"echo": msg}}), flush=True)
"""
    )
    with make_client(tmp_path, monkeypatch) as client:
        bad = client.post("/api/v1/mcp/servers", json={"name": "bad", "command": "sh;rm -rf /", "args": []})
        assert bad.status_code == 422

        reg = client.post(
            "/api/v1/mcp/servers",
            json={"name": "Mock MCP", "command": sys.executable, "args": [str(script)], "default_risk_level": "R1"},
        )
        assert reg.status_code == 201
        server_id = reg.json()["id"]

        synced = client.post(f"/api/v1/mcp/servers/{server_id}/sync")
        assert synced.status_code == 200
        assert synced.json()["status"] == "connected"
        assert synced.json()["tools_count"] == 1

        tool_name = next(t["name"] for t in client.get("/api/v1/tools").json() if t["source"] == "mcp")
        res = client.post("/api/v1/tools/execute", json={"tool_name": tool_name, "arguments": {"msg": "mars-ok"}})
        assert res.json()["call"]["status"] == "succeeded"
        assert res.json()["output"] == {"echo": "mars-ok"}

        deleted = client.delete(f"/api/v1/mcp/servers/{server_id}")
        assert deleted.status_code == 204


def test_dag_executor_pauses_for_r3_approval_and_resumes_after_user_approves(tmp_path, monkeypatch):
    plan_payload = {
        "intent": {
            "user_objective": "Check repo and notify team",
            "interaction_type": "hybrid",
            "summary": "Inspect repo status then send Slack message",
            "entities": ["git", "slack"],
            "constraints": [],
            "expected_deliverables": ["Status note"],
            "missing_information": [],
            "ambiguity_level": "low",
            "requires_external_action": True,
            "required_capabilities": ["local_git", "slack"],
            "risk_hint": "R3",
        },
        "plan_summary": "Inspect repo then send message after approval.",
        "steps": [
            {
                "step_key": "s1",
                "title": "Inspect git repository status",
                "description": "Read-only repo status check",
                "agent_role": "development",
                "required_capability": "local_git",
                "depends_on": [],
                "risk_hint": "R0",
                "action_target": "repo",
                "verification_criteria": "Lists current git status.",
            },
            {
                "step_key": "s2",
                "title": "Send Slack status update",
                "description": "Post summary to Slack channel",
                "agent_role": "communication",
                "required_capability": "slack",
                "depends_on": ["s1"],
                "risk_hint": "R3",
                "action_target": "#engineering",
                "verification_criteria": "Message confirmed after approval.",
            },
        ],
    }

    class FakeProvider:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            if response_schema is not None:
                return ProviderResult(text=json.dumps(plan_payload), usage=TokenUsage(input_tokens=20, output_tokens=40, total_tokens=60))
            return ProviderResult(text="Verified output from specialist agent step.", usage=TokenUsage(input_tokens=15, output_tokens=12, total_tokens=27))

    monkeypatch.setattr(main, "model_gateway", ModelGateway(api_key="fake", model="test", provider=FakeProvider()))
    with make_client(tmp_path, monkeypatch) as client:
        planned = client.post("/api/v1/tasks/plan", json={"objective": "Check repo and notify team"}).json()
        task_id = planned["task"]["id"]
        approval_id = planned["approvals_created"][0]["id"]

        first_run = client.post(f"/api/v1/tasks/{task_id}/execute").json()
        assert first_run["paused"] is True
        assert first_run["executed_steps"] == 1

        # Approve step s2 and resume execution!
        client.post(f"/api/v1/approval-requests/{approval_id}/approve")
        second_run = client.post(f"/api/v1/tasks/{task_id}/execute").json()
        assert second_run["paused"] is False
        assert second_run["status"] == "complete"
        assert second_run["executed_steps"] == 1

        runs = client.get(f"/api/v1/agent-runs?task_id={task_id}").json()
        assert any(r["status"] == "paused_for_approval" for r in runs)
        assert sum(1 for r in runs if r["status"] == "succeeded") == 2


def test_research_citation_validation_creative_svg_fts_briefing_and_metrics(tmp_path, monkeypatch):
    verified, unverified = validate_citations(
        "See https://arxiv.org/abs/1234.5678 and https://fake.example/hallucinated",
        [{"url": "https://arxiv.org/abs/1234.5678", "identifier": "1234.5678"}],
    )
    assert verified == ["https://arxiv.org/abs/1234.5678"]
    assert unverified == ["https://fake.example/hallucinated"]

    brief_json = {
        "title": "Stone & Sage Study",
        "concept_summary": "Warm editorial aesthetic.",
        "design_principles": ["Clarity", "Calm rhythm"],
        "palette": ["#252a26 charcoal", "#adc49d sage", "#f4f3ee parchment"],
        "typography": "Georgia serif + system sans",
        "deliverables": ["Brand guide"],
        "storyboard_steps": ["Intro frame", "Hero mark"],
    }

    class FakeModel:
        def generate(self, prompt, model, max_output_tokens, response_schema=None):
            if response_schema is not None:
                return ProviderResult(text=json.dumps(brief_json), usage=TokenUsage(total_tokens=20))
            return ProviderResult(text="Summary referencing https://arxiv.org/abs/9999.0001.", usage=TokenUsage(total_tokens=20))

    monkeypatch.setattr(main, "model_gateway", ModelGateway(api_key="fake", model="test", provider=FakeModel()))
    monkeypatch.setattr("mars_api.research.search_arxiv", lambda q, max_results=4: [{
        "source_type": "arxiv",
        "title": "Personal AI OS",
        "authors": "M. Researcher",
        "url": "https://arxiv.org/abs/9999.0001",
        "identifier": "9999.0001",
        "published": "2026-01-01",
        "snippet": "Modular agent architectures.",
        "credibility": "preprint",
    }])
    monkeypatch.setattr("mars_api.research.search_crossref", lambda q, max_results=4: [])

    with make_client(tmp_path, monkeypatch) as client:
        res = client.post("/api/v1/research", json={"query": "Personal AI OS"}).json()
        assert res["verified_citations"] == ["https://arxiv.org/abs/9999.0001"]
        assert res["unverified_citations"] == []

        brief = client.post("/api/v1/creative/briefs", json={"prompt": "Calm editorial brand"}).json()
        assert brief["asset_id"] is not None
        svg = client.get(f"/api/v1/assets/{brief['asset_id']}/download")
        assert svg.status_code == 200
        assert b"<svg" in svg.content

        search = client.get("/api/v1/search?q=editorial").json()
        assert len(search["results"]) >= 1

        briefing = client.post("/api/v1/briefing?use_model=false").json()
        assert "M.A.R.S" in briefing["spoken_text"]

        metrics = client.get("/api/v1/metrics").json()
        assert metrics["knowledge"]["research_reports"] == 1
        assert metrics["knowledge"]["creative_briefs"] == 1
        assert metrics["knowledge"]["generated_assets"] == 1


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_real_ffmpeg_montage_render_from_workspace_images(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        # Generate two tiny solid-color PNGs via ffmpeg inside workspace
        ws = tmp_path / "workspace"
        ws.mkdir(parents=True, exist_ok=True)
        import subprocess

        for name, color in [("frame1.png", "0x252a26"), ("frame2.png", "0xadc49d")]:
            subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x180:d=1", "-frames:v", "1", str(ws / name)],
                check=True,
                capture_output=True,
            )
        rendered = client.post(
            "/api/v1/tools/execute",
            json={"tool_name": "media_render_montage", "arguments": {"paths": ["frame1.png", "frame2.png"], "seconds_per_slide": 1.0}},
        ).json()
        assert rendered["call"]["status"] == "succeeded"
        mp4_path = tmp_path / rendered["output"]["asset_path"]
        assert mp4_path.is_file() and mp4_path.stat().st_size > 1000


def test_jarvis_voice_catalog_and_wav_synthesis_on_macos(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        catalog = client.get("/api/v1/voice/voices").json()
        if catalog["available"]:
            assert catalog["recommended_voice"] is not None
            bad = client.post("/api/v1/voice/speak", json={"text": "Test", "voice": "NonExistent;rm -rf /"})
            assert bad.status_code == 422
            spoken = client.post("/api/v1/voice/speak", json={"text": "Systems are online."})
            assert spoken.status_code == 200
            assert spoken.headers["content-type"].startswith("audio/wav")
            assert spoken.content.startswith(b"RIFF")
