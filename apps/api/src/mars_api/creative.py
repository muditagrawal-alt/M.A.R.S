from __future__ import annotations

import html
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from pydantic import BaseModel, Field

from mars_api.policy import wrap_untrusted_data


class CreativeBriefRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    project_id: str | None = Field(default=None, max_length=80)
    include_personal_preferences: bool = False
    generate_svg_concept: bool = True


class CreativeBriefRecord(BaseModel):
    id: str
    project_id: str | None = None
    title: str
    brief: dict[str, Any]
    asset_id: str | None = None
    asset_filename: str | None = None
    provider: str
    model: str
    created_at: str


class GeneratedAssetRecord(BaseModel):
    id: str
    project_id: str | None = None
    kind: str
    filename: str
    media_type: str
    size_bytes: int
    description: str
    created_at: str


CREATIVE_BRIEF_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "title",
        "concept_summary",
        "design_principles",
        "palette",
        "typography",
        "deliverables",
        "storyboard_steps",
    ],
    "properties": {
        "title": {"type": "string"},
        "concept_summary": {"type": "string"},
        "design_principles": {"type": "array", "items": {"type": "string"}},
        "palette": {
            "type": "array",
            "minItems": 3,
            "maxItems": 5,
            "items": {"type": "string"},
        },
        "typography": {"type": "string"},
        "deliverables": {"type": "array", "items": {"type": "string"}},
        "storyboard_steps": {"type": "array", "items": {"type": "string"}},
    },
}


def _safe_hex_color(raw: str, fallback: str) -> str:
    match = re.search(r"#[0-9a-fA-F]{6}\b", raw)
    return match.group(0) if match else fallback


def _render_concept_svg(title: str, palette: list[str]) -> str:
    bg = _safe_hex_color(palette[0] if len(palette) > 0 else "", "#252a26")
    accent = _safe_hex_color(palette[1] if len(palette) > 1 else "", "#adc49d")
    warm = _safe_hex_color(palette[2] if len(palette) > 2 else "", "#f4f3ee")
    safe_title = html.escape(title[:36])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360" width="640" height="360">'
        f'<rect width="640" height="360" fill="{bg}"/>'
        f'<circle cx="320" cy="166" r="96" fill="none" stroke="{accent}" stroke-width="1.5" opacity="0.45"/>'
        f'<ellipse cx="320" cy="166" rx="146" ry="52" transform="rotate(-24 320 166)" fill="none" stroke="{accent}" stroke-width="1.5" opacity="0.7"/>'
        f'<ellipse cx="320" cy="166" rx="52" ry="132" transform="rotate(-24 320 166)" fill="none" stroke="{warm}" stroke-width="1" opacity="0.35"/>'
        f'<circle cx="320" cy="166" r="10" fill="{warm}"/>'
        f'<circle cx="430" cy="118" r="5" fill="{accent}"/>'
        f'<text x="320" y="308" text-anchor="middle" fill="{warm}" font-family="Georgia, serif" font-size="22" letter-spacing="2">{safe_title}</text>'
        f'<text x="320" y="330" text-anchor="middle" fill="{accent}" font-family="sans-serif" font-size="9" letter-spacing="3">M.A.R.S ORIGINAL CONCEPT</text>'
        f'</svg>'
    )


