from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4
from xml.sax.saxutils import escape as xml_escape

from pydantic import BaseModel, Field

GradePreset = Literal[
    "teal_orange",
    "warm_film",
    "noir",
    "moody_cold",
    "vibrant_commercial",
    "clean_natural",
]
TransitionStyle = Literal["fade", "fadeblack", "wipeleft", "smoothleft", "circleopen", "cut"]
AspectRatio = Literal["16:9", "2.39:1", "9:16", "1:1"]

RESOLVE_APP = Path("/Applications/DaVinci Resolve.app")
RESOLVE_FUSIONSCRIPT = RESOLVE_APP / "Contents/Libraries/Fusion/fusionscript.so"
RESOLVE_LUT_DIR = RESOLVE_APP / "Contents/Resources/LUT"
RESOLVE_FILM_LUTS = {
    "warm_film": RESOLVE_LUT_DIR / "Film Looks/Rec709 Kodak 2383 D65.cube",
    "moody_cold": RESOLVE_LUT_DIR / "Film Looks/Rec709 Fujifilm 3513DI D65.cube",
}

GRADE_FILTERS: dict[GradePreset, str] = {
    "teal_orange": (
        "eq=contrast=1.12:saturation=1.18:brightness=-0.02,"
        "colorbalance=rs=0.06:gs=-0.01:bs=-0.08:rm=0.04:gm=0.00:bm=-0.04:rh=0.09:gh=0.02:bh=-0.06"
    ),
    "warm_film": (
        "eq=contrast=1.08:saturation=1.08:brightness=0.01,"
        "colorbalance=rs=0.07:gs=0.03:bs=-0.05:rm=0.05:gm=0.02:bm=-0.03:rh=0.06:gh=0.03:bh=-0.04"
    ),
    "noir": "hue=s=0,eq=contrast=1.28:brightness=-0.03:gamma=0.92",
    "moody_cold": (
        "eq=contrast=1.15:saturation=0.76:brightness=-0.04,"
        "colorbalance=rs=-0.06:gs=-0.01:bs=0.09:rm=-0.04:gm=0.00:bm=0.06:rh=-0.02:gh=0.01:bh=0.04"
    ),
    "vibrant_commercial": "eq=contrast=1.10:saturation=1.28:brightness=0.02,unsharp=3:3:0.5:3:3:0.0",
    "clean_natural": "eq=contrast=1.04:saturation=1.04",
}

ASPECT_DIMENSIONS: dict[AspectRatio, tuple[int, int, int]] = {
    # (output_w, output_h, letterbox_bar_px_each_side)
    "16:9": (1280, 720, 0),
    "2.39:1": (1280, 720, 92),  # 1280x536 active scope inside 16:9 frame
    "9:16": (720, 1280, 0),
    "1:1": (1080, 1080, 0),
}

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".heic"}
_VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}


class ResolveStatus(BaseModel):
    installed: bool
    version: str | None = None
    running: bool
    fusionscript_present: bool
    external_scripting_available: bool
    lut_count: int
    sample_film_luts: list[str]
    workflow_note: str


class CinematicClipSpec(BaseModel):
    source_path: str = Field(min_length=1, max_length=600)
    start_seconds: float = Field(default=0.0, ge=0.0)
    duration_seconds: float = Field(default=4.0, ge=0.5, le=120.0)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    ken_burns: Literal["zoom_in", "zoom_out", "pan_right", "static"] = "zoom_in"
    label: str = Field(default="", max_length=80)


class CinematicEditRequest(BaseModel):
    title: str = Field(default="M.A.R.S Cinematic Cut", min_length=1, max_length=120)
    clips: list[CinematicClipSpec] = Field(min_length=1, max_length=16)
    grade: GradePreset = "teal_orange"
    use_resolve_lut: bool = True
    transition: TransitionStyle = "fade"
    transition_duration: float = Field(default=0.6, ge=0.0, le=2.0)
    aspect_ratio: AspectRatio = "2.39:1"
    fps: int = Field(default=24, ge=24, le=60)
    film_grain: bool = True
    vignette: bool = True
    audio_path: str | None = None
    export_resolve_timeline: bool = True
    auto_captions: bool = False
    open_in_resolve: bool = False


