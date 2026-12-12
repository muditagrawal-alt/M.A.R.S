from __future__ import annotations

from typing import Annotated, Any, Literal
from urllib.parse import quote

import httpx
import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(help="Inspect and submit tasks to the local M.A.R.S instance.")
task_app = typer.Typer(help="List or create local M.A.R.S tasks.")
models_app = typer.Typer(help="Inspect configured model providers.")
agent_app = typer.Typer(help="Inspect registered M.A.R.S agents.")
capability_app = typer.Typer(help="Inspect available M.A.R.S capabilities.")
integration_app = typer.Typer(help="Inspect connected application integrations.")
approval_app = typer.Typer(help="Inspect pending user approvals.")
app.add_typer(task_app, name="task")
app.add_typer(models_app, name="models")
app.add_typer(agent_app, name="agent")
app.add_typer(capability_app, name="capability")
app.add_typer(integration_app, name="integration")
app.add_typer(approval_app, name="approval")
console = Console()


@app.callback()
def configure(
    ctx: typer.Context,
    api_url: Annotated[str, typer.Option(envvar="MARS_API_BASE_URL", help="Local M.A.R.S API base URL.")] = "http://127.0.0.1:8000",
    api_token: Annotated[str | None, typer.Option(envvar="MARS_API_TOKEN", help="Bearer token for a private remote API.", show_default=False)] = None,
) -> None:
    ctx.ensure_object(dict)
    ctx.obj["api_url"] = api_url.rstrip("/")
    ctx.obj["api_token"] = api_token


