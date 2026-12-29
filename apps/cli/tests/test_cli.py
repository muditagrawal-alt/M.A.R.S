import httpx
from typer.testing import CliRunner

from mars_cli import main

runner = CliRunner()


def response(method, url, payload):
    return httpx.Response(200, json=payload, request=httpx.Request(method, url))


def test_status_calls_local_health_endpoint(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return response(method, url, {"service": "mars-local-api", "status": "ok"})

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["status"])

    assert result.exit_code == 0
    assert "mars-local-api" in result.stdout
    assert calls == [("GET", "http://127.0.0.1:8000/health")]


def test_agent_list_explains_that_agent_execution_is_not_connected(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return response(method, url, {
            "state": "not_connected",
            "message": "No agent execution service is connected.",
            "items": [],
        })

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["agent", "list"])

    assert result.exit_code == 0
    assert "No agent execution service is connected." in result.stdout
    assert calls == [("GET", "http://127.0.0.1:8000/api/v1/agents")]


def test_capability_list_displays_current_readiness(monkeypatch):
    def fake_request(method, url, **kwargs):
        return response(method, url, {
            "state": "partial",
            "message": "Registry is informational.",
            "items": [
                {"name": "Local task intake", "status": "available", "detail": "Requests are stored locally."},
                {"name": "Task execution", "status": "not_connected", "detail": "Saved requests are not executed."},
            ],
        })

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["capability", "list"])

    assert result.exit_code == 0
    assert "Local task intake" in result.stdout
    assert "not_connected" in result.stdout
    assert "Registry is informational." in result.stdout


def test_integration_list_reports_disconnected_state_and_approval_list_is_empty(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        if url.endswith("integrations"):
            return response(method, url, {
                "state": "not_connected",
                "message": "No application connectors are registered.",
                "items": [],
            })
        return response(method, url, [])

    monkeypatch.setattr(main.httpx, "request", fake_request)
    integrations = runner.invoke(main.app, ["integration", "list"])
    approvals = runner.invoke(main.app, ["approval", "list"])

    assert integrations.exit_code == 0
    assert "No application connectors are registered." in integrations.stdout
    assert approvals.exit_code == 0
    assert "No approval requests yet." in approvals.stdout
    assert calls == [
        ("GET", "http://127.0.0.1:8000/api/v1/integrations"),
        ("GET", "http://127.0.0.1:8000/api/v1/approval-requests?limit=100"),
    ]


def test_approval_list_displays_pending_and_recent_decisions(monkeypatch):
    def fake_request(method, url, **kwargs):
        return response(method, url, [
            {
                "id": "APR-1234ABCD5678",
                "title": "Publish the report",
                "detail": "Share the reviewed document.",
                "source": "Supervisor",
                "task_id": "TASK-1234ABCD",
                "status": "pending",
                "created_at": "2026-12-12T10:00:00+00:00",
                "updated_at": "2026-12-12T10:00:00+00:00",
            },
            {
                "id": "APR-8765DCBA4321",
                "title": "Archive old draft",
                "detail": "",
                "source": "M.A.R.S",
                "task_id": None,
                "status": "rejected",
                "created_at": "2026-12-12T09:00:00+00:00",
                "updated_at": "2026-12-12T09:30:00+00:00",
            },
        ])

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["approval", "list"])

    assert result.exit_code == 0
    assert "M.A.R.S approval inbox" in result.stdout
    assert "APR-1234ABCD5678" in result.stdout
    assert "Publish the report" in result.stdout
    assert "pending" in result.stdout
    assert "rejected" in result.stdout