class CinematicEditResult(BaseModel):
    id: str
    title: str
    mp4_asset_id: str
    mp4_filename: str
    fcpxml_asset_id: str | None = None
    fcpxml_filename: str | None = None
    edl_asset_id: str | None = None
    edl_filename: str | None = None
    srt_asset_id: str | None = None
    duration_seconds: float
    grade_applied: str
    lut_used: str | None = None
    aspect_ratio: str
    clip_count: int
    resolve_opened: bool = False
    resolve_script_note: str


def probe_davinci_resolve() -> ResolveStatus:
    installed = RESOLVE_APP.exists()
    version: str | None = None
    if installed:
        try:
            proc = subprocess.run(
                ["defaults", "read", str(RESOLVE_APP / "Contents/Info.plist"), "CFBundleShortVersionString"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
                shell=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                version = proc.stdout.strip()
        except Exception:
            pass

    running = False
    if platform.system() == "Darwin":
        try:
            ps = subprocess.run(["pgrep", "-f", "DaVinci Resolve.app/Contents/MacOS/Resolve"], capture_output=True, timeout=3, check=False, shell=False)
            running = ps.returncode == 0
        except Exception:
            pass

    luts: list[str] = []
    lut_count = 0
    if RESOLVE_LUT_DIR.is_dir():
        all_luts = sorted(p for p in RESOLVE_LUT_DIR.rglob("*.cube"))
        lut_count = len(all_luts)
        film_dir = RESOLVE_LUT_DIR / "Film Looks"
        if film_dir.is_dir():
            luts = [p.name for p in sorted(film_dir.glob("*.cube"))[:8]]

    # Test external scripting non-destructively (Resolve Free disables external scripting while Studio allows it).
    scripting_ok = False
    fusionscript_ok = RESOLVE_FUSIONSCRIPT.is_file()
    if running and fusionscript_ok:
        try:
            env = dict(os.environ)
            env["RESOLVE_SCRIPT_LIB"] = str(RESOLVE_FUSIONSCRIPT)
            env["PYTHONPATH"] = str(RESOLVE_APP / "Contents/Resources/Developer/Scripting/Modules")
            test = subprocess.run(
                [
                    "python3",
                    "-c",
                    "import DaVinciResolveScript as d; r = d.scriptapp('Resolve'); print('OK' if r else 'NONE')",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
                shell=False,
            )
            scripting_ok = "OK" in (test.stdout or "")
        except Exception:
            scripting_ok = False

    note = (
        "Live DaVinci Resolve external scripting is active!"
        if scripting_ok
        else (
            "DaVinci Resolve Free detected with built-in Film Looks LUTs. M.A.R.S renders finished cinematic MP4s directly using FFmpeg 8.1.1 (+ Resolve .cube LUTs!) and exports `.fcpxml` + `.edl` timelines ready for File → Import → Timeline in Resolve."
            if installed
            else "Install DaVinci Resolve Free for timeline finishing; FFmpeg cinematic editing works locally right now."
        )
    )
    return ResolveStatus(
        installed=installed,
        version=version,
        running=running,
        fusionscript_present=fusionscript_ok,
        external_scripting_available=scripting_ok,
        lut_count=lut_count,
        sample_film_luts=luts,
        workflow_note=note,
    )


def _resolve_allowed_media(raw: str, data_dir: Path) -> Path:
    """Resolve media inside workspace, reference-media, project-files, or assets (no traversal)."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Media path must not be empty.")
    allowed_roots = [
        (data_dir / "workspace").resolve(),
        (data_dir / "reference-media").resolve(),
        (data_dir / "project-files").resolve(),
        (data_dir / "assets").resolve(),
    ]
    candidate = Path(cleaned)
    if candidate.is_absolute():
        resolved = candidate.resolve()
        for root in allowed_roots:
            try:
                resolved.relative_to(root)
                if resolved.is_file():
                    return resolved
            except ValueError:
                continue
        raise ValueError("Media path must live inside workspace, reference-media, project-files, or assets.")

    # Also allow storage_key paths relative to data_dir (e.g. "reference-media/REF-123.mp4")
    direct = (data_dir / cleaned).resolve()
    for root in allowed_roots:
        try:
            direct.relative_to(root)
            if direct.is_file():
                return direct
        except ValueError:
            continue

    for root in allowed_roots:
        resolved = (root / cleaned).resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        if resolved.is_file():
            return resolved
    raise FileNotFoundError(f"Media file not found in M.A.R.S storage: {cleaned}")


def _prepare_ffmpeg_cube(lut_path: Path, tmp_dir: Path) -> Path:
    """Convert DaVinci Resolve's LUT_3D_INPUT_RANGE header into FFmpeg-compatible DOMAIN_MIN/MAX."""
    out_lines: list[str] = []
    for line in lut_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.strip().upper().startswith("LUT_3D_INPUT_RANGE"):
            parts = line.split()
            if len(parts) >= 3:
                lo, hi = parts[1], parts[2]
                out_lines.append(f"DOMAIN_MIN {lo} {lo} {lo}")
                out_lines.append(f"DOMAIN_MAX {hi} {hi} {hi}")
                continue
        out_lines.append(line)
    compat = tmp_dir / f"compat_{lut_path.stem.replace(' ', '_')}.cube"
    compat.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return compat


def _escape_ffmpeg_filter_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _probe_media_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 4.0
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
        shell=False,
    )
    try:
        return max(0.2, float((proc.stdout or "").strip()))
    except ValueError:
        return 4.0


def _build_fcpxml(title: str, clips: list[tuple[Path, CinematicClipSpec]], fps: int, width: int, height: int, audio_path: Path | None) -> str:
    frame_dur = Fraction(1, fps)

    def fmt_time(sec: float) -> str:
        frames = max(1, round(sec * fps))
        frac = Fraction(frames, fps)
        return f"{frac.numerator}/{frac.denominator}s"

    resources: list[str] = [
        f'    <format id="r1" name="FFVideoFormat{height}p{fps}" frameDuration="{frame_dur.numerator}/{frame_dur.denominator}s" width="{width}" height="{height}"/>'
    ]
    spine_items: list[str] = []
    offset_sec = 0.0
    for idx, (clip_path, spec) in enumerate(clips, start=1):
        rid = f"r{idx + 1}"
        uri = clip_path.as_uri()
        is_img = clip_path.suffix.lower() in _IMAGE_EXTS
        src_dur = spec.duration_seconds if is_img else max(spec.duration_seconds, _probe_media_duration(clip_path))
        resources.append(
            f'    <asset id="{rid}" name="{xml_escape(clip_path.name)}" src="{xml_escape(uri)}" start="0s" duration="{fmt_time(src_dur)}" hasVideo="1" format="r1"/>'
        )
        eff_dur = max(0.5, spec.duration_seconds / spec.speed)
        spine_items.append(
            f'            <asset-clip name="{xml_escape(spec.label or clip_path.stem)}" ref="{rid}" offset="{fmt_time(offset_sec)}" start="{fmt_time(spec.start_seconds)}" duration="{fmt_time(eff_dur)}" format="r1"/>'
        )
        offset_sec += eff_dur

    total_sec = max(0.5, offset_sec)
    audio_xml = ""
    if audio_path is not None and audio_path.is_file():
        aid = f"r{len(clips) + 2}"
        a_dur = min(total_sec, _probe_media_duration(audio_path))
        resources.append(
            f'    <asset id="{aid}" name="{xml_escape(audio_path.name)}" src="{xml_escape(audio_path.as_uri())}" start="0s" duration="{fmt_time(a_dur)}" hasAudio="1"/>'
        )
        audio_xml = f'\n            <asset-clip lane="-1" name="{xml_escape(audio_path.stem)}" ref="{aid}" offset="0s" start="0s" duration="{fmt_time(a_dur)}" role="music"/>'

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE fcpxml>\n'
        '<fcpxml version="1.9">\n'
        '  <resources>\n'
        + "\n".join(resources)
        + "\n  </resources>\n"
        f'  <library>\n    <event name="M.A.R.S Studio">\n      <project name="{xml_escape(title)}">\n'
        f'        <sequence format="r1" duration="{fmt_time(total_sec)}" tcStart="0s" tcFormat="NDF">\n'
        '          <spine>\n'
        + "\n".join(spine_items)
        + audio_xml
        + "\n          </spine>\n        </sequence>\n      </project>\n    </event>\n  </library>\n</fcpxml>\n"
    )


def _fmt_tc(seconds: float, fps: int) -> str:
    total_frames = max(0, round(seconds * fps))
    ff = total_frames % fps
    total_sec = total_frames // fps
    ss = total_sec % 60
    mm = (total_sec // 60) % 60
    hh = total_sec // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def _build_edl(title: str, clips: list[tuple[Path, CinematicClipSpec]], fps: int) -> str:
    lines = [f"TITLE: {title[:64]}", "FCM: NON-DROP FRAME", ""]
    rec_cursor = 0.0
    for idx, (clip_path, spec) in enumerate(clips, start=1):
        eff_dur = max(0.5, spec.duration_seconds / spec.speed)
        src_in = spec.start_seconds
        src_out = src_in + spec.duration_seconds
        rec_in = rec_cursor
        rec_out = rec_in + eff_dur
        lines.append(
            f"{idx:03d}  AX       V     C        {_fmt_tc(src_in, fps)} {_fmt_tc(src_out, fps)} {_fmt_tc(rec_in, fps)} {_fmt_tc(rec_out, fps)}"
        )
        lines.append(f"* FROM CLIP NAME: {clip_path.name}")
        if spec.label:
            lines.append(f"* COMMENT: {spec.label}")
        lines.append("")
        rec_cursor = rec_out
    return "\n".join(lines)


def _record_asset(
    conn: sqlite3.Connection,
    *,
    filename: str,
    media_type: str,
    storage_key: str,
    size_bytes: int,
    sha256: str,
    description: str,
    kind: str = "cinematic_video",
) -> str:
    del sha256  # table schema stores size_bytes and storage_key
    asset_id = "AST-" + uuid4().hex[:10].upper()
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """
        INSERT INTO generated_assets
            (id, project_id, kind, filename, media_type, size_bytes, description, storage_key, created_at)
        VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?)
        """,
        (asset_id, kind, filename, media_type, size_bytes, description, storage_key, now),
    )
    return asset_id


def render_cinematic_edit(
    *,
    payload: CinematicEditRequest,
    data_dir: Path,
    connect_db: Callable[[], sqlite3.Connection],
    audit_recorder: Callable[..., Any],
) -> CinematicEditResult:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg is required for local cinematic editing (`brew install ffmpeg`).")

    assets_dir = (data_dir / "assets").resolve()
    assets_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = (data_dir / "assets" / f"tmp-{uuid4().hex[:8]}").resolve()
    tmp_dir.mkdir(parents=True, exist_ok=True)

    resolved_clips: list[tuple[Path, CinematicClipSpec]] = [
        (_resolve_allowed_media(c.source_path, data_dir), c) for c in payload.clips
    ]
    audio_file: Path | None = _resolve_allowed_media(payload.audio_path, data_dir) if payload.audio_path else None
    if audio_file and audio_file.suffix.lower() not in _AUDIO_EXTS:
        raise ValueError("Background audio must be an MP3, WAV, M4A, AAC, FLAC, or OGG file.")

    out_w, out_h, bar_px = ASPECT_DIMENSIONS[payload.aspect_ratio]
    fps = payload.fps
    lut_path = RESOLVE_FILM_LUTS.get(payload.grade) if payload.use_resolve_lut else None
    active_lut: str | None = str(lut_path.name) if (lut_path and lut_path.is_file()) else None

    segment_paths: list[Path] = []
    segment_durations: list[float] = []

    try:
        # 1. Normalize each clip (image -> Ken Burns clip, video -> trimmed/speed-ramped/scaled clip)
        for idx, (src, spec) in enumerate(resolved_clips):
            seg_out = tmp_dir / f"seg_{idx:02d}.mp4"
            ext = src.suffix.lower()
            is_img = ext in _IMAGE_EXTS
            eff_dur = max(0.5, spec.duration_seconds / spec.speed)

            if is_img:
                frames = max(12, round(eff_dur * fps))
                if spec.ken_burns == "zoom_in":
                    zp = f"zoompan=z='min(zoom+0.0012,1.18)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={out_w}x{out_h}:fps={fps}"
                elif spec.ken_burns == "zoom_out":
                    zp = f"zoompan=z='if(lte(zoom,1.0),1.16,max(1.0,zoom-0.0012))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={out_w}x{out_h}:fps={fps}"
                elif spec.ken_burns == "pan_right":
                    zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*on/{frames}':y='ih/2-(ih/zoom/2)':d={frames}:s={out_w}x{out_h}:fps={fps}"
                else:
                    zp = f"zoompan=z='1.0':x='0':y='0':d={frames}:s={out_w}x{out_h}:fps={fps}"
                vf = f"scale={out_w*2}:{out_h*2}:force_original_aspect_ratio=increase,crop={out_w*2}:{out_h*2},{zp},format=yuv420p"
                cmd = [
                    ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                    "-loop", "1", "-i", str(src),
                    "-t", f"{eff_dur:.3f}",
                    "-vf", vf,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(fps), "-an",
                    str(seg_out),
                ]
            elif ext in _VIDEO_EXTS:
                vf_parts = [
                    f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase",
                    f"crop={out_w}:{out_h}",
                ]
                if abs(spec.speed - 1.0) > 0.01:
                    vf_parts.append(f"setpts={1.0 / spec.speed:.4f}*PTS")
                vf_parts.append(f"fps={fps}")
                vf_parts.append("format=yuv420p")
                cmd = [
                    ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{spec.start_seconds:.3f}",
                    "-t", f"{spec.duration_seconds:.3f}",
                    "-i", str(src),
                    "-vf", ",".join(vf_parts),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(fps), "-an",
                    str(seg_out),
                ]
            else:
                raise ValueError(f"Unsupported clip type: {ext}")

            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False, shell=False)
            if proc.returncode != 0 or not seg_out.is_file():
                raise RuntimeError(f"Failed normalizing clip {src.name}: {proc.stderr.strip()[:300]}")
            segment_paths.append(seg_out)
            segment_durations.append(eff_dur)

        # 2. Stitch clips with cinematic xfade transitions (or hard cut concat)
        stitched = tmp_dir / "stitched.mp4"
        td = payload.transition_duration if (len(segment_paths) > 1 and payload.transition != "cut") else 0.0
        min_seg = min(segment_durations)
        if td > 0:
            td = min(td, max(0.2, min_seg * 0.45))

        if len(segment_paths) == 1:
            shutil.copy2(segment_paths[0], stitched)
            total_duration = segment_durations[0]
        elif td <= 0:
            concat_txt = tmp_dir / "concat.txt"
            concat_txt.write_text("\n".join(f"file '{p.name}'" for p in segment_paths), encoding="utf-8")
            proc = subprocess.run(
                [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(stitched)],
                cwd=str(tmp_dir),
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
                shell=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"Concat failed: {proc.stderr.strip()[:300]}")
            total_duration = sum(segment_durations)
        else:
            inputs: list[str] = []
            for p in segment_paths:
                inputs.extend(["-i", str(p)])
            fc_parts: list[str] = []
            prev = "[0:v]"
            offset = segment_durations[0] - td
            for i in range(1, len(segment_paths)):
                out_lbl = f"[vx{i}]" if i < len(segment_paths) - 1 else "[vout]"
                fc_parts.append(
                    f"{prev}[{i}:v]xfade=transition={payload.transition}:duration={td:.3f}:offset={max(0.1, offset):.3f}{out_lbl}"
                )
                prev = out_lbl
                if i < len(segment_paths) - 1:
                    offset += segment_durations[i] - td
            total_duration = sum(segment_durations) - td * (len(segment_paths) - 1)
            proc = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                    *inputs,
                    "-filter_complex", ";".join(fc_parts),
                    "-map", "[vout]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    str(stitched),
                ],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
                shell=False,
            )
            if proc.returncode != 0 or not stitched.is_file():
                raise RuntimeError(f"Transition stitch failed: {proc.stderr.strip()[:300]}")

        # 3. Apply cinematic grade (Resolve .cube LUT if active + FFmpeg film grade), vignette, grain, letterbox, fades
        grade_chain: list[str] = []
        if active_lut and lut_path is not None:
            compat_cube = _prepare_ffmpeg_cube(lut_path, tmp_dir)
            # Gentle Rec.709 -> Cineon curve hint before Resolve film-stock print LUT so shadows stay balanced.
            grade_chain.append("eq=gamma=1.18:saturation=0.90")
            grade_chain.append(f"lut3d=file='{_escape_ffmpeg_filter_path(compat_cube)}'")
        else:
            grade_chain.append(GRADE_FILTERS[payload.grade])
        if payload.vignette:
            grade_chain.append("vignette=angle=PI/5")
        if payload.film_grain:
            grade_chain.append("noise=alls=4:allf=t")
        if bar_px > 0:
            grade_chain.append(f"drawbox=x=0:y=0:w=iw:h={bar_px}:color=black:t=fill")
            grade_chain.append(f"drawbox=x=0:y=ih-{bar_px}:w=iw:h={bar_px}:color=black:t=fill")
        fade_out_start = max(0.2, total_duration - 0.6)
        grade_chain.append("fade=t=in:st=0:d=0.45")
        grade_chain.append(f"fade=t=out:st={fade_out_start:.3f}:d=0.6")
        grade_chain.append("format=yuv420p")

        edit_id = "CUT-" + uuid4().hex[:8].upper()
        mp4_filename = f"{edit_id}.mp4"
        mp4_target = assets_dir / mp4_filename

        cmd_final = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", str(stitched)]
        if audio_file is not None:
            af_out_start = max(0.2, total_duration - 1.2)
            cmd_final.extend([
                "-i", str(audio_file),
                "-t", f"{total_duration:.3f}",
                "-vf", ",".join(grade_chain),
                "-af", f"afade=t=in:st=0:d=0.8,afade=t=out:st={af_out_start:.3f}:d=1.2,loudnorm=I=-14:TP=-1.5:LRA=11",
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-movflags", "+faststart",
                "-c:a", "aac", "-b:a", "192k",
                str(mp4_target),
            ])
        else:
            cmd_final.extend([
                "-vf", ",".join(grade_chain),
                "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-movflags", "+faststart",
                str(mp4_target),
            ])

        proc = subprocess.run(cmd_final, capture_output=True, text=True, timeout=180, check=False, shell=False)
        if proc.returncode != 0 or not mp4_target.is_file():
            raise RuntimeError(f"Final cinematic grade render failed: {proc.stderr.strip()[:300]}")

        mp4_bytes = mp4_target.read_bytes()
        fcpxml_id: str | None = None
        fcpxml_filename: str | None = None
        edl_id: str | None = None
        edl_filename: str | None = None
        srt_id: str | None = None

        with connect_db() as conn:
            mp4_asset_id = _record_asset(
                conn,
                filename=mp4_filename,
                media_type="video/mp4",
                storage_key=f"assets/{mp4_filename}",
                size_bytes=len(mp4_bytes),
                sha256=hashlib.sha256(mp4_bytes).hexdigest(),
                description=f"{payload.title} ({payload.grade}, {payload.aspect_ratio}, {len(resolved_clips)} clips)",
            )

            if payload.export_resolve_timeline:
                fcpxml_text = _build_fcpxml(payload.title, resolved_clips, fps, out_w, out_h, audio_file)
                fcpxml_filename = f"{edit_id}.fcpxml"
                fcpxml_path = assets_dir / fcpxml_filename
                fcpxml_bytes = fcpxml_text.encode("utf-8")
                fcpxml_path.write_bytes(fcpxml_bytes)
                fcpxml_id = _record_asset(
                    conn,
                    filename=fcpxml_filename,
                    media_type="application/xml",
                    storage_key=f"assets/{fcpxml_filename}",
                    size_bytes=len(fcpxml_bytes),
                    sha256=hashlib.sha256(fcpxml_bytes).hexdigest(),
                    description=f"DaVinci Resolve FCPXML timeline for {payload.title}",
                    kind="resolve_timeline",
                )

                edl_text = _build_edl(payload.title, resolved_clips, fps)
                edl_filename = f"{edit_id}.edl"
                edl_path = assets_dir / edl_filename
                edl_bytes = edl_text.encode("utf-8")
                edl_path.write_bytes(edl_bytes)
                edl_id = _record_asset(
                    conn,
                    filename=edl_filename,
                    media_type="text/plain",
                    storage_key=f"assets/{edl_filename}",
                    size_bytes=len(edl_bytes),
                    sha256=hashlib.sha256(edl_bytes).hexdigest(),
                    description=f"CMX 3600 EDL timeline for {payload.title}",
                    kind="resolve_timeline",
                )

            if payload.auto_captions and audio_file and shutil.which("whisper"):
                w_proc = subprocess.run(
                    ["whisper", str(audio_file), "--model", "tiny", "--output_format", "srt", "--output_dir", str(tmp_dir)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                    shell=False,
                )
                srt_files = list(tmp_dir.glob("*.srt"))
                if w_proc.returncode == 0 and srt_files:
                    srt_filename = f"{edit_id}.srt"
                    srt_bytes = srt_files[0].read_bytes()
                    (assets_dir / srt_filename).write_bytes(srt_bytes)
                    srt_id = _record_asset(
                        conn,
                        filename=srt_filename,
                        media_type="application/x-subrip",
                        storage_key=f"assets/{srt_filename}",
                        size_bytes=len(srt_bytes),
                        sha256=hashlib.sha256(srt_bytes).hexdigest(),
                        description=f"Whisper SRT subtitles for {payload.title}",
                        kind="subtitles",
                    )

            audit_recorder(
                conn,
                event_type="studio.cinematic_render",
                actor="creative_agent",
                risk_level="R1",
                decision="rendered",
                summary=f"Rendered {payload.title} ({total_duration:.1f}s, grade={payload.grade}, LUT={active_lut or 'ffmpeg'}).",
            )

        resolve_opened = False
        if payload.open_in_resolve and platform.system() == "Darwin" and RESOLVE_APP.exists():
            proc_open = subprocess.run(["open", "-a", "DaVinci Resolve"], check=False, shell=False)
            resolve_opened = proc_open.returncode == 0

        resolve_note = (
            "Opened DaVinci Resolve. Import the `.fcpxml` or `.edl` asset via File → Import → Timeline…"
            if resolve_opened
            else "Download the `.fcpxml` (best) or `.edl` asset and open it in DaVinci Resolve via File → Import → Timeline… for further color/Fusion polish."
        )

        return CinematicEditResult(
            id=edit_id,
            title=payload.title,
            mp4_asset_id=mp4_asset_id,
            mp4_filename=mp4_filename,
            fcpxml_asset_id=fcpxml_id,
            fcpxml_filename=fcpxml_filename,
            edl_asset_id=edl_id,
            edl_filename=edl_filename,
            srt_asset_id=srt_id,
            duration_seconds=round(total_duration, 2),
            grade_applied=payload.grade,
            lut_used=active_lut,
            aspect_ratio=payload.aspect_ratio,
            clip_count=len(resolved_clips),
            resolve_opened=resolve_opened,
            resolve_script_note=resolve_note,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
