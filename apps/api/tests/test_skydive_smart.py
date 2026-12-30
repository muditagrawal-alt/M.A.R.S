from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from mars_api import main, skydive
from mars_api.models import GenerateResponse, TokenUsage


def make_client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "mars-test.sqlite3")
    monkeypatch.setattr(main, "_registered_data_dir", None)
    return TestClient(main.app, client=("testclient", 50000))


def fake_generation(payload: dict | str, provider: str = "gemini", model: str = "gemini-3.5-flash-lite"):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return GenerateResponse(
        request_id="GEN-TEST",
        provider=provider,
        model=model,
        text=text,
        structured_data=None if isinstance(payload, str) else payload,
        usage=TokenUsage(input_tokens=10, output_tokens=20, total_tokens=30),
        usage_estimated=False,
        created_at="2026-12-30T15:00:00+00:00",
    )


def test_skydive_status_and_guide_and_capture_traversal(tmp_path, monkeypatch):
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

    def fake_capture(data_dir: Path):
        cdir = data_dir / "skydive-captures"
        cdir.mkdir(parents=True, exist_ok=True)
        cid = "SKY-A1B2C3D4E5"
        (cdir / f"{cid}.png").write_bytes(png_bytes)
        return cid, f"{cid}.png", png_bytes

    monkeypatch.setattr(skydive, "capture_screen_png", fake_capture)
    monkeypatch.setattr(
        main,
        "_invoke_vision_gateway",
        lambda **kwargs: fake_generation(
            {
                "frontmost_app": "Safari",
                "summary": "The address bar is at the top center.",
                "spoken_reply": "The address bar is at the top center, sir.",
                "annotations": [
                    {
                        "label": "Address Bar",
                        "explanation": "Click here to type a URL.",
                        "kind": "box",
                        "x_pct": 50,
                        "y_pct": 8,
                        "w_pct": 40,
                        "h_pct": 6,
                    }
                ],
            }
        ),
    )

    with make_client(tmp_path, monkeypatch) as client:
        status = client.get("/api/v1/skydive/status")
        assert status.status_code == 200
        assert "screen_recording" in status.json()
        assert "accessibility" in status.json()

        guide = client.post("/api/v1/skydive/guide", json={"question": "Where is the URL bar?"})
        assert guide.status_code == 200
        body = guide.json()
        assert body["capture_id"] == "SKY-A1B2C3D4E5"
        assert body["annotations"][0]["label"] == "Address Bar"

        cap = client.get("/api/v1/skydive/captures/SKY-A1B2C3D4E5")
        assert cap.status_code == 200
        assert cap.content == png_bytes

        bad = client.get("/api/v1/skydive/captures/..%2F..%2Fetc%2Fpasswd")
        assert bad.status_code in {400, 404}