def test_approval_decisions_record_status_without_running_actions(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        decision = "approved" if url.endswith("/approve") else "rejected"
        return response(method, url, {
            "id": "APR-1234ABCD5678",
            "title": "Publish the report",
            "detail": "",
            "source": "M.A.R.S",
            "task_id": None,
            "status": decision,
            "created_at": "2026-12-12T10:00:00+00:00",
            "updated_at": "2026-12-12T10:01:00+00:00",
        })

    monkeypatch.setattr(main.httpx, "request", fake_request)
    approved = runner.invoke(main.app, ["approval", "approve", "APR-1234ABCD5678"])
    rejected = runner.invoke(main.app, ["approval", "reject", "APR-1234ABCD5678"])

    assert approved.exit_code == 0
    assert rejected.exit_code == 0
    assert "approved" in approved.stdout
    assert "rejected" in rejected.stdout
    assert "No action runs automatically" in approved.stdout
    assert calls == [
        ("POST", "http://127.0.0.1:8000/api/v1/approval-requests/APR-1234ABCD5678/approve", None),
        ("POST", "http://127.0.0.1:8000/api/v1/approval-requests/APR-1234ABCD5678/reject", None),
    ]


def test_approval_decision_shows_conflict_without_calling_api_unavailable(monkeypatch):
    def reject_duplicate(method, url, **kwargs):
        request = httpx.Request(method, url)
        response = httpx.Response(409, json={"detail": "This approval request has already been resolved."}, request=request)
        raise httpx.HTTPStatusError("Conflict", request=request, response=response)

    monkeypatch.setattr(main.httpx, "request", reject_duplicate)
    result = runner.invoke(main.app, ["approval", "approve", "APR-1234ABCD5678"])

    assert result.exit_code == 1
    assert "This approval request has already been resolved." in result.stdout
    assert "M.A.R.S API unavailable" not in result.stdout


def test_logs_displays_saved_tasks_and_missing_tool_log_boundary(monkeypatch):
    def fake_request(method, url, **kwargs):
        return response(method, url, {
            "message": "Showing saved task history. Tool and execution logs are not available yet.",
            "items": [{
                "id": "TASK-1234ABCD",
                "title": "Review the project brief",
                "status": "queued",
                "detail": "Saved locally.",
                "created_at": "2026-12-12T10:00:00+00:00",
            }],
        })

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["logs"])

    assert result.exit_code == 0
    assert "TASK-1234ABCD" in result.stdout
    assert "Tool and execution logs are not available yet." in result.stdout


def test_remote_api_token_is_sent_as_bearer_header_without_being_printed(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("headers")))
        return response(method, url, {"service": "mars-local-api", "status": "ok"})

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(
        main.app,
        ["--api-url", "http://100.64.0.10:8000", "--api-token", "secret-test-token", "status"],
    )

    assert result.exit_code == 0
    assert "secret-test-token" not in result.stdout
    assert calls == [
        (
            "GET",
            "http://100.64.0.10:8000/health",
            {"Authorization": "Bearer secret-test-token"},
        )
    ]


