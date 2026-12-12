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
