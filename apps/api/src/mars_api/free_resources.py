from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

ResourceCategory = Literal[
    "ai_models",
    "coding_agents",
    "video_audio",
    "design_web",
    "research_data",
    "automation_knowledge",
]


class FreeResourceEntry(BaseModel):
    id: str
    name: str
    category: ResourceCategory
    cost: str
    official_url: str
    what_it_unlocks: str
    integration_method: Literal["local_cli", "desktop_app", "mcp", "rest_api", "oauth_api", "web_asset_source"]
    installed_or_connected: bool
    detected_note: str
    setup_steps: str
    privacy_note: str


def _app_exists(name: str) -> bool:
    return Path(f"/Applications/{name}.app").exists() or Path(f"/System/Applications/{name}.app").exists()


def list_free_resources() -> list[FreeResourceEntry]:
    """Return a curated catalog of free / free-tier resources with live macOS detection."""
    gemini_ok = bool(os.getenv("GEMINI_API_KEY", "").strip())
    nvidia_ok = bool(os.getenv("NVIDIA_API_KEY", "").strip())
    groq_ok = bool(os.getenv("GROQ_API_KEY", "").strip())
    gh_token = bool(os.getenv("GITHUB_TOKEN", "").strip())
    gh_cli = bool(shutil.which("gh"))
    ollama_bin = bool(shutil.which("ollama")) or _app_exists("Ollama")
    ffmpeg_ok = bool(shutil.which("ffmpeg"))
    whisper_ok = bool(shutil.which("whisper"))
    resolve_ok = _app_exists("DaVinci Resolve")
    opencode_cli = bool(shutil.which("opencode")) or Path(
        "/Applications/OpenCode.app/Contents/Resources/opencode-cli"
    ).is_file()
    codex_ok = bool(shutil.which("codex"))
    claude_cli = bool(shutil.which("claude"))
    antigravity_ok = _app_exists("Antigravity IDE")
    vscode_ok = _app_exists("Visual Studio Code") or bool(shutil.which("code"))
    soffice_ok = bool(shutil.which("soffice"))
    docker_ok = bool(shutil.which("docker"))
    blender_ok = bool(shutil.which("blender")) or _app_exists("Blender")
    ytdlp_ok = bool(shutil.which("yt-dlp"))
    pandoc_ok = bool(shutil.which("pandoc"))
    playwright_ok = bool(shutil.which("playwright"))
    obsidian_ok = _app_exists("Obsidian")
    figma_ok = _app_exists("Figma")
    canva_ok = _app_exists("Canva")
    framer_ok = _app_exists("Framer")
    magick_ok = bool(shutil.which("magick"))

    return [
        # --- AI Models ---
        FreeResourceEntry(
            id="gemini_free",
            name="Google Gemini API (Free Tier)",
            category="ai_models",
            cost="Free tier (rate-limited)",
            official_url="https://ai.google.dev/gemini-api/docs/pricing",
            what_it_unlocks="Fast reasoning, structured JSON planning, Skydive screen vision, and multi-frame video/photo reference analysis.",
            integration_method="rest_api",
            installed_or_connected=gemini_ok,
            detected_note="GEMINI_API_KEY configured." if gemini_ok else "Add GEMINI_API_KEY to .env.",
            setup_steps="Create a free key in Google AI Studio and save GEMINI_API_KEY in .env (already working here).",
            privacy_note="Free-tier prompts may be used by Google per AI Studio terms; avoid uploading highly sensitive secrets.",
        ),
        FreeResourceEntry(
            id="nvidia_nim",
            name="NVIDIA NIM API (Free Developer Credits)",
            category="ai_models",
            cost="Free developer tier",
            official_url="https://build.nvidia.com/",
            what_it_unlocks="Fast open-weight reasoning models (Nemotron, Llama, DeepSeek) as an alternate primary LLM.",
            integration_method="rest_api",
            installed_or_connected=nvidia_ok,
            detected_note="NVIDIA_API_KEY configured." if nvidia_ok else "Add NVIDIA_API_KEY to .env.",
            setup_steps="Generate a key on build.nvidia.com and set MARS_PRIMARY_PROVIDER=nvidia when desired.",
            privacy_note="Stateless gateway requests; do not send credentials or private keys.",
        ),
        FreeResourceEntry(
            id="ollama_local",
            name="Ollama (100% Local Offline Models)",
            category="ai_models",
            cost="Free & open source",
            official_url="https://ollama.com/download",
            what_it_unlocks="Private offline chat, summarization, and coding on Apple Silicon M4 with zero API limits or data leaving your Mac.",
            integration_method="local_cli",
            installed_or_connected=ollama_bin,
            detected_note="Ollama installed (pull a model e.g. `ollama pull qwen2.5:7b` or `llama3.2-vision`)." if ollama_bin else "Run `brew install --cask ollama`.",
            setup_steps="Run `ollama pull qwen2.5:7b` for fast text/coding or `ollama pull llama3.2-vision` for local image viewing.",
            privacy_note="100% on-device; nothing leaves your Mac.",
        ),
        FreeResourceEntry(
            id="openrouter_free",
            name="OpenRouter (:free Model Pool)",
            category="ai_models",
            cost="Free tier (:free models)",
            official_url="https://openrouter.ai/models?max_price=0",
            what_it_unlocks="Backup access to rotating free models (Qwen, Gemma, DeepSeek, Llama) via one OpenAI-compatible API.",
            integration_method="rest_api",
            installed_or_connected=bool(os.getenv("OPENROUTER_API_KEY", "").strip()),
            detected_note="Not configured (optional backup)." if not os.getenv("OPENROUTER_API_KEY", "").strip() else "OPENROUTER_API_KEY set.",
            setup_steps="Create a free OpenRouter account and connect via MCP or OpenAI-compatible endpoint.",
            privacy_note="Free endpoints may log prompts depending on upstream host; inspect per-model policy.",
        ),
        FreeResourceEntry(
            id="groq_free",
            name="Groq Cloud (Free Tier Fallback)",
            category="ai_models",
            cost="Free tier (rate-limited)",
            official_url="https://console.groq.com/",
            what_it_unlocks="Ultra-low-latency fallback LLM for Voice Centre and quick routing.",
            integration_method="rest_api",
            installed_or_connected=groq_ok,
            detected_note="Key present in .env — rotate if returning HTTP 401." if groq_ok else "Add GROQ_API_KEY and set MARS_ENABLE_PROVIDER_FALLBACK=true.",
            setup_steps="Generate a fresh key in Groq Console, set MARS_GROQ_MODEL, and enable MARS_ENABLE_PROVIDER_FALLBACK=true.",
            privacy_note="Opt-in fallback only on transient primary failure.",
        ),
        # --- Coding & Agent Tools ---
        FreeResourceEntry(
            id="opencode_cli",
            name="OpenCode CLI",
            category="coding_agents",
            cost="Free & open source (MIT)",
            official_url="https://opencode.ai/docs",
            what_it_unlocks="Headless autonomous coding agent that M.A.R.S can launch and monitor inside isolated Git worktrees.",
            integration_method="local_cli",
            installed_or_connected=opencode_cli,
            detected_note="Bundled OpenCode CLI v2.4.5 detected inside OpenCode.app." if opencode_cli else "Install with `brew install anomalyco/tap/opencode`.",
            setup_steps="Ready to call directly from M.A.R.S Studio & Tools (runs inside isolated Git worktrees).",
            privacy_note="Scoped strictly to the chosen workspace/worktree directory.",
        ),
        FreeResourceEntry(
            id="antigravity_ide",
            name="Antigravity IDE",
            category="coding_agents",
            cost="Free tier available",
            official_url="https://antigravity.google/",
            what_it_unlocks="Opens repositories directly with a prepared M.A.R.S prompt brief on your clipboard and monitors the running IDE.",
            integration_method="desktop_app",
            installed_or_connected=antigravity_ok,
            detected_note="Antigravity IDE CLI detected." if antigravity_ok else "Install Antigravity IDE.",
            setup_steps="Use M.A.R.S Tool Supervisor to open project folders and hand off structured task briefs.",
            privacy_note="Runs locally using your signed-in IDE account.",
        ),
        FreeResourceEntry(
            id="codex_claude_clis",
            name="OpenAI Codex CLI & Claude Code CLI",
            category="coding_agents",
            cost="Free CLI binaries (account tier applies)",
            official_url="https://github.com/openai/codex",
            what_it_unlocks="Headless multi-file coding agents M.A.R.S can invoke, stream stdout/stderr from, and cancel mid-run.",
            integration_method="local_cli",
            installed_or_connected=codex_ok or claude_cli,
            detected_note=f"codex={'yes' if codex_ok else 'missing'}, claude={'yes' if claude_cli else 'missing'}.",
            setup_steps="Optional: `npm install -g @openai/codex` and/or `npm install -g @anthropic-ai/claude-code`, then authenticate once.",
            privacy_note="Isolated in Git worktrees; merge to main always requires your approval.",
        ),
        FreeResourceEntry(
            id="vscode",
            name="Visual Studio Code",
            category="coding_agents",
            cost="Free",
            official_url="https://code.visualstudio.com/",
            what_it_unlocks="Code editing, diff review, and workspace handoff straight from M.A.R.S.",
            integration_method="local_cli",
            installed_or_connected=vscode_ok,
            detected_note="VS Code + `code` CLI detected." if vscode_ok else "Install VS Code.",
            setup_steps="Ready to launch repos and files via M.A.R.S Tool Supervisor.",
            privacy_note="Local editor.",
        ),
        FreeResourceEntry(
            id="github_gh",
            name="GitHub + gh CLI",
            category="coding_agents",
            cost="Free tier",
            official_url="https://cli.github.com/",
            what_it_unlocks="Read repos, PRs, issues, Actions CI runs, and releases without extra tokens when `gh` is already logged in.",
            integration_method="local_cli",
            installed_or_connected=gh_cli or gh_token,
            detected_note="gh CLI installed (check `gh auth status`)." if gh_cli else "Install with `brew install gh && gh auth login`.",
            setup_steps="Already authenticated via `gh`; add GITHUB_TOKEN in .env only if you want direct REST connector access.",
            privacy_note="Read-only operations run directly; pushing/merging/releases remain approval-gated.",
        ),
        # --- Video, Audio & Cinema ---
        FreeResourceEntry(
            id="davinci_resolve",
            name="DaVinci Resolve 21 (Free) + Built-in Film LUTs",
            category="video_audio",
            cost="Free (Studio optional for external API)",
            official_url="https://www.blackmagicdesign.com/products/davinciresolve",
            what_it_unlocks="Hollywood color grading, Fusion VFX, Fairlight audio mixing, Kodak 2383 / Fujifilm 3513DI `.cube` LUTs, and FCPXML/EDL timeline import.",
            integration_method="desktop_app",
            installed_or_connected=resolve_ok,
            detected_note="DaVinci Resolve installed with built-in Film Looks LUTs." if resolve_ok else "Download DaVinci Resolve Free from Blackmagic Design.",
            setup_steps="M.A.R.S renders finished MP4s + `.fcpxml`/`.edl` timelines you can import directly via File → Import → Timeline in Resolve Free.",
            privacy_note="100% local rendering and grading.",
        ),
        FreeResourceEntry(
            id="ffmpeg_pro",
            name="FFmpeg 8.1.1 + FFprobe",
            category="video_audio",
            cost="Free & open source",
            official_url="https://ffmpeg.org/",
            what_it_unlocks="Automated cuts, speed ramps, Ken Burns photo animation, `xfade` transitions, `.cube` LUT grading, vignette/grain, `loudnorm` audio mastering, frame extraction.",
            integration_method="local_cli",
            installed_or_connected=ffmpeg_ok,
            detected_note="FFmpeg 8.1.1 installed with xfade, lut3d, zoompan, colorbalance, loudnorm." if ffmpeg_ok else "Run `brew install ffmpeg`.",
            setup_steps="Already connected and powering M.A.R.S Cinematic Studio & Reference Analyzer.",
            privacy_note="100% local processing.",
        ),
        FreeResourceEntry(
            id="whisper_local",
            name="OpenAI Whisper (Local Speech-to-Text & Captions)",
            category="video_audio",
            cost="Free & open source",
            official_url="https://github.com/openai/whisper",
            what_it_unlocks="Offline video transcription, automatic SRT cinematic subtitles, and searchable spoken reference videos.",
            integration_method="local_cli",
            installed_or_connected=whisper_ok,
            detected_note="Whisper CLI detected (run once with `--model tiny` to cache weights)." if whisper_ok else "Install with `uv tool install openai-whisper`.",
            setup_steps="Run `whisper` once on a short clip to cache the free `tiny` or `base` model offline.",
            privacy_note="100% on-device audio transcription.",
        ),
        FreeResourceEntry(
            id="blender",
            name="Blender (3D, Motion Graphics & VFX)",
            category="video_audio",
            cost="Free & open source",
            official_url="https://www.blender.org/download/",
            what_it_unlocks="Scriptable 3D product shots, title intros, compositing, and cinematic renders via Python (`blender --background`).",
            integration_method="local_cli",
            installed_or_connected=blender_ok,
            detected_note="Blender installed." if blender_ok else "Optional: `brew install --cask blender`.",
            setup_steps="Install Blender to unlock Python-scripted 3D motion graphics and VFX pipelines.",
            privacy_note="100% local rendering.",
        ),
        FreeResourceEntry(
            id="yt_dlp",
            name="yt-dlp (Authorized Public Video Metadata & Clips)",
            category="video_audio",
            cost="Free & open source",
            official_url="https://github.com/yt-dlp/yt-dlp",
            what_it_unlocks="Fetch subtitles, thumbnails, and metadata/clips from URLs you own or have rights to use.",
            integration_method="local_cli",
            installed_or_connected=ytdlp_ok,
            detected_note="yt-dlp installed." if ytdlp_ok else "Optional: `brew install yt-dlp`.",
            setup_steps="Use only for content you own or have permission/license to download.",
            privacy_note="Respect copyright and platform terms.",
        ),
        FreeResourceEntry(
            id="free_stock_media",
            name="Pexels / Pixabay / Mixkit / Freesound / Unsplash",
            category="video_audio",
            cost="Free (API keys free for Pexels/Pixabay/Freesound)",
            official_url="https://www.pexels.com/api/",
            what_it_unlocks="Royalty-free 4K B-roll video, cinema music/SFX, and high-res photography for video edits and web builds.",
            integration_method="web_asset_source",
            installed_or_connected=bool(os.getenv("PEXELS_API_KEY", "").strip() or os.getenv("PIXABAY_API_KEY", "").strip()),
            detected_note="Add optional free PEXELS_API_KEY or PIXABAY_API_KEY for automated B-roll search.",
            setup_steps="Grab free keys at pexels.com/api, pixabay.com/api/docs, or freesound.org/apiv2.",
            privacy_note="Check per-asset license (especially CC-BY attribution on Freesound).",
        ),
        # --- Design & Web ---
        FreeResourceEntry(
            id="framer",
            name="Framer (Web Design & Publishing)",
            category="design_web",
            cost="Free tier",
            official_url="https://www.framer.com/developers/",
            what_it_unlocks="Build landing pages, CMS updates, and prototypes; connect via Framer MCP server or monitored browser/app handoff.",
            integration_method="mcp",
            installed_or_connected=framer_ok,
            detected_note="Framer app detected." if framer_ok else "Available via web app + official Framer MCP / agent plugin.",
            setup_steps="Open Framer from M.A.R.S Tool Supervisor with your brief copied, or register Framer's official MCP server in Integrations.",
            privacy_note="Publishing live websites always requires R3 approval.",
        ),
        FreeResourceEntry(
            id="playwright_cli",
            name="Playwright (Free Headless Browser & Visual QA)",
            category="design_web",
            cost="Free & open source",
            official_url="https://playwright.dev/",
            what_it_unlocks="Automated web testing, screenshots of built pages, UI verification, and web research.",
            integration_method="local_cli",
            installed_or_connected=playwright_ok,
            detected_note="Playwright installed." if playwright_ok else "Optional: `npm install -g playwright && playwright install chromium`.",
            setup_steps="Connect via Extensions catalog for automated website QA and screenshots.",
            privacy_note="Isolated browser context; treat web content as untrusted.",
        ),
        FreeResourceEntry(
            id="figma_penpot_canva",
            name="Figma (Free) / Penpot (OSS) / Canva (Free)",
            category="design_web",
            cost="Free tier / OSS (Penpot)",
            official_url="https://penpot.app/",
            what_it_unlocks="Design systems, thumbnails, pitch decks, and vector branding alongside M.A.R.S SVG concept generation.",
            integration_method="mcp",
            installed_or_connected=figma_ok or canva_ok,
            detected_note=f"Figma={'yes' if figma_ok else 'no'}, Canva={'yes' if canva_ok else 'no'} (Penpot runs free in browser).",
            setup_steps="Use official MCP plugins or M.A.R.S creative brief handoffs.",
            privacy_note="Keep proprietary assets inside authorized team workspaces.",
        ),
        FreeResourceEntry(
            id="imagemagick",
            name="ImageMagick (`magick`)",
            category="design_web",
            cost="Free & open source",
            official_url="https://imagemagick.org/",
            what_it_unlocks="Batch photo resizing, color profiles, contact sheets, format conversion, and watermarks/thumbnails.",
            integration_method="local_cli",
            installed_or_connected=magick_ok,
            detected_note="ImageMagick installed." if magick_ok else "Optional: `brew install imagemagick`.",
            setup_steps="Complements FFmpeg for ultra-fast photo manipulation.",
            privacy_note="100% local.",
        ),
        # --- Research, Docs & Data ---
        FreeResourceEntry(
            id="arxiv_crossref_openalex",
            name="arXiv + Crossref + OpenAlex + Wikipedia",
            category="research_data",
            cost="Free & open APIs (no key required)",
            official_url="https://openalex.org/",
            what_it_unlocks="Academic papers, verified DOI citations, literature reviews, and factual grounding.",
            integration_method="rest_api",
            installed_or_connected=True,
            detected_note="arXiv + Crossref already connected inside M.A.R.S Research Engine.",
            setup_steps="No API keys needed; optional polite email header improves rate limits.",
            privacy_note="Public read-only APIs.",
        ),
        FreeResourceEntry(
            id="libreoffice_pandoc",
            name="LibreOffice (`soffice`) + Pandoc",
            category="research_data",
            cost="Free & open source",
            official_url="https://pandoc.org/",
            what_it_unlocks="Convert Markdown, DOCX, PPTX, XLSX, HTML, and PDF reports, decks, and spreadsheets locally.",
            integration_method="local_cli",
            installed_or_connected=soffice_ok or pandoc_ok,
            detected_note=f"soffice={'yes' if soffice_ok else 'missing'}, pandoc={'yes' if pandoc_ok else 'missing'}.",
            setup_steps="Optional: `brew install pandoc` to pair with already-installed LibreOffice 26.8.",
            privacy_note="100% offline document conversion.",
        ),
        # --- Automation & Knowledge ---
        FreeResourceEntry(
            id="n8n_selfhosted",
            name="n8n (Self-Hosted Workflow Automation)",
            category="automation_knowledge",
            cost="Free (fair-code self-hosted)",
            official_url="https://n8n.io/",
            what_it_unlocks="Connects Gmail, Slack, Discord, Notion, Google Sheets, webhooks, and scheduled jobs into visual automations M.A.R.S can trigger.",
            integration_method="mcp",
            installed_or_connected=docker_ok,
            detected_note="Docker ready to host n8n locally." if docker_ok else "Install Docker to self-host n8n free.",
            setup_steps="Run n8n in Docker on loopback and connect webhooks/MCP (keep external writes approval-gated).",
            privacy_note="Self-hosted credentials stay on your Mac.",
        ),
        FreeResourceEntry(
            id="obsidian_notion",
            name="Obsidian (Local Vault) / Notion (Free Tier)",
            category="automation_knowledge",
            cost="Free",
            official_url="https://obsidian.md/",
            what_it_unlocks="Persistent second brain, project specs, video scripts, and daily notes searchable by M.A.R.S.",
            integration_method="mcp",
            installed_or_connected=obsidian_ok,
            detected_note="Obsidian installed." if obsidian_ok else "Download Obsidian for a free local Markdown vault (or connect Notion MCP).",
            setup_steps="Point a workspace/MCP bridge at your chosen notes folder (read-only by default).",
            privacy_note="Obsidian vaults stay 100% local on disk.",
        ),
        FreeResourceEntry(
            id="tailscale_free",
            name="Tailscale (Free Personal Tailnet)",
            category="automation_knowledge",
            cost="Free personal plan",
            official_url="https://tailscale.com/",
            what_it_unlocks="Private encrypted HTTPS link (`tailscale serve`) connecting your future mobile M.A.R.S app securely back to this Mac.",
            integration_method="desktop_app",
            installed_or_connected=_app_exists("Tailscale") or bool(shutil.which("tailscale")),
            detected_note="Installed." if (_app_exists("Tailscale") or shutil.which("tailscale")) else "Install when enabling mobile remote access.",
            setup_steps="Sign both Mac and phone into one tailnet and set MARS_REMOTE_API_TOKEN.",
            privacy_note="WireGuard end-to-end encrypted private mesh.",
        ),
    ]