def test_skydive_propose_and_execute_policy_gates(tmp_path, monkeypatch):
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    monkeypatch.setattr(skydive, "capture_screen_png", lambda d: ("SKY-0123456789", "SKY-0123456789.png", png_bytes))
    monkeypatch.setattr(
        skydive,
        "get_skydive_status",
        lambda root: skydive.SkydiveStatus(
            available=True,
            platform="Darwin",
            helper_path="/tmp/fake",
            screen_recording=True,
            accessibility=True,
            frontmost_app="Finder",
            screen_width=1440,
            screen_height=900,
            note="ok",
        ),
    )
    helper_calls: list[list[str]] = []
    monkeypatch.setattr(
        skydive,
        "_run_helper",
        lambda root, args, timeout=8.0: (helper_calls.append(args) or {"ok": True}),
    )

    monkeypatch.setattr(
        main,
        "_invoke_vision_gateway",
        lambda **kwargs: fake_generation(
            {
                "action": "click",
                "label": "Delete project folder",
                "reason": "Remove the folder from Finder.",
                "spoken_reply": "I need your confirmation before deleting.",
                "x_pct": 25,
                "y_pct": 40,
                "text": "",
                "key": "",
                "modifiers": "",
                "scroll_dx": 0,
                "scroll_dy": 0,
                "app_name": "Finder",
                "risk_hint": "R1",
            }
        ),
    )

    with make_client(tmp_path, monkeypatch) as client:
        prop = client.post("/api/v1/skydive/propose-action", json={"question": "Delete old folder"})
        assert prop.status_code == 200
        # Policy classifier must escalate delete action upward even if model hinted R1.
        assert prop.json()["risk_level"] == "R3"
        assert prop.json()["auto_executable"] is False

        # Unconfirmed R3 must be blocked with 403.
        blocked_r3 = client.post(
            "/api/v1/skydive/execute-action",
            json={
                "action": "click",
                "x_pct": 25,
                "y_pct": 40,
                "label": "Delete project folder",
                "risk_level": "R3",
                "confirmed": False,
            },
        )
        assert blocked_r3.status_code == 403
        assert helper_calls == []

        # Confirmed R3 WITHOUT proposal_id must be blocked by HITL guardrail!
        no_prop = client.post(
            "/api/v1/skydive/execute-action",
            json={
                "action": "click",
                "x_pct": 50,
                "y_pct": 50,
                "label": "Delete old item",
                "risk_level": "R3",
                "confirmed": True,
            },
        )
        assert no_prop.status_code == 403
        assert helper_calls == []

        # R4 must always be blocked even if confirmed=True.
        blocked_r4 = client.post(
            "/api/v1/skydive/execute-action",
            json={
                "action": "hotkey",
                "key": "return",
                "label": "Format disk drive",
                "risk_level": "R4",
                "confirmed": True,
            },
        )
        assert blocked_r4.status_code == 403
        assert helper_calls == []

        # Confirmed R3 WITH valid proposed proposal_id succeeds ONCE, then replay is blocked!
        proposal_id = prop.json()["id"]
        ok = client.post(
            "/api/v1/skydive/execute-action",
            json={
                "action": "click",
                "proposal_id": proposal_id,
                "x_pct": 50,
                "y_pct": 50,
                "label": "Open Finder item",
                "risk_level": "R3",
                "confirmed": True,
            },
        )
        assert ok.status_code == 200
        assert ok.json()["ok"] is True
        assert helper_calls == [["click", "720.0", "450.0"]]

        replay = client.post(
            "/api/v1/skydive/execute-action",
            json={
                "action": "click",
                "proposal_id": proposal_id,
                "x_pct": 50,
                "y_pct": 50,
                "label": "Open Finder item",
                "risk_level": "R3",
                "confirmed": True,
            },
        )
        assert replay.status_code == 403
        assert len(helper_calls) == 1

        # Emergency stop blocks execute-action.
        client.post("/api/v1/system/emergency-stop", json={"reason": "test"})
        paused = client.post(
            "/api/v1/skydive/execute-action",
            json={
                "action": "click",
                "x_pct": 10,
                "y_pct": 10,
                "label": "Safe click",
                "risk_level": "R1",
                "confirmed": True,
            },
        )
        assert paused.status_code == 403


