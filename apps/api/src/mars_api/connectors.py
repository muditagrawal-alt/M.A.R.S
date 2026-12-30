from __future__ import annotations

import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import subprocess
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from pydantic import BaseModel

from mars_api.policy import RiskLevel
from mars_api.tool_broker import ToolBroker, ToolDefinition
from mars_api.voice import synthesize_jarvis_wav


class ConnectorInfo(BaseModel):
    id: str
    name: str
    category: str
    status: str
    risk_level: RiskLevel
    auth_state: str
    scopes: list[str]
    tools: list[str]
    health: str
    version: str = "0.1.0"
    detail: str


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1
        elif tag_lower == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag_lower == "title":
            self._in_title = False
        elif tag_lower in {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr"}:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        self.text_parts.append(data)

    def result(self) -> tuple[str, str]:
        title = re.sub(r"\s+", " ", " ".join(self.title_parts)).strip()[:240]
        raw = "".join(self.text_parts)
        lines = [re.sub(r"\s+", " ", line).strip() for line in raw.splitlines()]
        clean = "\n".join(line for line in lines if line)
        return title, clean[:12_000]


def _resolve_contained(root: Path, relative_path: str) -> Path:
    root_resolved = root.resolve()
    root_resolved.mkdir(parents=True, exist_ok=True)
    cleaned = relative_path.strip().lstrip("/\\")
    if not cleaned:
        return root_resolved
    candidate = (root_resolved / cleaned).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError("Path escapes the allowed workspace directory.") from exc
    return candidate


def _is_forbidden_workspace_path(path: Path) -> bool:
    for part in path.parts:
        low = part.lower()
        if low == ".git" or low == ".env" or (low.startswith(".env.") and low != ".env.example"):
            return True
    return False


def _validate_public_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only public http:// or https:// URLs are permitted.")
    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise ValueError("Localhost and local network targets are blocked by SSRF policy.")
    try:
        infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError("Could not resolve host.") from exc
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        if (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_multicast
            or addr.is_reserved
            or addr.is_unspecified
        ):
            raise ValueError("Target resolves to a non-public IP address and is blocked by SSRF policy.")
    return url.strip()


class _SafeRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urljoin(req.full_url, newurl)
        _validate_public_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def safe_fetch_url(url: str, *, max_bytes: int = 1_000_000, timeout: float = 10.0) -> dict[str, Any]:
    validated = _validate_public_url(url)
    opener = build_opener(_SafeRedirectHandler())
    request = Request(
        validated,
        headers={"User-Agent": "MARS-Research/0.1 (+local-first personal assistant)"},
        method="GET",
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            content_type = (response.headers.get("Content-Type") or "").lower()
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raw = raw[:max_bytes]
            final_url = response.geturl()
            status = getattr(response, "status", 200)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Fetch failed: {exc}") from exc

    decoded = raw.decode("utf-8", errors="replace")
    if "html" in content_type or "<html" in decoded[:500].lower():
        parser = _TextExtractor()
        parser.feed(decoded)
        title, text = parser.result()
    else:
        title, text = urlparse(final_url).hostname or "", decoded[:12_000]
    return {
        "url": final_url,
        "status": status,
        "content_type": content_type,
        "title": title,
        "text": text,
        "untrusted_external_content": True,
    }


def _safe_run(args: list[str], *, cwd: Path | None = None, timeout: float = 15.0) -> tuple[int, str, str]:
    completed = subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        shell=False,
    )
    return completed.returncode, completed.stdout, completed.stderr


def register_builtin_connectors(
    broker: ToolBroker,
    *,
    data_dir: Path,
    project_root: Path,
) -> list[ConnectorInfo]:
    """Register all safe local connectors & optional API connectors through the Tool Broker."""
    workspace_dir = data_dir / "workspace"
    project_files_dir = data_dir / "project-files"
    assets_dir = data_dir / "assets"
    for directory in (workspace_dir, project_files_dir, assets_dir):
        directory.mkdir(parents=True, exist_ok=True)

    # --- 1. Sandboxed Local Filesystem ---
    def fs_list(args: dict[str, Any]) -> dict[str, Any]:
        rel = str(args.get("path") or "")
        target = _resolve_contained(workspace_dir, rel)
        if not target.exists():
            return {"path": rel, "entries": []}
        entries = []
        for child in sorted(target.iterdir())[:200]:
            stat = child.stat()
            entries.append(
                {
                    "name": child.name,
                    "is_dir": child.is_dir(),
                    "size_bytes": stat.st_size,
                }
            )
        return {"root": "workspace", "path": rel, "entries": entries}

    def fs_read_text(args: dict[str, Any]) -> dict[str, Any]:
        rel = str(args.get("path") or "").strip()
        if not rel:
            raise ValueError("path is required.")
        target = _resolve_contained(workspace_dir, rel)
        if _is_forbidden_workspace_path(target):
            raise ValueError("Deleting .env or .git paths inside the workspace is blocked by policy.")
        if not target.is_file():
            raise FileNotFoundError(f"Workspace file not found: {rel}")
        data = target.read_bytes()[:65_536]
        return {"path": rel, "content": data.decode("utf-8", errors="replace"), "truncated": target.stat().st_size > 65_536}

    def fs_write_draft(args: dict[str, Any]) -> dict[str, Any]:
        rel = str(args.get("path") or "").strip()
        content = str(args.get("content") or "")
        if not rel:
            raise ValueError("path is required.")
        if len(content.encode("utf-8")) > 512_000:
            raise ValueError("Draft file exceeds 512 KB limit.")
        target = _resolve_contained(workspace_dir, rel)
        if _is_forbidden_workspace_path(target):
            raise ValueError("Writing .env or .git paths inside the workspace is blocked by policy.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"path": rel, "size_bytes": target.stat().st_size, "saved": True}

    def fs_delete(args: dict[str, Any]) -> dict[str, Any]:
        rel = str(args.get("path") or "").strip()
        if not rel:
            raise ValueError("path is required.")
        target = _resolve_contained(workspace_dir, rel)
        if _is_forbidden_workspace_path(target):
            raise ValueError("Deleting .env or .git paths inside the workspace is blocked by policy.")
        if not target.is_file():
            raise FileNotFoundError(f"Workspace file not found: {rel}")
        target.unlink()
        return {"path": rel, "deleted": True}

    broker.register(
        ToolDefinition(
            name="fs_list",
            connector_id="local_filesystem",
            description="List files inside the sandboxed M.A.R.S workspace directory.",
            risk_level="R0",
            input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
        ),
        fs_list,
    )
    broker.register(
        ToolDefinition(
            name="fs_read_text",
            connector_id="local_filesystem",
            description="Read a UTF-8 text file inside the sandboxed M.A.R.S workspace.",
            risk_level="R0",
            input_schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        ),
        fs_read_text,
    )
    broker.register(
        ToolDefinition(
            name="fs_write_draft",
            connector_id="local_filesystem",
            description="Create or update a draft file inside the sandboxed M.A.R.S workspace (max 512 KB).",
            risk_level="R2",
            input_schema={
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        ),
        fs_write_draft,
    )
    broker.register(
        ToolDefinition(
            name="fs_delete",
            connector_id="local_filesystem",
            description="Delete a file inside the sandboxed M.A.R.S workspace (requires R3 approval).",
            risk_level="R3",
            input_schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        ),
        fs_delete,
    )

    # --- 2. Read-only Local Git Connector ---
    def git_status(_args: dict[str, Any]) -> dict[str, Any]:
        code, out, err = _safe_run(["git", "status", "--short", "--branch"], cwd=project_root)
        if code != 0:
            raise RuntimeError(err.strip() or "git status failed")
        return {"repo": str(project_root.name), "status": out.strip()[:8000]}

    def git_log(args: dict[str, Any]) -> dict[str, Any]:
        limit = max(1, min(int(args.get("limit") or 15), 50))
        code, out, err = _safe_run(
            ["git", "log", f"-n{limit}", "--oneline", "--decorate"], cwd=project_root
        )
        if code != 0:
            raise RuntimeError(err.strip() or "git log failed")
        return {"repo": str(project_root.name), "commits": [line for line in out.splitlines() if line.strip()]}

    def git_diff(args: dict[str, Any]) -> dict[str, Any]:
        staged = bool(args.get("staged", False))
        cmd = ["git", "diff", "--stat"]
        if staged:
            cmd.append("--cached")
        code, out, err = _safe_run(cmd, cwd=project_root)
        if code != 0:
            raise RuntimeError(err.strip() or "git diff failed")
        return {"repo": str(project_root.name), "staged": staged, "diff_stat": out.strip()[:8000]}

    def git_branches(_args: dict[str, Any]) -> dict[str, Any]:
        code, out, err = _safe_run(["git", "branch", "--list"], cwd=project_root)
        if code != 0:
            raise RuntimeError(err.strip() or "git branch failed")
        return {"branches": [line.strip() for line in out.splitlines() if line.strip()]}

    git_available = bool(shutil.which("git")) and (project_root / ".git").exists()
    if git_available:
        broker.register(
            ToolDefinition(name="git_status", connector_id="local_git", description="Read-only Git status for the active M.A.R.S repository.", risk_level="R0", input_schema={"type": "object", "properties": {}}),
            git_status,
        )
        broker.register(
            ToolDefinition(name="git_log", connector_id="local_git", description="Read-only recent Git commit history.", risk_level="R0", input_schema={"type": "object", "properties": {"limit": {"type": "integer"}}}),
            git_log,
        )
        broker.register(
            ToolDefinition(name="git_diff", connector_id="local_git", description="Read-only Git diff summary.", risk_level="R0", input_schema={"type": "object", "properties": {"staged": {"type": "boolean"}}}),
            git_diff,
        )
        broker.register(
            ToolDefinition(name="git_branches", connector_id="local_git", description="List local Git branches.", risk_level="R0", input_schema={"type": "object", "properties": {}}),
            git_branches,
        )

    # --- 3. Local Media / FFmpeg Connector (Phase 10 montage demo!) ---
    def _resolve_media_path(raw_path: str) -> Path:
        cleaned = raw_path.strip()
        if cleaned.startswith("project-files/"):
            return _resolve_contained(project_files_dir, cleaned.removeprefix("project-files/"))
        if cleaned.startswith("assets/"):
            return _resolve_contained(assets_dir, cleaned.removeprefix("assets/"))
        return _resolve_contained(workspace_dir, cleaned)

    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")

    def media_inspect(args: dict[str, Any]) -> dict[str, Any]:
        if not ffprobe_bin:
            raise RuntimeError("ffprobe is not installed on this host.")
        source = _resolve_media_path(str(args.get("path") or ""))
        if not source.is_file():
            raise FileNotFoundError(f"Media file not found: {source.name}")
        code, out, err = _safe_run(
            [
                ffprobe_bin,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(source),
            ],
            timeout=15,
        )
        if code != 0:
            raise RuntimeError(err.strip() or "ffprobe inspection failed.")
        payload = json.loads(out or "{}")
        fmt = payload.get("format", {})
        streams = [
            {
                "codec_type": s.get("codec_type"),
                "codec_name": s.get("codec_name"),
                "width": s.get("width"),
                "height": s.get("height"),
                "duration": s.get("duration"),
            }
            for s in payload.get("streams", [])[:8]
        ]
        return {
            "filename": source.name,
            "format_name": fmt.get("format_name"),
            "duration_seconds": fmt.get("duration"),
            "size_bytes": fmt.get("size"),
            "streams": streams,
        }

    def media_extract_thumbnail(args: dict[str, Any]) -> dict[str, Any]:
        if not ffmpeg_bin:
            raise RuntimeError("ffmpeg is not installed on this host.")
        source = _resolve_media_path(str(args.get("path") or ""))
        if not source.is_file():
            raise FileNotFoundError(f"Media file not found: {source.name}")
        second = max(0.0, min(float(args.get("timestamp_seconds") or 0.5), 3600.0))
        out_name = f"thumb-{uuid4().hex[:10]}.jpg"
        out_path = assets_dir / out_name
        code, _out, err = _safe_run(
            [
                ffmpeg_bin,
                "-y",
                "-ss",
                f"{second:.2f}",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-vf",
                "scale=640:-2",
                str(out_path),
            ],
            timeout=30,
        )
        if code != 0 or not out_path.is_file():
            raise RuntimeError(err.strip()[-300:] or "Thumbnail extraction failed.")
        return {"asset_filename": out_name, "asset_path": f"assets/{out_name}", "size_bytes": out_path.stat().st_size}

    def media_render_montage(args: dict[str, Any]) -> dict[str, Any]:
        if not ffmpeg_bin:
            raise RuntimeError("ffmpeg is not installed on this host.")
        raw_paths = args.get("paths") or []
        if not isinstance(raw_paths, list) or not raw_paths:
            raise ValueError("Provide 1 to 20 workspace/project-files image paths.")
        seconds_per_slide = max(1.0, min(float(args.get("seconds_per_slide") or 2.0), 10.0))
        sources: list[Path] = []
        for raw in raw_paths[:20]:
            candidate = _resolve_media_path(str(raw))
            if not candidate.is_file():
                raise FileNotFoundError(f"Source file not found: {raw}")
            sources.append(candidate)

        out_name = f"montage-{uuid4().hex[:10]}.mp4"
        out_path = assets_dir / out_name
        # Build safe filter_complex normalizing every input to 1280x720@24fps
        cmd: list[str] = [ffmpeg_bin, "-y"]
        filters: list[str] = []
        concat_inputs: list[str] = []
        for idx, src in enumerate(sources):
            ext = src.suffix.lower()
            if ext in {".png", ".jpg", ".jpeg", ".webp"}:
                cmd.extend(["-loop", "1", "-t", f"{seconds_per_slide:.2f}", "-i", str(src)])
            else:
                cmd.extend(["-t", f"{seconds_per_slide:.2f}", "-i", str(src)])
            filters.append(
                f"[{idx}:v]scale=1280:720:force_original_aspect_ratio=decrease,"
                f"pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=#252a26,setsar=1,fps=24,format=yuv420p[v{idx}]"
            )
            concat_inputs.append(f"[v{idx}]")
        filter_complex = ";".join(filters) + f";{''.join(concat_inputs)}concat=n={len(sources)}:v=1:a=0[vout]"
        cmd.extend(
            [
                "-filter_complex",
                filter_complex,
                "-map",
                "[vout]",
                "-movflags",
                "+faststart",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "24",
                str(out_path),
            ]
        )
        code, _out, err = _safe_run(cmd, timeout=90)
        if code != 0 or not out_path.is_file():
            out_path.unlink(missing_ok=True)
            raise RuntimeError(err.strip()[-400:] or "FFmpeg montage render failed.")
        return {
            "asset_filename": out_name,
            "asset_path": f"assets/{out_name}",
            "clip_count": len(sources),
            "duration_seconds": round(len(sources) * seconds_per_slide, 2),
            "size_bytes": out_path.stat().st_size,
        }

    if ffmpeg_bin or ffprobe_bin:
        broker.register(
            ToolDefinition(name="media_inspect", connector_id="local_media_ffmpeg", description="Inspect audio/video/image metadata using ffprobe inside workspace or project-files.", risk_level="R0", input_schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}),
            media_inspect,
        )
        broker.register(
            ToolDefinition(name="media_extract_thumbnail", connector_id="local_media_ffmpeg", description="Extract a JPEG preview thumbnail into local assets using FFmpeg.", risk_level="R1", input_schema={"type": "object", "properties": {"path": {"type": "string"}, "timestamp_seconds": {"type": "number"}}, "required": ["path"]}),
            media_extract_thumbnail,
        )
        broker.register(
            ToolDefinition(name="media_render_montage", connector_id="local_media_ffmpeg", description="Render a real 1280x720 MP4 preview montage from workspace/project images or clips using FFmpeg.", risk_level="R1", input_schema={"type": "object", "properties": {"paths": {"type": "array", "items": {"type": "string"}}, "seconds_per_slide": {"type": "number"}}, "required": ["paths"]}),
            media_render_montage,
        )

    # --- 4. Native macOS Helper Connector ---
    def macos_system_info(_args: dict[str, Any]) -> dict[str, Any]:
        disk = shutil.disk_usage("/")
        info: dict[str, Any] = {
            "os": platform.system(),
            "release": platform.release(),
            "arch": platform.machine(),
            "cpu_count": os.cpu_count(),
            "disk_total_gb": round(disk.total / (1024 ** 3), 1),
            "disk_free_gb": round(disk.free / (1024 ** 3), 1),
        }
        if platform.system() == "Darwin":
            code, mem_out, _ = _safe_run(["sysctl", "-n", "hw.memsize"], timeout=3)
            if code == 0 and mem_out.strip().isdigit():
                info["memory_total_gb"] = round(int(mem_out.strip()) / (1024 ** 3), 1)
            code_b, batt_out, _ = _safe_run(["pmset", "-g", "batt"], timeout=3)
            if code_b == 0:
                info["power"] = " ".join(batt_out.splitlines()[:2]).strip()[:160]
        return info

    def macos_notify(args: dict[str, Any]) -> dict[str, Any]:
        if platform.system() != "Darwin" or not shutil.which("osascript"):
            raise RuntimeError("Native notifications are only supported on macOS.")
        message = str(args.get("message") or "").strip()[:240]
        title = str(args.get("title") or "M.A.R.S").strip()[:80]
        if not message:
            raise ValueError("message is required.")
        # Pass message & title via argv so AppleScript cannot be injected.
        code, _, err = _safe_run(
            [
                "osascript",
                "-e",
                "on run argv",
                "-e",
                "display notification (item 1 of argv) with title (item 2 of argv)",
                "-e",
                "end run",
                "--",
                message,
                title,
            ],
            timeout=5,
        )
        if code != 0:
            raise RuntimeError(err.strip() or "Notification failed.")
        return {"sent": True, "title": title}

    def jarvis_speak(args: dict[str, Any]) -> dict[str, Any]:
        text = str(args.get("text") or "").strip()
        rate = int(args.get("rate_wpm") or 178)
        wav_bytes, used_voice = synthesize_jarvis_wav(text, voice=args.get("voice"), rate_wpm=rate)
        out_name = f"voice-{uuid4().hex[:10]}.wav"
        (assets_dir / out_name).write_bytes(wav_bytes)
        return {"asset_filename": out_name, "asset_path": f"assets/{out_name}", "voice": used_voice, "size_bytes": len(wav_bytes)}

    broker.register(
        ToolDefinition(name="macos_system_info", connector_id="local_macos", description="Read local macOS hardware, memory, disk, and power telemetry.", risk_level="R0", input_schema={"type": "object", "properties": {}}),
        macos_system_info,
    )
    if platform.system() == "Darwin":
        broker.register(
            ToolDefinition(name="macos_notify", connector_id="local_macos", description="Send a native macOS notification banner.", risk_level="R1", input_schema={"type": "object", "properties": {"title": {"type": "string"}, "message": {"type": "string"}}, "required": ["message"]}),
            macos_notify,
        )
        broker.register(
            ToolDefinition(name="jarvis_speak", connector_id="local_macos", description="Synthesize speech in the calm British JARVIS-style voice to a local WAV asset.", risk_level="R1", input_schema={"type": "object", "properties": {"text": {"type": "string"}, "voice": {"type": "string"}, "rate_wpm": {"type": "integer"}}, "required": ["text"]}),
            jarvis_speak,
        )

    # --- 5. SSRF-Hardened Web Fetch ---
    broker.register(
        ToolDefinition(name="web_fetch_text", connector_id="web_fetch_research", description="Fetch and extract clean text from a public HTTP/HTTPS page with SSRF protection.", risk_level="R0", input_schema={"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}),
        lambda args: safe_fetch_url(str(args.get("url") or "")),
    )

    # --- 6. Optional Official GitHub Read-Only Connector ---
    github_token = os.getenv("GITHUB_TOKEN", "").strip()
    if github_token:
        def github_list_repos(args: dict[str, Any]) -> dict[str, Any]:
            limit = max(1, min(int(args.get("limit") or 10), 30))
            req = Request(
                f"https://api.github.com/user/repos?sort=updated&per_page={limit}",
                headers={
                    "Authorization": f"Bearer {github_token}",
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "mars-local-api/0.1",
                },
            )
            with build_opener().open(req, timeout=10) as resp:
                data = json.load(resp)
            return {
                "repos": [
                    {"full_name": r.get("full_name"), "private": r.get("private"), "url": r.get("html_url")}
                    for r in data
                ]
            }

        broker.register(
            ToolDefinition(name="github_list_repos", connector_id="github", description="List repositories accessible to the configured GITHUB_TOKEN (read-only).", risk_level="R0", input_schema={"type": "object", "properties": {"limit": {"type": "integer"}}}),
            github_list_repos,
        )

    now = datetime.now(UTC).isoformat()
    connectors = [
        ConnectorInfo(
            id="local_filesystem",
            name="Sandboxed Workspace Files",
            category="system",
            status="connected",
            risk_level="R2",
            auth_state="local_sandbox",
            scopes=["workspace:read", "workspace:write", "workspace:delete_with_approval"],
            tools=["fs_list", "fs_read_text", "fs_write_draft", "fs_delete"],
            health="healthy",
            detail=f"Strictly confined to {workspace_dir}; fs_delete requires R3 approval.",
        ),
        ConnectorInfo(
            id="local_git",
            name="Local Git Inspector",
            category="development",
            status="connected" if git_available else "unavailable",
            risk_level="R0",
            auth_state="local_repo",
            scopes=["repo:read"],
            tools=["git_status", "git_log", "git_diff", "git_branches"] if git_available else [],
            health="healthy" if git_available else "unavailable",
            detail="Read-only repository inspection and diff stat.",
        ),
        ConnectorInfo(
            id="local_media_ffmpeg",
            name="FFmpeg Media Studio",
            category="creative",
            status="connected" if (ffmpeg_bin or ffprobe_bin) else "missing",
            risk_level="R1",
            auth_state="local_binary",
            scopes=["media:inspect", "media:render_preview"],
            tools=["media_inspect", "media_extract_thumbnail", "media_render_montage"] if (ffmpeg_bin or ffprobe_bin) else [],
            health="healthy" if (ffmpeg_bin or ffprobe_bin) else "missing",
            detail="Inspects media metadata, extracts thumbnails, and renders local MP4 preview montages.",
        ),
        ConnectorInfo(
            id="local_macos",
            name="macOS Native Helper",
            category="system",
            status="connected",
            risk_level="R1",
            auth_state="local_os",
            scopes=["system:telemetry", "notifications:send", "speech:synthesize"],
            tools=["macos_system_info", "macos_notify", "jarvis_speak"] if platform.system() == "Darwin" else ["macos_system_info"],
            health="healthy",
            detail=f"Native host telemetry, safe notifications, and British JARVIS-style voice ({now[:10]}).",
        ),
        ConnectorInfo(
            id="web_fetch_research",
            name="SSRF-Safe Web Research Fetcher",
            category="research",
            status="connected",
            risk_level="R0",
            auth_state="public_web",
            scopes=["web:read_public"],
            tools=["web_fetch_text"],
            health="healthy",
            detail="Fetches public HTTP/HTTPS pages while blocking private/loopback/metadata IPs.",
        ),
        ConnectorInfo(
            id="github",
            name="GitHub",
            category="development",
            status="connected" if github_token else "not_connected",
            risk_level="R0",
            auth_state="token_configured" if github_token else "missing_token",
            scopes=["repo:read"] if github_token else [],
            tools=["github_list_repos"] if github_token else [],
            health="healthy" if github_token else "not_configured",
            detail="Set GITHUB_TOKEN in .env.local to enable read-only repository discovery." if not github_token else "Connected via GITHUB_TOKEN (read-only).",
        ),
        ConnectorInfo(id="google_calendar", name="Google Calendar", category="productivity", status="not_connected", risk_level="R3", auth_state="oauth_required", scopes=[], tools=[], health="not_configured", detail="Events, availability, and approved scheduling (requires OAuth 2.0 setup)."),
        ConnectorInfo(id="gmail", name="Gmail", category="communication", status="not_connected", risk_level="R3", auth_state="oauth_required", scopes=[], tools=[], health="not_configured", detail="Search, read, draft, and approval-gated sending (requires OAuth 2.0 setup)."),
        ConnectorInfo(id="slack", name="Slack", category="communication", status="not_connected", risk_level="R3", auth_state="oauth_required", scopes=[], tools=[], health="not_configured", detail="Authorised channels, threads, and approved replies."),
        ConnectorInfo(id="discord", name="Discord", category="communication", status="not_connected", risk_level="R3", auth_state="bot_token_required", scopes=[], tools=[], health="not_configured", detail="Permitted channels, threads, and messages."),
        ConnectorInfo(id="notion", name="Notion", category="productivity", status="not_connected", risk_level="R2", auth_state="oauth_required", scopes=[], tools=[], health="not_configured", detail="Pages, documentation, and database lookups."),
        ConnectorInfo(id="framer", name="Framer", category="design", status="not_connected", risk_level="R3", auth_state="api_required", scopes=[], tools=[], health="not_configured", detail="Site projects, CMS content, previews, and publishing."),
        ConnectorInfo(id="whatsapp_business", name="WhatsApp Business Platform", category="communication", status="not_connected", risk_level="R3", auth_state="business_api_required", scopes=[], tools=[], health="not_configured", detail="Official Business Platform only; personal WhatsApp automation is not assumed."),
    ]
    return connectors