def generate_creative_brief(
    payload: CreativeBriefRequest,
    *,
    data_dir: Path,
    connect_db: Callable[[], sqlite3.Connection],
    model_invoke: Callable[..., Any],
    audit_recorder: Callable[..., Any],
) -> CreativeBriefRecord:
    prefs_block = ""
    if payload.include_personal_preferences:
        with connect_db() as connection:
            rows = connection.execute(
                "SELECT text FROM personal_memories ORDER BY updated_at DESC LIMIT 12"
            ).fetchall()
        if rows:
            prefs_block = wrap_untrusted_data(
                "PERSONAL_PREFERENCES",
                "\n".join(f"- {r['text']}" for r in rows),
            )

    prompt_parts = [
        "You are the M.A.R.S Creative Intelligence Engine. Produce an original, cohesive creative brief.",
        "Derive general principles only; never copy protected brand assets. Return palette entries with 6-digit hex colors (e.g. '#252a26 charcoal').",
        wrap_untrusted_data("CREATIVE_REQUEST", payload.prompt),
    ]
    if prefs_block:
        prompt_parts.append(prefs_block)

    generation = model_invoke(
        prompt="\n\n".join(prompt_parts),
        requested_max_output_tokens=1024,
        response_schema=CREATIVE_BRIEF_SCHEMA,
        purpose="general",
    )
    brief_data = generation.structured_data or json.loads(generation.text)
    brief_id = "BRF-" + uuid4().hex[:12].upper()
    title = str(brief_data.get("title") or payload.prompt[:80])[:120]
    now = datetime.now(UTC).isoformat()

    asset_id: str | None = None
    asset_filename: str | None = None
    if payload.generate_svg_concept:
        assets_dir = data_dir / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        asset_id = "AST-" + uuid4().hex[:10].upper()
        asset_filename = f"{asset_id}.svg"
        svg_text = _render_concept_svg(title, list(brief_data.get("palette") or []))
        svg_bytes = svg_text.encode("utf-8")
        (assets_dir / asset_filename).write_bytes(svg_bytes)

    with connect_db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if payload.project_id:
            if connection.execute("SELECT id FROM projects WHERE id = ?", (payload.project_id,)).fetchone() is None:
                raise LookupError("Project not found.")
        if asset_id and asset_filename:
            connection.execute(
                """
                INSERT INTO generated_assets
                    (id, project_id, kind, filename, media_type, size_bytes, description, storage_key, created_at)
                VALUES (?, ?, 'svg_concept', ?, 'image/svg+xml', ?, ?, ?, ?)
                """,
                (
                    asset_id,
                    payload.project_id,
                    asset_filename,
                    (data_dir / "assets" / asset_filename).stat().st_size,
                    f"Original concept mark for brief: {title}",
                    f"assets/{asset_filename}",
                    now,
                ),
            )
        connection.execute(
            """
            INSERT INTO creative_briefs
                (id, project_id, title, brief_json, asset_id, provider, model, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                brief_id,
                payload.project_id,
                title,
                json.dumps(brief_data),
                asset_id,
                generation.provider,
                generation.model,
                now,
            ),
        )
        audit_recorder(
            connection,
            event_type="creative.brief_created",
            actor="creative_agent",
            risk_level="R1",
            decision="created",
            summary=f"Created creative brief {brief_id}: {title}",
        )

    return CreativeBriefRecord(
        id=brief_id,
        project_id=payload.project_id,
        title=title,
        brief=brief_data,
        asset_id=asset_id,
        asset_filename=asset_filename,
        provider=generation.provider,
        model=generation.model,
        created_at=now,
    )


def build_morning_briefing(
    *,
    connect_db: Callable[[], sqlite3.Connection],
    model_invoke: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Assemble the Personal Executive morning briefing from live host state."""
    with connect_db() as connection:
        queued = connection.execute(
            "SELECT id, title, plan_status, risk_level FROM tasks WHERE status = 'queued' ORDER BY created_at DESC LIMIT 8"
        ).fetchall()
        approvals = connection.execute(
            "SELECT id, title, risk_level FROM approval_requests WHERE status = 'pending' ORDER BY created_at DESC LIMIT 8"
        ).fetchall()
        recent_audit = connection.execute(
            "SELECT event_type, summary, created_at FROM audit_events ORDER BY created_at DESC LIMIT 6"
        ).fetchall()
        projects = connection.execute(
            "SELECT COUNT(*) AS count FROM projects WHERE status = 'active'"
        ).fetchone()["count"]

    facts = {
        "queued_tasks": len(queued),
        "planned_tasks": sum(1 for r in queued if r["plan_status"] == "planned"),
        "pending_approvals": len(approvals),
        "active_projects": int(projects),
        "top_tasks": [f"{r['title']} ({r['risk_level'] or 'unplanned'})" for r in queued[:5]],
        "top_approvals": [f"{r['title']} ({r['risk_level'] or 'R3'})" for r in approvals[:5]],
        "recent_events": [f"{r['event_type']}: {r['summary']}" for r in recent_audit[:4]],
    }

    fallback_text = (
        f"Good day. M.A.R.S systems are online. You have {facts['queued_tasks']} queued task"
        f"{'s' if facts['queued_tasks'] != 1 else ''} "
        f"({facts['planned_tasks']} planned), {facts['pending_approvals']} pending approval"
        f"{'s' if facts['pending_approvals'] != 1 else ''}, and {facts['active_projects']} active project"
        f"{'s' if facts['active_projects'] != 1 else ''}."
    )
    if approvals:
        fallback_text += f" Priority review: {approvals[0]['title']}."

    spoken_text = fallback_text
    provider_used = "local_template"
    if model_invoke is not None:
        try:
            prompt = (
                "You are M.A.R.S delivering a concise, calm British JARVIS-style spoken morning briefing (under 75 words, plain prose, no markdown). "
                "Report only these exact live facts; never invent events or emails.\n\n"
                + json.dumps(facts, indent=2)
            )
            gen = model_invoke(prompt=prompt, requested_max_output_tokens=160, response_schema=None, purpose="general")
            if gen.text.strip():
                spoken_text = gen.text.strip()
                provider_used = f"{gen.provider} ({gen.model})"
        except Exception:
            pass

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "provider": provider_used,
        "spoken_text": spoken_text,
        "facts": facts,
    }
