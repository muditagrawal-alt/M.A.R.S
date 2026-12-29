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
tools_app = typer.Typer(help="Inspect and invoke Tool Broker tools.")
extension_app = typer.Typer(help="Manage verified extension proposals.")
mcp_app = typer.Typer(help="Manage isolated MCP stdio servers.")
research_app = typer.Typer(help="Run and inspect Research Intelligence reports.")
voice_app = typer.Typer(help="Inspect and test M.A.R.S JARVIS-style voice.")
app.add_typer(task_app, name="task")
app.add_typer(models_app, name="models")
app.add_typer(agent_app, name="agent")
app.add_typer(capability_app, name="capability")
app.add_typer(integration_app, name="integration")
app.add_typer(approval_app, name="approval")
app.add_typer(tools_app, name="tools")
app.add_typer(extension_app, name="extension")
app.add_typer(mcp_app, name="mcp")
app.add_typer(research_app, name="research")
app.add_typer(voice_app, name="voice")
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


def request(ctx: typer.Context, method: str, path: str, timeout: float = 5, **kwargs: Any) -> httpx.Response:
    url = ctx.obj["api_url"] + path
    headers = {**auth_headers(ctx), **kwargs.pop("headers", {})}
    try:
        response = httpx.request(method, url, timeout=timeout, headers=headers, **kwargs)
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


@capability_app.command("discover")
def discover_capabilities_cmd(
    ctx: typer.Context,
    refresh: Annotated[bool, typer.Option("--refresh", help="Force a fresh read-only host scan.")] = False,
) -> None:
    """Discover runtime services, installed CLI tools, and desktop apps on the host."""
    suffix = "?refresh=true" if refresh else ""
    catalog = request(ctx, "GET", f"/api/v1/capabilities/discovery{suffix}", timeout=15).json()
    summary = catalog.get("summary", {})
    console.print(
        f"[bold]{catalog.get('host_os', 'Host')} ({catalog.get('host_arch', '')})[/bold] · "
        f"{summary.get('available', 0)} available · {summary.get('installed', 0)} installed · "
        f"{summary.get('not_connected', 0)} disconnected · {summary.get('missing', 0)} missing"
    )
    table = Table(title="M.A.R.S capability discovery")
    table.add_column("ID", style="dim")
    table.add_column("Name")
    table.add_column("Category")
    table.add_column("Status")
    table.add_column("Risk")
    table.add_column("Version")
    for item in catalog.get("items", []):
        table.add_row(
            item["id"],
            item["name"],
            item["category"],
            item["status"],
            item["risk_level"],
            item.get("version") or "—",
        )
    console.print(table)


@app.command("audit")
def audit_events(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option("--limit", min=1, max=200)] = 30,
) -> None:
    """Show recent Supervisor, Policy Engine, and approval audit events."""
    events = request(ctx, "GET", f"/api/v1/audit-events?limit={limit}").json()
    if not events:
        console.print("No audit events recorded yet.")
        return
    table = Table(title="M.A.R.S audit history")
    table.add_column("Time")
    table.add_column("Event")
    table.add_column("Risk")
    table.add_column("Decision")
    table.add_column("Summary", max_width=56)
    for event in events:
        table.add_row(
            event["created_at"][:19].replace("T", " "),
            event["event_type"],
            event.get("risk_level") or "—",
            event.get("decision") or "—",
            event["summary"],
        )
    console.print(table)


@app.command("stop")
def emergency_stop(
    ctx: typer.Context,
    reason: Annotated[str, typer.Option("--reason", help="Optional reason to record in the audit log.")] = "Paused by user via CLI.",
) -> None:
    """Engage the M.A.R.S emergency stop to pause planning and model requests."""
    state = request(ctx, "POST", "/api/v1/system/emergency-stop", json={"reason": reason}).json()
    console.print(f"[yellow]Emergency stop engaged.[/yellow] {state.get('reason', '')}")


@app.command("resume")
def resume_mars(ctx: typer.Context) -> None:
    """Resume M.A.R.S after an emergency stop."""
    request(ctx, "POST", "/api/v1/system/resume")
    console.print("[green]M.A.R.S resumed.[/green] Planning and model requests are enabled again.")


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
    """Show the stored details and plan (if any) for one task."""
    encoded_id = quote(task_id, safe="")
    task = request(ctx, "GET", f"/api/v1/tasks/{encoded_id}").json()
    table = Table(title=f"M.A.R.S task {task['id']}", show_header=False)
    table.add_row("Objective", task["title"])
    table.add_row("Status", task["status"])
    table.add_row("Plan status", task.get("plan_status", "unplanned"))
    if task.get("risk_level"):
        table.add_row("Risk level", task["risk_level"])
    table.add_row("Assigned to", task["agent"])
    table.add_row("Created", task["created_at"])
    table.add_row("Detail", task["detail"])
    console.print(table)
    if task.get("plan_status") == "planned":
        try:
            plan_detail = httpx.get(
                ctx.obj["api_url"] + f"/api/v1/tasks/{encoded_id}/plan",
                timeout=5,
                headers=auth_headers(ctx),
            )
            if plan_detail.status_code == 200:
                _render_plan_detail(plan_detail.json())
        except httpx.HTTPError:
            pass


