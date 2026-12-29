from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any


def compute_observability_metrics(connection: sqlite3.Connection) -> dict[str, Any]:
    today = datetime.now(UTC).date().isoformat()
    task_counts = {
        row["status"]: int(row["count"])
        for row in connection.execute("SELECT status, COUNT(*) AS count FROM tasks GROUP BY status").fetchall()
    }
    total_tasks = sum(task_counts.values())
    completed_tasks = task_counts.get("complete", 0)

    node_counts = {
        row["status"]: int(row["count"])
        for row in connection.execute("SELECT status, COUNT(*) AS count FROM task_nodes GROUP BY status").fetchall()
    }
    run_row = connection.execute(
        """
        SELECT COUNT(*) AS total,
               COALESCE(SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END), 0) AS succeeded,
               COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed,
               COALESCE(AVG(CASE WHEN duration_ms > 0 THEN duration_ms END), 0) AS avg_ms
        FROM agent_runs
        """
    ).fetchone()
    tool_row = connection.execute(
        """
        SELECT COUNT(*) AS total,
               COALESCE(SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END), 0) AS succeeded,
               COALESCE(SUM(CASE WHEN status = 'blocked' THEN 1 ELSE 0 END), 0) AS blocked,
               COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed,
               COALESCE(AVG(CASE WHEN duration_ms > 0 THEN duration_ms END), 0) AS avg_ms
        FROM tool_calls
        """
    ).fetchone()
    approval_counts = {
        row["status"]: int(row["count"])
        for row in connection.execute("SELECT status, COUNT(*) AS count FROM approval_requests GROUP BY status").fetchall()
    }
    usage_by_provider = [
        dict(row)
        for row in connection.execute(
            """
            SELECT provider,
                   COUNT(*) AS requests,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM model_usage
            WHERE created_at >= ?
            GROUP BY provider
            ORDER BY total_tokens DESC
            """,
            (today,),
        ).fetchall()
    ]
    research_count = int(connection.execute("SELECT COUNT(*) AS c FROM research_findings").fetchone()["c"])
    brief_count = int(connection.execute("SELECT COUNT(*) AS c FROM creative_briefs").fetchone()["c"])
    asset_count = int(connection.execute("SELECT COUNT(*) AS c FROM generated_assets").fetchone()["c"])

    total_tool_calls = int(tool_row["total"] or 0)
    total_runs = int(run_row["total"] or 0)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "tasks": {
            "total": total_tasks,
            "by_status": task_counts,
            "completion_rate": round(completed_tasks / total_tasks, 3) if total_tasks else 0.0,
        },
        "nodes": node_counts,
        "agent_runs": {
            "total": total_runs,
            "succeeded": int(run_row["succeeded"] or 0),
            "failed": int(run_row["failed"] or 0),
            "avg_duration_ms": round(float(run_row["avg_ms"] or 0), 1),
        },
        "tool_calls": {
            "total": total_tool_calls,
            "succeeded": int(tool_row["succeeded"] or 0),
            "blocked": int(tool_row["blocked"] or 0),
            "failed": int(tool_row["failed"] or 0),
            "success_rate": round(int(tool_row["succeeded"] or 0) / total_tool_calls, 3) if total_tool_calls else 0.0,
            "avg_duration_ms": round(float(tool_row["avg_ms"] or 0), 1),
        },
        "approvals": approval_counts,
        "knowledge": {
            "research_reports": research_count,
            "creative_briefs": brief_count,
            "generated_assets": asset_count,
        },
        "model_usage_today": usage_by_provider,
    }