def auth_headers(ctx: typer.Context) -> dict[str, str]:
    token = ctx.obj.get("api_token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def request(ctx: typer.Context, method: str, path: str, **kwargs: Any) -> httpx.Response:
    url = ctx.obj["api_url"] + path
    headers = {**auth_headers(ctx), **kwargs.pop("headers", {})}
    try:
        response = httpx.request(method, url, timeout=5, headers=headers, **kwargs)
        response.raise_for_status()
        return response
    except httpx.HTTPStatusError as exc:
        try:
            payload = exc.response.json()
        except ValueError:
            payload = {}
        detail = payload.get("detail") if isinstance(payload, dict) else None
        console.print(f"[red]M.A.R.S API error ({exc.response.status_code})[/red]: {detail or exc.response.reason_phrase}")
        raise typer.Exit(code=1) from exc
    except httpx.RequestError as exc:
        console.print(f"[red]M.A.R.S API unavailable:[/red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command()
def status(ctx: typer.Context) -> None:
    """Show the local API health state."""
    payload = request(ctx, "GET", "/health").json()
    console.print(f"[green]●[/green] {payload['service']} · {payload['status']} · {ctx.obj['api_url']}")


@app.command()
def doctor(ctx: typer.Context) -> None:
    """Check that the local API and task history are responding."""
    api_url = ctx.obj["api_url"]
    checks = Table(title="M.A.R.S doctor")
    checks.add_column("Check")
    checks.add_column("State")
    checks.add_column("Details")
    failures = 0

    for label, path in (("Local API", "/health"), ("Task history", "/api/v1/tasks?limit=1")):
        try:
            response = httpx.get(api_url + path, timeout=5, headers=auth_headers(ctx))
            response.raise_for_status()
            payload = response.json()
            if label == "Local API":
                if not isinstance(payload, dict) or payload.get("status") != "ok":
                    raise ValueError("Health endpoint did not report ok.")
                details = f"{payload.get('service', 'API')} · v{payload.get('version', 'unknown')}"
            else:
                if not isinstance(payload, list):
                    raise ValueError("Task endpoint returned an unexpected response.")
                details = "Task endpoint responded successfully."
            checks.add_row(label, "[green]PASS[/green]", details)
        except (httpx.HTTPError, ValueError) as exc:
            failures += 1
            details = str(exc) or "Unexpected response."
            checks.add_row(label, "[red]FAIL[/red]", details)

    console.print(checks)
    if failures:
        raise typer.Exit(code=1)


def display_registry(ctx: typer.Context, endpoint: str, title: str) -> None:
    payload = request(ctx, "GET", endpoint).json()
    items = payload.get("items", [])
    if not items:
        console.print(payload.get("message", f"No {title.lower()} are registered."))
        return
    table = Table(title=title)
    table.add_column("Name")
    table.add_column("Status")
    table.add_column("Details")
    for item in items:
        table.add_row(item["name"], item["status"], item.get("detail", ""))
    console.print(table)
    if payload.get("message"):
        console.print(payload["message"])


@agent_app.command("list")
def list_agents(ctx: typer.Context) -> None:
    """List registered agents without implying execution is available."""
    display_registry(ctx, "/api/v1/agents", "M.A.R.S agents")


@capability_app.command("list")
def list_capabilities(ctx: typer.Context) -> None:
    """List current system capabilities and their readiness."""
    display_registry(ctx, "/api/v1/capabilities", "M.A.R.S capabilities")


@integration_app.command("list")
def list_integrations(ctx: typer.Context) -> None:
    """List registered application integrations."""
    display_registry(ctx, "/api/v1/integrations", "M.A.R.S integrations")


@approval_app.command("list")
def list_approvals(ctx: typer.Context) -> None:
    """List pending and recently resolved approval requests."""
    approvals = request(ctx, "GET", "/api/v1/approval-requests?limit=100").json()
    if not approvals:
        console.print("No approval requests yet.")
        return
    table = Table(title="M.A.R.S approval inbox")
    table.add_column("ID", style="dim")
    table.add_column("Status")
    table.add_column("Request", max_width=48)
    for approval in approvals:
        table.add_row(
            approval["id"],
            approval["status"],
            approval["title"],
        )
    console.print(table)


def decide_approval(ctx: typer.Context, approval_id: str, decision: Literal["approve", "reject"]) -> None:
    """Record an approval decision; this does not execute the requested action."""
    encoded_id = quote(approval_id, safe="")
    approval = request(ctx, "POST", f"/api/v1/approval-requests/{encoded_id}/{decision}").json()
    console.print(f"[green]Recorded[/green] {approval['id']}: {approval['status']}.")
    console.print("No action runs automatically in this phase.")


@approval_app.command("approve")
def approve_request(ctx: typer.Context, approval_id: str) -> None:
    """Record approval for one request without executing its action."""
    decide_approval(ctx, approval_id, "approve")


@approval_app.command("reject")
def reject_request(ctx: typer.Context, approval_id: str) -> None:
    """Record rejection for one request."""
    decide_approval(ctx, approval_id, "reject")


@app.command("logs")
def logs(ctx: typer.Context) -> None:
    """Show saved task history and the limits of current logging."""
    payload = request(ctx, "GET", "/api/v1/logs").json()
    items = payload.get("items", [])
    if not items:
        console.print("No saved task history yet.")
    else:
        table = Table(title="M.A.R.S task history")
        table.add_column("ID", style="dim")
        table.add_column("Status")
        table.add_column("Request", max_width=58)
        table.add_column("Created")
        for item in items:
            table.add_row(item["id"], item["status"], item["title"], item["created_at"])
        console.print(table)
    console.print(payload.get("message", "Tool execution logs are unavailable."))


@models_app.command("status")
def models_status(ctx: typer.Context) -> None:
    """Show the configured model provider and today's local usage."""
    status = request(ctx, "GET", "/api/v1/models").json()
    state = "[green]READY[/green]" if status["configured"] else "[yellow]NOT CONFIGURED[/yellow]"
    table = Table(title="M.A.R.S model gateway", show_header=False)
    table.add_row("Provider", status["provider"])
    table.add_row("Model", status["model"])
    table.add_row("State", state)
    table.add_row("Max output tokens", str(status["max_output_tokens"]))
    table.add_row(
        "Daily tokens",
        f"{status.get('tokens_today', 0)} / {status.get('daily_token_limit', 'unset')} · "
        f"{status.get('tokens_remaining_today', 0)} remaining",
    )
    fallback = next((provider for provider in status.get("providers", []) if provider.get("role") == "fallback"), None)
    if fallback:
        fallback_state = "enabled" if fallback["enabled"] else "disabled"
        configured = "configured" if fallback["configured"] else "not configured"
        table.add_row("Fallback", f"{fallback['provider']} · {fallback['model']} · {configured}, {fallback_state}")
    for provider in status.get("providers", []):
        if provider.get("role") == "optional":
            configured = "configured" if provider["configured"] else "not configured"
            table.add_row("Optional provider", f"{provider['provider']} · {provider['model']} · {configured}")
    table.add_row("Requests today", str(status["requests_today"]))
    table.add_row("Input tokens today", str(status["input_tokens_today"]))
    table.add_row("Output tokens today", str(status["output_tokens_today"]))
    console.print(table)


@task_app.command("list")
def list_tasks(ctx: typer.Context) -> None:
    """List tasks stored by the local API."""
    tasks = request(ctx, "GET", "/api/v1/tasks").json()
    if not tasks:
        console.print("No local tasks yet.")
        return
    table = Table(title="M.A.R.S tasks")
    table.add_column("ID", style="dim")
    table.add_column("Status")
    table.add_column("Objective", max_width=58)
    table.add_column("Created")
    for task in tasks:
        table.add_row(task["id"], task["status"], task["title"], task["created_at"])
    console.print(table)


@task_app.command("inspect")
def inspect_task(ctx: typer.Context, task_id: str) -> None:
    """Show the stored details for one task."""
    task = request(ctx, "GET", f"/api/v1/tasks/{task_id}").json()
    table = Table(title=f"M.A.R.S task {task['id']}", show_header=False)
    table.add_row("Objective", task["title"])
    table.add_row("Status", task["status"])
    table.add_row("Assigned to", task["agent"])
    table.add_row("Created", task["created_at"])
    table.add_row("Detail", task["detail"])
    console.print(table)


@task_app.command("cancel")
def cancel_task(ctx: typer.Context, task_id: str) -> None:
    """Cancel a queued task before execution starts."""
    task = request(ctx, "POST", f"/api/v1/tasks/{task_id}/cancel").json()
    console.print(f"[yellow]Cancelled[/yellow] {task['id']}: {task['title']}")


@task_app.command("add")
def add_task(ctx: typer.Context, objective: str) -> None:
    """Save an objective to the local task queue."""
    task = request(ctx, "POST", "/api/v1/tasks", json={"objective": objective}).json()
    console.print(f"[green]Saved[/green] {task['id']}: {task['title']}")
    console.print("Execution services are not connected yet.")