def _render_plan_detail(detail: dict[str, Any]) -> None:
    plan = detail["plan"]
    intent = plan["intent"]
    console.print(
        f"\n[bold]Intent:[/bold] {intent['interaction_type']} · ambiguity: {intent['ambiguity_level']} · "
        f"overall risk: {plan['overall_risk_level']} · {plan['provider']} / {plan['model']}"
    )
    console.print(f"[dim]{plan['policy_summary']}[/dim]")
    steps = Table(title="Execution plan (plan only)")
    steps.add_column("Step")
    steps.add_column("Role")
    steps.add_column("Risk")
    steps.add_column("Policy")
    steps.add_column("Capability")
    steps.add_column("Title", max_width=44)
    for node in detail.get("nodes", []):
        cap = f"{node['required_capability']} ({node['capability_status']})" if node.get("required_capability") else "—"
        steps.add_row(
            node["step_key"],
            node["agent_role"],
            node["risk_level"],
            node["policy_decision"],
            cap,
            node["title"],
        )
    console.print(steps)


@task_app.command("plan")
def plan_task(
    ctx: typer.Context,
    objective: str,
    project_id: Annotated[str | None, typer.Option("--project", help="Optional project ID to link.")] = None,
    include_preferences: Annotated[bool, typer.Option("--include-preferences", help="Explicitly include personal preferences in planning context.")] = False,
    include_project_memory: Annotated[bool, typer.Option("--include-project-memory", help="Explicitly include project memories in planning context.")] = False,
) -> None:
    """Create a task and ask the Supervisor to produce a policy-checked DAG plan."""
    payload = {
        "objective": objective,
        "project_id": project_id,
        "include_personal_preferences": include_preferences,
        "include_project_memory": include_project_memory,
    }
    detail = request(ctx, "POST", "/api/v1/tasks/plan", json=payload, timeout=60).json()
    task = detail["task"]
    console.print(f"[green]Planned[/green] {task['id']}: {task['title']}")
    _render_plan_detail(detail)
    approvals = detail.get("approvals_created", [])
    if approvals:
        console.print(f"[yellow]{len(approvals)} approval request(s) queued in the approval inbox.[/yellow]")


@task_app.command("execute")
def execute_task(ctx: typer.Context, task_id: str) -> None:
    """Run or resume a planned task DAG via specialist agents and the Tool Broker."""
    encoded_id = quote(task_id, safe="")
    result = request(ctx, "POST", f"/api/v1/tasks/{encoded_id}/execute", timeout=120).json()
    console.print(f"[green]{result['status'].upper()}[/green] {result['task_id']}: {result['detail']}")


@agent_app.command("manifests")
def list_agent_manifests(ctx: typer.Context) -> None:
    """Show all specialist agent manifests and allowed tool boundaries."""
    manifests = request(ctx, "GET", "/api/v1/agents/manifests").json()
    table = Table(title="M.A.R.S specialist agents")
    table.add_column("ID", style="dim")
    table.add_column("Name")
    table.add_column("Role")
    table.add_column("Max Auto Risk")
    table.add_column("Health")
    for item in manifests:
        table.add_row(item["id"], item["name"], item["role"], item["max_risk_autonomous"], item["health"])
    console.print(table)


@tools_app.command("list")
def list_tools(ctx: typer.Context) -> None:
    """List tools registered in the policy-enforced Tool Broker."""
    tools = request(ctx, "GET", "/api/v1/tools").json()
    table = Table(title="M.A.R.S Tool Broker")
    table.add_column("Tool")
    table.add_column("Connector")
    table.add_column("Risk")
    table.add_column("Source")
    table.add_column("Description", max_width=52)
    for item in tools:
        table.add_row(item["name"], item["connector_id"], item["risk_level"], item["source"], item["description"])
    console.print(table)


@extension_app.command("list")
def list_extensions(ctx: typer.Context) -> None:
    """Show verified open-source extension catalog and proposals."""
    items = request(ctx, "GET", "/api/v1/extensions/catalog").json()
    table = Table(title="Verified extensions")
    table.add_column("ID", style="dim")
    table.add_column("Name")
    table.add_column("License")
    table.add_column("Installed")
    table.add_column("Install command", max_width=44)
    for item in items:
        table.add_row(item["id"], item["name"], item["license"], "yes" if item["installed_locally"] else "no", item["install_command"])
    console.print(table)