def test_smart_command_routing_modes_and_safety_gates(tmp_path, monkeypatch):
    def make_router_mock(route_dict: dict, reply_text: str = "Done, sir."):
        def _invoke(**kwargs):
            if kwargs.get("response_schema") is not None:
                return fake_generation(route_dict)
            return fake_generation(reply_text)
        return _invoke

    with make_client(tmp_path, monkeypatch) as client:
        # 1. Conversation mode
        monkeypatch.setattr(
            main,
            "_invoke_model_gateway",
            make_router_mock(
                {
                    "mode": "conversation",
                    "objective": "Tell me the speed of light",
                    "tool_name": "",
                    "tool_args_json": "{}",
                    "direct_reply": "Approximately 299,792 kilometres per second, sir.",
                    "risk_hint": "R0",
                }
            ),
        )
        conv = client.post("/api/v1/smart-command", json={"transcript": "speed of light", "source": "wake_voice"})
        assert conv.status_code == 200
        assert conv.json()["mode"] == "conversation"
        assert "299,792" in conv.json()["spoken_reply"]

        # 2. R4 blocked
        monkeypatch.setattr(
            main,
            "_invoke_model_gateway",
            make_router_mock(
                {
                    "mode": "tool_action",
                    "objective": "wipe hard drive",
                    "tool_name": "fs_delete",
                    "tool_args_json": "{}",
                    "direct_reply": "",
                    "risk_hint": "R4",
                }
            ),
        )
        blocked = client.post("/api/v1/smart-command", json={"transcript": "wipe hard drive", "source": "wake_voice"})
        assert blocked.status_code == 200
        assert blocked.json()["mode"] == "blocked"
        assert blocked.json()["risk_level"] == "R4"

        # 3. R3 tool_action queues approval instead of running
        monkeypatch.setattr(
            main,
            "_invoke_model_gateway",
            make_router_mock(
                {
                    "mode": "tool_action",
                    "objective": "delete old note",
                    "tool_name": "fs_delete",
                    "tool_args_json": json.dumps({"path": "old.txt"}),
                    "direct_reply": "",
                    "risk_hint": "R3",
                }
            ),
        )
        apr = client.post("/api/v1/smart-command", json={"transcript": "delete old.txt", "source": "wake_voice"})
        assert apr.status_code == 200
        assert apr.json()["mode"] == "approval_needed"
        assert apr.json()["risk_level"] == "R3"
        approvals = client.get("/api/v1/approval-requests").json()
        assert len(approvals) == 1
        assert approvals[0]["source"] == "Smart Voice"

        # 4. Safe R0 tool_action runs immediately
        monkeypatch.setattr(
            main,
            "_invoke_model_gateway",
            make_router_mock(
                {
                    "mode": "tool_action",
                    "objective": "list workspace files",
                    "tool_name": "fs_list",
                    "tool_args_json": "{}",
                    "direct_reply": "",
                    "risk_hint": "R0",
                },
                reply_text="Your workspace is currently clear, sir.",
            ),
        )
        tool = client.post("/api/v1/smart-command", json={"transcript": "list my workspace", "source": "wake_voice"})
        assert tool.status_code == 200
        assert tool.json()["mode"] == "tool_action"
        assert tool.json()["spoken_reply"] == "Your workspace is currently clear, sir."

        # 5. Skydive guide mode
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        monkeypatch.setattr(skydive, "capture_screen_png", lambda d: ("SKY-ABCDEF0123", "SKY-ABCDEF0123.png", png_bytes))
        monkeypatch.setattr(
            main,
            "_invoke_vision_gateway",
            lambda **kwargs: fake_generation(
                {
                    "frontmost_app": "VS Code",
                    "summary": "You are editing App.tsx.",
                    "spoken_reply": "You are editing App.tsx, sir.",
                    "annotations": [],
                }
            ),
        )
        monkeypatch.setattr(
            main,
            "_invoke_model_gateway",
            make_router_mock(
                {
                    "mode": "skydive_guide",
                    "objective": "what is on my screen",
                    "tool_name": "",
                    "tool_args_json": "{}",
                    "direct_reply": "",
                    "risk_hint": "R0",
                }
            ),
        )
        sky = client.post("/api/v1/smart-command", json={"transcript": "what is on my screen", "source": "wake_voice"})
        assert sky.status_code == 200
        assert sky.json()["mode"] == "skydive_guide"
        assert sky.json()["payload"]["capture_id"] == "SKY-ABCDEF0123"

        # 6. Emergency stop returns 423
        client.post("/api/v1/system/emergency-stop", json={"reason": "pause"})
        stopped = client.post("/api/v1/smart-command", json={"transcript": "hello mars", "source": "wake_voice"})
        assert stopped.status_code == 423