def test_doctor_passes_when_api_and_task_history_are_available(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        payload = {"status": "ok", "service": "mars-local-api", "version": "0.1.0"} if url.endswith("/health") else []
        return response("GET", url, payload)

    monkeypatch.setattr(main.httpx, "get", fake_get)
    result = runner.invoke(main.app, ["doctor"])

    assert result.exit_code == 0
    assert "PASS" in result.stdout
    assert "mars-local-api" in result.stdout
    assert calls == [
        "http://127.0.0.1:8000/health",
        "http://127.0.0.1:8000/api/v1/tasks?limit=1",
    ]


def test_doctor_sends_configured_remote_api_token(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(kwargs.get("headers"))
        payload = {"status": "ok", "service": "mars-local-api", "version": "0.1.0"} if url.endswith("/health") else []
        return response("GET", url, payload)

    monkeypatch.setattr(main.httpx, "get", fake_get)
    result = runner.invoke(
        main.app,
        ["--api-token", "secret-test-token", "doctor"],
    )

    assert result.exit_code == 0
    assert "secret-test-token" not in result.stdout
    assert calls == [
        {"Authorization": "Bearer secret-test-token"},
        {"Authorization": "Bearer secret-test-token"},
    ]


def test_doctor_fails_when_local_api_is_unavailable(monkeypatch):
    def unavailable(url, **kwargs):
        request = httpx.Request("GET", url)
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr(main.httpx, "get", unavailable)
    result = runner.invoke(main.app, ["doctor"])

    assert result.exit_code == 1
    assert "FAIL" in result.stdout
    assert "Local API" in result.stdout


def test_models_status_displays_provider_configuration_and_usage(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return response(
            method,
            url,
            {
                "provider": "gemini",
                "model": "gemini-3.8-flash",
                "configured": False,
                "status": "not_configured",
                "max_output_tokens": 1024,
                "daily_token_limit": 100000,
                "tokens_today": 42,
                "tokens_remaining_today": 99958,
                "fallback_enabled": False,
                "providers": [
                    {
                        "provider": "gemini",
                        "model": "gemini-3.8-flash",
                        "role": "primary",
                        "configured": False,
                        "enabled": True,
                    },
                    {
                        "provider": "groq",
                        "model": "not configured",
                        "role": "fallback",
                        "configured": False,
                        "enabled": False,
                    },
                    {
                        "provider": "nvidia",
                        "model": "meta/llama-3.1-70b-instruct",
                        "role": "optional",
                        "configured": True,
                        "enabled": False,
                    },
                ],
                "requests_today": 2,
                "input_tokens_today": 12,
                "output_tokens_today": 30,
            },
        )

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["models", "status"])

    assert result.exit_code == 0
    assert "gemini-3.8-flash" in result.stdout
    assert "nvidia" in result.stdout
    assert "Optional provider" in result.stdout
    assert "NOT CONFIGURED" in result.stdout
    assert "30" in result.stdout
    assert "42 / 100000" in result.stdout
    assert calls == [("GET", "http://127.0.0.1:8000/api/v1/models")]


def test_task_add_posts_objective_to_local_api(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        return response(method, url, {"id": "TASK-1234ABCD", "title": "Review this project"})

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["task", "add", "Review this project"])

    assert result.exit_code == 0
    assert "TASK-1234ABCD" in result.stdout
    assert calls == [
        ("POST", "http://127.0.0.1:8000/api/v1/tasks", {"objective": "Review this project"})
    ]


def test_task_list_displays_empty_state(monkeypatch):
    def fake_request(method, url, **kwargs):
        return response(method, url, [])

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["task", "list"])

    assert result.exit_code == 0
    assert "No local tasks yet." in result.stdout


def test_task_inspect_fetches_and_displays_task_details(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return response(
            method,
            url,
            {
                "id": "TASK-1234ABCD",
                "title": "Review this project",
                "status": "queued",
                "agent": "Supervisor",
                "created_at": "2026-12-12T10:00:00+00:00",
                "detail": "Saved locally.",
            },
        )

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["task", "inspect", "TASK-1234ABCD"])

    assert result.exit_code == 0
    assert "Review this project" in result.stdout
    assert "Saved locally." in result.stdout
    assert calls == [("GET", "http://127.0.0.1:8000/api/v1/tasks/TASK-1234ABCD")]


def test_task_cancel_posts_to_local_api(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return response(
            method,
            url,
            {"id": "TASK-1234ABCD", "title": "Review this project", "status": "cancelled"},
        )

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["task", "cancel", "TASK-1234ABCD"])

    assert result.exit_code == 0
    assert "TASK-1234ABCD" in result.stdout
    assert "Cancelled" in result.stdout
    assert calls == [("POST", "http://127.0.0.1:8000/api/v1/tasks/TASK-1234ABCD/cancel")]


def test_capability_discover_renders_host_items(monkeypatch):
    def fake_request(method, url, **kwargs):
        return response(
            method,
            url,
            {
                "host_os": "Darwin",
                "host_arch": "arm64",
                "summary": {"available": 4, "installed": 1, "not_connected": 2, "missing": 1},
                "items": [
                    {
                        "id": "ffmpeg",
                        "name": "FFmpeg",
                        "category": "cli_tool",
                        "status": "installed",
                        "risk_level": "R1",
                        "version": "ffmpeg version 7.1",
                    }
                ],
            },
        )

    monkeypatch.setattr(main.httpx, "request", fake_request)
    result = runner.invoke(main.app, ["capability", "discover", "--refresh"])
    assert result.exit_code == 0
    assert "Darwin" in result.stdout
    assert "FFmpeg" in result.stdout
    assert "installed" in result.stdout


def test_task_plan_and_audit_and_emergency_stop_commands(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        if url.endswith("/api/v1/tasks/plan"):
            return response(
                method,
                url,
                {
                    "task": {"id": "TASK-PLAN1", "title": "Plan montage", "status": "queued", "plan_status": "planned"},
                    "plan": {
                        "overall_risk_level": "R3",
                        "provider": "gemini",
                        "model": "test-model",
                        "policy_summary": "1 step queued for explicit approval.",
                        "intent": {"interaction_type": "action", "ambiguity_level": "low"},
                    },
                    "nodes": [
                        {
                            "step_key": "s1",
                            "agent_role": "creative",
                            "risk_level": "R1",
                            "policy_decision": "plan_only",
                            "required_capability": "ffmpeg",
                            "capability_status": "installed_unconnected",
                            "title": "Build preview",
                        }
                    ],
                    "approvals_created": [{"id": "APR-1"}],
                },
            )
        if "/api/v1/audit-events" in url:
            return response(
                method,
                url,
                [
                    {
                        "created_at": "2026-12-29T08:00:00+00:00",
                        "event_type": "task.planned",
                        "risk_level": "R3",
                        "decision": "planned",
                        "summary": "Planned 1 step for TASK-PLAN1.",
                    }
                ],
            )
        if url.endswith("/api/v1/system/emergency-stop"):
            return response(method, url, {"emergency_stop": True, "reason": "Manual pause"})
        return response(method, url, {"emergency_stop": False})

    monkeypatch.setattr(main.httpx, "request", fake_request)

    planned = runner.invoke(main.app, ["task", "plan", "Plan montage", "--include-preferences"])
    audit = runner.invoke(main.app, ["audit"])
    stopped = runner.invoke(main.app, ["stop", "--reason", "Manual pause"])
    resumed = runner.invoke(main.app, ["resume"])

    assert planned.exit_code == 0
    assert "TASK-PLAN1" in planned.stdout
    assert "Build preview" in planned.stdout
    assert "1 approval request(s)" in planned.stdout
    assert calls[0][2]["include_personal_preferences"] is True
    assert audit.exit_code == 0
    assert "task.planned" in audit.stdout
    assert stopped.exit_code == 0
    assert "Emergency stop engaged" in stopped.stdout
    assert resumed.exit_code == 0
    assert "M.A.R.S resumed" in resumed.stdout


def test_new_all_phase_cli_commands(monkeypatch):
    def fake_request(method, url, **kwargs):
        if url.endswith("/api/v1/tools"):
            return response(method, url, [{"name": "git_status", "connector_id": "local_git", "risk_level": "R0", "source": "builtin", "description": "Git status"}])
        if url.endswith("/api/v1/agents/manifests"):
            return response(method, url, [{"id": "research_agent", "name": "Research Agent", "role": "research", "max_risk_autonomous": "R1", "health": "ready"}])
        if url.endswith("/api/v1/extensions/catalog"):
            return response(method, url, [{"id": "ffmpeg", "name": "FFmpeg", "license": "LGPL", "installed_locally": True, "install_command": "brew install ffmpeg"}])
        if url.endswith("/api/v1/voice/voices"):
            return response(method, url, {"engine": "macos_say", "recommended_voice": "Daniel", "recommended_locale": "en-GB", "note": "British voice"})
        if url.endswith("/api/v1/metrics"):
            return response(method, url, {
                "tasks": {"total": 2, "completion_rate": 0.5},
                "agent_runs": {"total": 3, "succeeded": 2, "failed": 1, "avg_duration_ms": 120},
                "tool_calls": {"total": 4, "succeeded": 3, "blocked": 1, "failed": 0},
                "knowledge": {"research_reports": 1, "creative_briefs": 1, "generated_assets": 2},
            })
        if "/api/v1/search" in url:
            return response(method, url, {"results": [{"kind": "research", "title": "Paper", "snippet": "matched [term]"}]})
        if url.endswith("/execute"):
            return response(method, url, {"status": "complete", "task_id": "TASK-1", "detail": "Done"})
        return response(method, url, {})

    monkeypatch.setattr(main.httpx, "request", fake_request)
    assert "git_status" in runner.invoke(main.app, ["tools", "list"]).stdout
    assert "research_agent" in runner.invoke(main.app, ["agent", "manifests"]).stdout
    assert "ffmpeg" in runner.invoke(main.app, ["extension", "list"]).stdout
    assert "Daniel" in runner.invoke(main.app, ["voice", "voices"]).stdout
    assert "completion rate" in runner.invoke(main.app, ["metrics"]).stdout
    assert "Paper" in runner.invoke(main.app, ["search", "term"]).stdout
    assert "COMPLETE" in runner.invoke(main.app, ["task", "execute", "TASK-1"]).stdout
