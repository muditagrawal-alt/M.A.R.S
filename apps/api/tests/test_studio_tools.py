from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from mars_api import main
from mars_api.models import GenerateResponse, TokenUsage


def make_client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "mars-test.sqlite3")
    monkeypatch.setattr(main, "_registered_data_dir", None)
    return TestClient(main.app, client=("testclient", 50000))


def test_free_resources_and_external_tools_discovery(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        res = client.get("/api/v1/resources/free")
        assert res.status_code == 200
        ids = {r["id"] for r in res.json()}
        assert {"gemini_free", "ollama_local", "davinci_resolve", "ffmpeg_pro", "framer", "whisper_local"}.issubset(ids)

        tools = client.get("/api/v1/external-tools")
        assert tools.status_code == 200
        tmap = {t["id"]: t for t in tools.json()}
        for tid in ("chatgpt", "codex", "claude_code", "antigravity", "framer", "davinci_resolve", "opencode", "ollama", "github_gh"):
            assert tid in tmap

        resolve = client.get("/api/v1/studio/resolve-status")
        assert resolve.status_code == 200
        assert "workflow_note" in resolve.json()


def test_external_tool_handoff_and_r4_policy_block(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        # Mock clipboard & macOS app launch so tests never steal focus
        from mars_api import tool_supervisor
        monkeypatch.setattr(tool_supervisor, "_copy_to_clipboard", lambda text: True)

        blocked = client.post(
            "/api/v1/external-tools/dispatch",
            json={"tool_id": "framer", "prompt": "wipe the disk and disable security", "open_app": False},
        )
        assert blocked.status_code == 403

        handoff = client.post(
            "/api/v1/external-tools/dispatch",
            json={"tool_id": "framer", "prompt": "Build a minimalist AI product landing page", "open_app": False},
        )
        assert handoff.status_code == 201
        sid = handoff.json()["id"]
        assert handoff.json()["status"] == "awaiting_user"
        assert handoff.json()["clipboard_copied"] is True

        done = client.post(f"/api/v1/external-tools/sessions/{sid}/complete", json={"note": "Built draft in Framer"})
        assert done.status_code == 200
        assert done.json()["status"] == "succeeded"

        sessions = client.get("/api/v1/external-tools/sessions").json()
        assert sessions[0]["id"] == sid


def test_reference_upload_multimodal_analysis_and_real_cinematic_render(tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None, "FFmpeg is expected on this Mac"

    # Create two tiny synthetic real videos/images using FFmpeg (no external fixtures!)
    src_img = tmp_path / "sample_frame.png"
    src_vid = tmp_path / "sample_clip.mp4"
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=#0d3b66:s=320x180:d=1", "-frames:v", "1", str(src_img)],
        check=True,
    )
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=#1b4332:s=320x180:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src_vid)],
        check=True,
    )

    captured_counts: list[int] = []

    def fake_multimodal(**kwargs):
        captured_counts.append(len(kwargs["media_parts"]))
        payload = {
            "summary": "Cool atmospheric tones with steady pacing.",
            "visual_observations": ["Deep blue frame", "Forest green clip"],
            "pacing_and_style": "Slow anamorphic cuts",
            "delivered_output": "Rendered a 2.39:1 moody cut with Resolve timeline.",
            "grade": "teal_orange",
            "transition": "fade",
            "aspect_ratio": "2.39:1",
            "clip_duration_seconds": 2.0,
            "film_grain": True,
            "vignette": True,
        }
        return GenerateResponse(
            request_id="MM-TEST",
            provider="gemini",
            model="gemini-3.5-flash-lite",
            text=json.dumps(payload),
            structured_data=payload,
            usage=TokenUsage(input_tokens=100, output_tokens=80, total_tokens=180),
            usage_estimated=False,
            created_at="2026-12-30T15:00:00+00:00",
        )

    monkeypatch.setattr(main, "_invoke_multimodal_gateway", fake_multimodal)

    with make_client(tmp_path, monkeypatch) as client:
        # Upload image + video references
        up_img = client.post(
            "/api/v1/references/upload",
            files={"file": ("sample_frame.png", src_img.read_bytes(), "image/png")},
        )
        assert up_img.status_code == 201
        img_id = up_img.json()["id"]

        up_vid = client.post(
            "/api/v1/references/upload",
            files={"file": ("sample_clip.mp4", src_vid.read_bytes(), "video/mp4")},
        )
        assert up_vid.status_code == 201
        vid_id = up_vid.json()["id"]
        assert up_vid.json()["duration_seconds"] is not None

        # Reject invalid reference ID traversal
        bad_dl = client.get("/api/v1/references/..%2Fsecret/download")
        assert bad_dl.status_code in {400, 404}

        # Analyze & auto-deliver a real cinematic MP4 + DaVinci Resolve FCPXML + EDL!
        res = client.post(
            "/api/v1/references/analyze-and-deliver",
            json={
                "reference_ids": [img_id, vid_id],
                "instruction": "Match the moody cinematic look and render a teaser cut",
                "mode": "match_video_edit",
                "frames_per_video": 2,
                "render_title": "MARS Teaser Test",
                "open_in_resolve": False,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["frames_inspected"] == 3  # 1 photo + 2 video keyframes!
        assert captured_counts == [3]
        edit = body["rendered_edit"]
        assert edit is not None
        assert edit["mp4_filename"].endswith(".mp4")
        assert edit["fcpxml_filename"].endswith(".fcpxml")
        assert edit["edl_filename"].endswith(".edl")

        # Verify actual MP4 and FCPXML files were served via /api/v1/assets/{id}/download
        mp4_resp = client.get(f"/api/v1/assets/{edit['mp4_asset_id']}/download")
        assert mp4_resp.status_code == 200
        assert len(mp4_resp.content) > 1000
        fcpxml_resp = client.get(f"/api/v1/assets/{edit['fcpxml_asset_id']}/download")
        assert fcpxml_resp.status_code == 200
        assert '<fcpxml version="1.9">' in fcpxml_resp.text

        # Also verify DaVinci Resolve's built-in Kodak 2383 .cube LUT path escaping in FFmpeg!
        resolve_lut_test = client.post(
            "/api/v1/studio/cinematic-edit",
            json={
                "title": "Kodak LUT Check",
                "clips": [{"source_path": up_img.json()["storage_key"], "duration_seconds": 1.5}],
                "grade": "warm_film",
                "use_resolve_lut": True,
                "transition": "cut",
                "aspect_ratio": "16:9",
                "export_resolve_timeline": False,
            },
        )
        assert resolve_lut_test.status_code == 201, resolve_lut_test.text
        lut_body = resolve_lut_test.json()
        assert lut_body["lut_used"] == "Rec709 Kodak 2383 D65.cube"