@mcp_app.command("list")
def list_mcp_servers(ctx: typer.Context) -> None:
    """List registered isolated MCP stdio servers."""
    servers = request(ctx, "GET", "/api/v1/mcp/servers").json()
    if not servers:
        console.print("No MCP servers registered yet.")
        return
    table = Table(title="MCP servers")
    table.add_column("ID", style="dim")
    table.add_column("Name")
    table.add_column("Status")
    table.add_column("Tools")
    table.add_column("Risk")
    for s in servers:
        table.add_row(s["id"], s["name"], s["status"], str(s["tools_count"]), s["default_risk_level"])
    console.print(table)


@research_app.command("run")
def run_research(ctx: typer.Context, query: str) -> None:
    """Run an academic research query (arXiv + Crossref) with citation verification."""
    finding = request(ctx, "POST", "/api/v1/research", json={"query": query}, timeout=60).json()
    console.print(f"[green]Saved[/green] {finding['id']}: {finding['title']}")
    console.print(f"Sources: {len(finding['sources'])} · Verified citations: {len(finding['verified_citations'])} · Unverified: {len(finding['unverified_citations'])}")
    console.print(finding["summary_markdown"][:1200])


@app.command("search")
def search_fts(ctx: typer.Context, query: str) -> None:
    """Search memories, research reports, and creative briefs using SQLite FTS5."""
    from urllib.parse import quote as _quote

    payload = request(ctx, "GET", f"/api/v1/search?q={_quote(query)}").json()
    results = payload.get("results", [])
    if not results:
        console.print("No matches found.")
        return
    table = Table(title=f"Search: {query}")
    table.add_column("Kind")
    table.add_column("Title")
    table.add_column("Snippet", max_width=60)
    for row in results:
        table.add_row(row["kind"], row["title"], row["snippet"])
    console.print(table)


@voice_app.command("voices")
def list_voices(ctx: typer.Context) -> None:
    """List installed macOS voices with the recommended JARVIS British voice."""
    catalog = request(ctx, "GET", "/api/v1/voice/voices").json()
    console.print(f"Engine: {catalog['engine']} · Recommended: [bold]{catalog.get('recommended_voice') or 'browser default'}[/bold] ({catalog['recommended_locale']})")
    console.print(catalog["note"])


@app.command("briefing")
def morning_briefing(ctx: typer.Context, speak: Annotated[bool, typer.Option("--speak", help="Play locally via macOS JARVIS voice.")] = False) -> None:
    """Generate the M.A.R.S morning briefing from live host state."""
    result = request(ctx, "POST", "/api/v1/briefing", timeout=30).json()
    console.print(f"[bold]Briefing[/bold] ({result['provider']})")
    console.print(result["spoken_text"])
    if speak:
        import shutil as _shutil
        import subprocess as _sp
        import tempfile as _tf
        from pathlib import Path as _Path

        resp = request(ctx, "POST", "/api/v1/voice/speak", json={"text": result["spoken_text"]}, timeout=25)
        if _shutil.which("afplay"):
            with _tf.NamedTemporaryFile(suffix=".wav", delete=False) as fp:
                fp.write(resp.content)
                temp_wav = _Path(fp.name)
            try:
                _sp.run(["afplay", str(temp_wav)], check=False)
            finally:
                temp_wav.unlink(missing_ok=True)


@app.command("metrics")
def metrics(ctx: typer.Context) -> None:
    """Show local observability metrics across tasks, agents, tools, and knowledge."""
    data = request(ctx, "GET", "/api/v1/metrics").json()
    table = Table(title="M.A.R.S metrics", show_header=False)
    table.add_row("Tasks", f"{data['tasks']['total']} (completion rate: {data['tasks']['completion_rate']*100:.0f}%)")
    table.add_row("Agent runs", f"{data['agent_runs']['total']} ({data['agent_runs']['succeeded']} ok, {data['agent_runs']['failed']} failed, avg {data['agent_runs']['avg_duration_ms']} ms)")
    table.add_row("Tool calls", f"{data['tool_calls']['total']} ({data['tool_calls']['succeeded']} ok, {data['tool_calls']['blocked']} blocked, {data['tool_calls']['failed']} failed)")
    table.add_row("Knowledge", f"{data['knowledge']['research_reports']} research · {data['knowledge']['creative_briefs']} briefs · {data['knowledge']['generated_assets']} assets")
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
