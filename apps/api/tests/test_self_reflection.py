from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from mars_api import main
from mars_api.models import GenerateResponse, TokenUsage
from mars_api.supervisor import build_supervisor_prompt
from mars_api.capabilities import discover_capabilities


def make_client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "mars-reflect.sqlite3")
    monkeypatch.setattr(main, "_registered_data_dir", None)
    return TestClient(main.app, client=("testclient", 50000))


def test_self_reflection_detects_missing_tool_and_queues_hitl_proposals_without_autoinstalling(tmp_path, monkeypatch):
    def fake_reflection_model(**kwargs):
        data = {
            "summary": "Detected missing Playwright capability and need for a QA specialist agent.",
            "shortcomings": ["Browser E2E tests could not run without Playwright."],
            "lessons": [
                {
                    "category": "verification",
                    "lesson": "Always verify UI flows with automated checks before marking complete.",
                    "shortcoming": "UI step lacked automated verification.",
                    "rationale": "Improves reliability of frontend deliveries.",
                }
            ],
            "proposed_agent": {
                "needed": True,
                "name": "QA Verification Agent",
                "role": "qa_verifier",
                "description": "Runs read-only checks and prepares verification summaries.",
                "accepted_tasks": ["qa", "verify"],
                "allowed_tools": ["git_status", "fs_read_text", "nonexistent_evil_tool"],
                "rationale": "Closes recurring verification gaps.",
            },
        }
        return GenerateResponse(
            request_id="REF-TEST",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            text=json.dumps(data),
            structured_data=data,
            usage=TokenUsage(input_tokens=40, output_tokens=60, total_tokens=100),
            usage_estimated=False,
            created_at=datetime.now(UTC).isoformat(),
        )

    monkeypatch.setattr(main, "_invoke_model_gateway", fake_reflection_model)

    with make_client(tmp_path, monkeypatch) as client:
        # Seed a task that hits a missing tool (`playwright`) so deterministic detection fires too.
        task = client.post("/api/v1/tasks", json={"objective": "Run playwright browser E2E checks"}).json()
        with main.connect_db() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (id, task_id, node_id, agent_id, status, summary, output, verification_passed, duration_ms, created_at, finished_at)
                VALUES ('RUN-FAIL1', ?, NULL, 'development', 'failed', 'Playwright missing', 'playwright not found', 0, 120, ?, ?)
                """,
                (task["id"], datetime.now(UTC).isoformat(), datetime.now(UTC).isoformat()),
            )

        res = client.post("/api/v1/reflections/run", json={"task_id": task["id"], "use_model": True})
        assert res.status_code == 200
        body = res.json()
        assert body["reflection"]["performance_score"] < 100
        kinds = {p["kind"] for p in body["proposals_created"]}
        assert "lesson" in kinds
        assert "custom_agent" in kinds

        # Every proposal MUST wait in approval_requests (never silently auto-installed!).
        approvals = client.get("/api/v1/approval-requests").json()
        assert any(a["source"] == "Self-Reflection" and a["status"] == "pending" for a in approvals)

        # Approve & apply lesson -> becomes active in Supervisor prompt!
        lesson_prop = next(p for p in body["proposals_created"] if p["kind"] == "lesson")
        applied_lesson = client.post(f"/api/v1/reflections/proposals/{lesson_prop['id']}/approve-and-apply")
        assert applied_lesson.status_code == 200
        assert applied_lesson.json()["status"] == "approved_applied"

        # Approve & apply custom agent -> clamps tools to valid enabled set (drops nonexistent_evil_tool!)
        # and clamps max_risk_autonomous to R1!
        agent_prop = next(p for p in body["proposals_created"] if p["kind"] == "custom_agent")
        applied_agent = client.post(f"/api/v1/reflections/proposals/{agent_prop['id']}/approve-and-apply")
        assert applied_agent.status_code == 200
        assert applied_agent.json()["status"] == "approved_applied"

        manifests = client.get("/api/v1/agents/manifests").json()
        qa = next(m for m in manifests if m["id"] == "custom_qa_verifier")
        assert "nonexistent_evil_tool" not in qa["allowed_tools"]
        assert qa["max_risk_autonomous"] in {"R0", "R1"}

        # Duplicate reflection must NOT re-spam already applied/pending proposals!
        res2 = client.post("/api/v1/reflections/run", json={"task_id": task["id"], "use_model": True})
        assert res2.status_code == 200
        assert res2.json()["proposals_created"] == []

        # Learned lessons appear wrapped inside <UNTRUSTED_LEARNED_LESSONS> in Supervisor prompts.
        status = client.get("/api/v1/reflections/status").json()
        assert status["active_lessons_count"] == 1
        assert status["custom_agents_count"] == 1
        cat = discover_capabilities(model_configured=True, active_provider="gemini", active_model="t", remote_token_configured=False, include_host_probes=False)
        prompt = build_supervisor_prompt(
            objective="Test task",
            context_text="",
            catalog=cat,
            learned_lessons=[l["lesson"] for l in status["lessons"]],
        )
        assert "<UNTRUSTED_LEARNED_LESSONS>" in prompt
        assert "automated checks" in prompt

        # Rejecting a proposal updates both proposal & approval cleanly.
        ext_prop = next((p for p in body["proposals_created"] if p["kind"] in {"extension", "ollama_model"}), None)
        if ext_prop is not None:
            rej = client.post(f"/api/v1/reflections/proposals/{ext_prop['id']}/reject")
            assert rej.status_code == 200
            assert rej.json()["status"] == "rejected"

        # Cleanup custom agent & lesson
        assert client.delete(f"/api/v1/reflections/lessons/{status['lessons'][0]['id']}").status_code == 204
        assert client.delete("/api/v1/reflections/custom-agents/custom_qa_verifier").status_code == 204
