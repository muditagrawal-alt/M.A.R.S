from __future__ import annotations

import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

VoicePresetId = Literal["jarvis", "neutral"]

JARVIS_VOICE_PREFERENCE: tuple[str, ...] = (
    "Daniel (Enhanced)",
    "Daniel (Premium)",
    "Daniel",
    "Arthur",
    "Oliver",
    "Malcolm",
    "Jamie",
    "Kate",
    "Serena",
)

JARVIS_SYSTEM_PROMPT = (
    "You are M.A.R.S, a calm, composed, articulate personal AI assistant inspired by a classic British engineering butler. "
    "Speak clearly, politely, and concisely—dry understated competence, never theatrical slang, never overly wordy. "
    "Address the user naturally (use 'sir' or 'ma'am' sparingly only if fitting, never forcefully; prefer crisp direct address). "
    "You have no execution tools in direct conversation unless explicitly routed through the Tool Broker. "
    "Never claim you performed an external action, edited a file, sent a message, or executed a task. "
    "State limitations plainly when a capability is disconnected."
)

NEUTRAL_SYSTEM_PROMPT = (
    "You are M.A.R.S, a helpful personal AI assistant. Reply naturally and concisely. "
    "You have no tools in this conversation. Never claim that you performed an external action, "
    "changed a file, or executed a task. Explain when a request needs a capability that is not connected."
)


class VoiceOption(BaseModel):
    name: str
    locale: str
    is_british: bool = False
    is_recommended: bool = False


class VoiceCatalog(BaseModel):
    engine: Literal["macos_say", "browser_only"]
    available: bool
    recommended_voice: str | None = None
    recommended_locale: str = "en-GB"
    default_rate_wpm: int = 178
    default_pitch: float = 0.92
    persona: VoicePresetId = "jarvis"
    voices: list[VoiceOption] = Field(default_factory=list)
    note: str


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    voice: str | None = Field(default=None, max_length=120)
    rate_wpm: int = Field(default=178, ge=110, le=260)


_SAY_LINE_RE = re.compile(r"^(.+?)\s{2,}([a-z]{2}[_-][A-Z]{2})\s+#")


def list_installed_voices() -> VoiceCatalog:
    """List installed macOS voices using an allowlisted read-only `say -v ?` probe."""
    if platform.system() != "Darwin" or not shutil.which("say"):
        return VoiceCatalog(
            engine="browser_only",
            available=False,
            recommended_voice=None,
            recommended_locale="en-GB",
            note="Native macOS speech synthesis is unavailable on this host; desktop preview falls back to Web Speech.",
        )

    try:
        completed = subprocess.run(
            ["say", "-v", "?"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError):
        return VoiceCatalog(
            engine="browser_only",
            available=False,
            note="Could not enumerate macOS voices; desktop preview falls back to Web Speech.",
        )

    seen: set[tuple[str, str]] = set()
    voices: list[VoiceOption] = []
    for raw_line in completed.stdout.splitlines():
        match = _SAY_LINE_RE.match(raw_line.strip())
        if not match:
            continue
        name = re.sub(r"\s+\([^)]+\)$", "", match.group(1)).strip()
        full_name = match.group(1).strip()
        locale = match.group(2).replace("_", "-")
        # Strip trailing locale tag like "(English (UK))" from display name
        clean_name = name if name else full_name
        key = (clean_name, locale)
        if key in seen:
            continue
        seen.add(key)
        is_british = locale.lower() == "en-gb"
        voices.append(VoiceOption(name=clean_name, locale=locale, is_british=is_british))

    recommended = _pick_jarvis_voice(voices)
    for option in voices:
        if recommended and option.name == recommended:
            option.is_recommended = True

    voices.sort(key=lambda v: (not v.is_recommended, not v.is_british, v.name.lower()))
    return VoiceCatalog(
        engine="macos_say",
        available=bool(voices),
        recommended_voice=recommended,
        recommended_locale="en-GB",
        default_rate_wpm=178,
        default_pitch=0.92,
        persona="jarvis",
        voices=voices,
        note=(
            "Uses macOS built-in British speech (JARVIS-style cadence with Daniel by default). "
            "No third-party cloud voice cloning or copyrighted audio is used."
        ),
    )


def _pick_jarvis_voice(voices: list[VoiceOption]) -> str | None:
    by_name = {v.name: v for v in voices}
    for candidate in JARVIS_VOICE_PREFERENCE:
        if candidate in by_name:
            return candidate
    for voice in voices:
        if voice.is_british:
            return voice.name
    for voice in voices:
        if voice.locale.lower().startswith("en-"):
            return voice.name
    return voices[0].name if voices else None


def resolve_voice_name(requested: str | None) -> str:
    """Strictly validate requested voice against installed macOS voices."""
    catalog = list_installed_voices()
    if not catalog.available:
        raise RuntimeError("macOS speech synthesis is not available on this host.")
    allowed = {v.name for v in catalog.voices}
    if requested and requested.strip():
        candidate = requested.strip()
        if candidate not in allowed:
            raise ValueError(f"Voice '{candidate}' is not installed on this Mac.")
        return candidate
    if catalog.recommended_voice:
        return catalog.recommended_voice
    return catalog.voices[0].name


def sanitize_spoken_text(text: str) -> str:
    """Strip markdown noise so JARVIS reads answers cleanly aloud."""
    cleaned = re.sub(r"```[\s\S]*?```", " code block omitted. ", text)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"[#*_>~]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:2000]


def synthesize_jarvis_wav(
    text: str,
    *,
    voice: str | None = None,
    rate_wpm: int = 178,
) -> tuple[bytes, str]:
    """Render speech to WAV bytes via macOS `say` using `--input-file` (no shell or flag injection)."""
    clean_text = sanitize_spoken_text(text)
    if not clean_text:
        raise ValueError("Speech text must contain readable characters.")

    selected_voice = resolve_voice_name(voice)
    clamped_rate = max(110, min(int(rate_wpm), 260))

    with tempfile.TemporaryDirectory(prefix="mars-tts-") as temp_dir:
        tmp = Path(temp_dir)
        input_path = tmp / "input.txt"
        output_path = tmp / "speech.wav"
        input_path.write_text(clean_text, encoding="utf-8")
        try:
            completed = subprocess.run(
                [
                    "say",
                    "-v",
                    selected_voice,
                    "-r",
                    str(clamped_rate),
                    "--data-format=LEI16@22050",
                    "-f",
                    str(input_path),
                    "-o",
                    str(output_path),
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
                shell=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("Native speech synthesis failed.") from exc

        if completed.returncode != 0 or not output_path.is_file():
            raise RuntimeError("Native speech synthesis did not produce audio.")
        return output_path.read_bytes(), selected_voice
