from __future__ import annotations

from typing import Annotated, Any

import httpx
import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(help="Inspect and submit tasks to the local M.A.R.S instance.")
task_app = typer.Typer(help="List or create local M.A.R.S tasks.")
app.add_typer(task_app, name="task")
console = Console()


@app.callback()
def configure(
    ctx: typer.Context,
    api_url: Annotated[str, typer.Option(envvar="MARS_API_BASE_URL", help="Local M.A.R.S API base URL.")] = "http://127.0.0.1:8000",
) -> None:
    ctx.ensure_object(dict)
    ctx.obj["api_url"] = api_url.rstrip("/")


def request(ctx: typer.Context, method: str, path: str, **kwargs: Any) -> httpx.Response:
    url = ctx.obj["api_url"] + path
    try:
        response = httpx.request(method, url, timeout=5, **kwargs)
        response.raise_for_status()
        return response
    except httpx.HTTPError as exc:
        console.print(f"[red]M.A.R.S API unavailable:[/red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command()
def status(ctx: typer.Context) -> None:
    """Show the local API health state."""
    payload = request(ctx, "GET", "/health").json()
    console.print(f"[green]●[/green] {payload['service']} · {payload['status']} · {ctx.obj['api_url']}")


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


@task_app.command("add")
def add_task(ctx: typer.Context, objective: str) -> None:
    """Save an objective to the local task queue."""
    task = request(ctx, "POST", "/api/v1/tasks", json={"objective": objective}).json()
    console.print(f"[green]Saved[/green] {task['id']}: {task['title']}")
    console.print("Execution services are not connected yet.")
