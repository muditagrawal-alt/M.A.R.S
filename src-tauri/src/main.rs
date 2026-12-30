#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    fs::{self, OpenOptions},
    io::{Read, Write},
    net::{SocketAddr, TcpStream},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        Mutex,
    },
    time::Duration,
};

use serde::Serialize;
use tauri::{
    image::Image,
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, Manager, RunEvent, WindowEvent,
};

const API_ADDR: &str = "127.0.0.1:8000";
const LAUNCH_AGENT_LABEL: &str = "com.mars.personalintelligence";

#[derive(Default)]
struct AppLifecycle {
    quitting: AtomicBool,
    sidecar: Mutex<Option<Child>>,
    wake_menu_item: Mutex<Option<MenuItem<tauri::Wry>>>,
    login_menu_item: Mutex<Option<MenuItem<tauri::Wry>>>,
}

#[derive(Clone, Serialize)]
struct WakeStatusPayload {
    armed: bool,
    capturing: bool,
}

#[derive(Clone, Serialize)]
struct SmartTranscriptPayload {
    transcript: String,
}

#[derive(Clone, Serialize)]
struct SmartPromptReadyPayload {
    prompt: String,
}

fn resolve_project_root() -> Option<PathBuf> {
    if let Ok(env_root) = std::env::var("MARS_PROJECT_ROOT") {
        let p = PathBuf::from(env_root);
        if p.join("apps/api/pyproject.toml").is_file() {
            return Some(p);
        }
    }
    if let Some(compile_root) = Path::new(env!("CARGO_MANIFEST_DIR")).parent() {
        if compile_root.join("apps/api/pyproject.toml").is_file() {
            return Some(compile_root.to_path_buf());
        }
    }
    if let Ok(home) = std::env::var("HOME") {
        let candidate = PathBuf::from(home).join("Projects/MARS");
        if candidate.join("apps/api/pyproject.toml").is_file() {
            return Some(candidate);
        }
    }
    None
}

fn api_is_healthy() -> bool {
    let Ok(addr) = API_ADDR.parse::<SocketAddr>() else {
        return false;
    };
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(350)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(350)));
    let req = format!("GET /health HTTP/1.1\r\nHost: {API_ADDR}\r\nConnection: close\r\n\r\n");
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 128];
    let n = stream.read(&mut buf).unwrap_or(0);
    if n == 0 {
        return false;
    }
    let resp = String::from_utf8_lossy(&buf[..n]);
    resp.contains("200")
}

fn start_api_sidecar(lifecycle: &AppLifecycle) {
    if api_is_healthy() {
        return;
    }
    let Some(root) = resolve_project_root() else {
        return;
    };
    let data_dir = root.join("data");
    let _ = fs::create_dir_all(&data_dir);
    let log_path = data_dir.join("mars-sidecar.log");

    let open_log = || -> (Stdio, Stdio) {
        if let Ok(file) = OpenOptions::new().create(true).append(true).open(&log_path) {
            if let Ok(err_file) = file.try_clone() {
                return (Stdio::from(file), Stdio::from(err_file));
            }
        }
        (Stdio::null(), Stdio::null())
    };

    let venv_uvicorn = root.join("apps/api/.venv/bin/uvicorn");
    let (stdout_cfg, stderr_cfg) = open_log();
    let child = if venv_uvicorn.is_file() {
        Command::new(&venv_uvicorn)
            .args(["mars_api.main:app", "--host", "127.0.0.1", "--port", "8000"])
            .current_dir(&root)
            .stdin(Stdio::null())
            .stdout(stdout_cfg)
            .stderr(stderr_cfg)
            .spawn()
            .ok()
    } else {
        let uv_bin = ["/opt/homebrew/bin/uv", "/usr/local/bin/uv"]
            .into_iter()
            .find(|path| Path::new(path).is_file())
            .unwrap_or("uv");
        Command::new(uv_bin)
            .args([
                "run",
                "--project",
                &root.join("apps/api").to_string_lossy(),
                "uvicorn",
                "mars_api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
            ])
            .current_dir(&root)
            .stdin(Stdio::null())
            .stdout(stdout_cfg)
            .stderr(stderr_cfg)
            .spawn()
            .ok()
    };

    if let Some(child) = child {
        if let Ok(mut guard) = lifecycle.sidecar.lock() {
            *guard = Some(child);
        }
    }
}

fn stop_api_sidecar(lifecycle: &AppLifecycle) {
    if let Ok(mut guard) = lifecycle.sidecar.lock() {
        if let Some(mut child) = guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn reveal_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn update_wake_menu_label(app: &AppHandle, armed: bool) {
    let lifecycle = app.state::<AppLifecycle>();
    if let Ok(guard) = lifecycle.wake_menu_item.lock() {
        if let Some(item) = guard.as_ref() {
            let label = if armed {
                "Pause Wake \"MARS\""
            } else {
                "Arm Wake \"MARS\""
            };
            let _ = item.set_text(label);
        }
    };
}

/// Extract text spoken *after* natural wake phrases and common Apple Speech phonetic variants.
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn extract_after_wake(input: &str) -> Option<String> {
    // ASCII lowercase preserves byte lengths 1-to-1 with `input`, preventing UTF-8 slice panics.
    let lower = input.to_ascii_lowercase();
    let bytes = lower.as_bytes();
    let triggers = [
        "excuse me mars",
        "good morning mars",
        "good evening mars",
        "wake up mars",
        "hey mars",
        "hey marz",
        "hi mars",
        "hello mars",
        "yo mars",
        "okay mars",
        "okay marz",
        "ok mars",
        "ok marz",
        "m.a.r.s.",
        "m.a.r.s",
        "marrs",
        "marz",
        "mars",
    ];

    for trigger in triggers {
        let mut search_from = 0;
        while let Some(rel) = lower[search_from..].find(trigger) {
            let start = search_from + rel;
            let end = start + trigger.len();
            let before_ok = start == 0 || !bytes[start - 1].is_ascii_alphanumeric();
            let after_ok = end == bytes.len() || !bytes[end].is_ascii_alphanumeric();
            if before_ok && after_ok {
                let tail = input[end..]
                    .trim_start_matches(|c: char| c.is_whitespace() || matches!(c, ',' | ':' | ';' | '.' | '-' | '!' | '?'))
                    .trim();
                return Some(tail.to_string());
            }
            search_from = start + 1;
        }
    }
    None
}

#[cfg(target_os = "macos")]
mod native_voice {
    use std::{
        process::Command,
        sync::{
            atomic::{AtomicBool, Ordering},
            mpsc, Arc, Mutex,
        },
        thread,
        time::{Duration, Instant},
    };

    use serde::Serialize;
    use speech::{live::LiveRecognition, recognizer::SpeechRecognizer};
    use tauri::{AppHandle, Emitter, State};

    use super::{
        extract_after_wake, reveal_main_window, update_wake_menu_label, SmartPromptReadyPayload,
        SmartTranscriptPayload, WakeStatusPayload,
    };

    #[derive(Default)]
    pub struct VoiceState(pub Mutex<Option<ActiveVoice>>);

    pub struct ActiveVoice {
        recognition: LiveRecognition,
        final_transcript: mpsc::Receiver<String>,
    }

    #[derive(Default)]
    pub struct WakeState(pub Mutex<Option<WakeController>>);

    pub struct WakeController {
        stop_flag: Arc<AtomicBool>,
        capturing: Arc<AtomicBool>,
        locale: Option<String>,
        silence_ms: u64,
    }

    #[derive(Default)]
    struct WakeBuffer {
        phase_capturing: bool,
        captured_prompt: String,
        last_change_at: Option<Instant>,
        wake_at: Option<Instant>,
        apple_final: bool,
    }

    #[derive(Clone, Serialize)]
    struct TranscriptPayload {
        transcript: String,
        is_final: bool,
    }

    fn play_wake_chime() {
        thread::spawn(|| {
            let _ = Command::new("/usr/bin/afplay")
                .arg("/System/Library/Sounds/Tink.aiff")
                .status();
        });
    }

    fn speak_wake_acknowledgment() {
        thread::spawn(|| {
            let _ = Command::new("/usr/bin/say")
                .args(["-v", "Daniel", "-r", "185", "Yes, sir?"])
                .status();
        });
    }

    fn ensure_authorized_recognizer(locale: Option<&str>) -> Result<SpeechRecognizer, String> {
        let mut authorization = SpeechRecognizer::authorization_status();
        if !authorization.is_authorized() {
            authorization = SpeechRecognizer::request_authorization()
                .map_err(|error| format!("Speech permission request failed: {error:?}"))?;
        }
        if !authorization.is_authorized() {
            return Err(
                "Allow M.A.R.S speech recognition in macOS Privacy & Security settings."
                    .to_string(),
            );
        }

        let recognizer = match locale.map(str::trim).filter(|value| !value.is_empty()) {
            Some(loc) => SpeechRecognizer::with_locale(loc),
            None => Ok(SpeechRecognizer::new()),
        }
        .map_err(|error| format!("Speech recognizer could not start: {error:?}"))?;

        if !recognizer.is_available() {
            return Err("Apple Speech is unavailable for the selected language.".to_string());
        }
        if !recognizer
            .supports_on_device_recognition()
            .map_err(|error| format!("On-device speech check failed: {error:?}"))?
        {
            return Err(
                "On-device speech recognition is unavailable for the selected language."
                    .to_string(),
            );
        }
        Ok(recognizer)
    }

    #[tauri::command]
    pub fn start_voice_recognition(
        app: AppHandle,
        state: State<'_, VoiceState>,
        locale: Option<String>,
    ) -> Result<(), String> {
        let mut active = state
            .0
            .lock()
            .map_err(|_| "Voice input state is unavailable.".to_string())?;
        if active.is_some() {
            return Err("Voice input is already active.".to_string());
        }

        let recognizer = ensure_authorized_recognizer(locale.as_deref())?;
        let event_app = app.clone();
        let (final_sender, final_receiver) = mpsc::channel();
        let session = LiveRecognition::start_accumulated(&recognizer, move |update| {
            let transcript = update.transcript;
            let is_final = update.is_final;
            let _ = event_app.emit(
                "mars-voice-transcript",
                TranscriptPayload {
                    transcript: transcript.clone(),
                    is_final,
                },
            );
            if is_final {
                let _ = final_sender.send(transcript);
            }
        })
        .map_err(|error| format!("Microphone input could not start: {error:?}"))?;

        *active = Some(ActiveVoice {
            recognition: session,
            final_transcript: final_receiver,
        });
        Ok(())
    }

    #[tauri::command]
    pub async fn stop_voice_recognition(state: State<'_, VoiceState>) -> Result<String, String> {
        let active = state
            .0
            .lock()
            .map_err(|_| "Voice input state is unavailable.".to_string())?
            .take();
        let Some(active) = active else {
            return Ok(String::new());
        };

        tauri::async_runtime::spawn_blocking(move || {
            active.recognition.end_audio();
            active
                .final_transcript
                .recv_timeout(Duration::from_secs(2))
                .unwrap_or_default()
        })
        .await
        .map_err(|_| "Voice input could not finish cleanly.".to_string())
    }

    pub fn spawn_wake_loop(
        app: AppHandle,
        wake_state: &WakeState,
        locale: Option<String>,
        silence_ms: u64,
    ) -> Result<(), String> {
        let clamped_silence = silence_ms.clamp(800, 6000);
        // Validate authorization & on-device support synchronously so UI gets immediate feedback.
        let _ = ensure_authorized_recognizer(locale.as_deref())?;

        let mut guard = wake_state
            .0
            .lock()
            .map_err(|_| "Wake listener state is unavailable.".to_string())?;
        if guard.is_some() {
            return Ok(());
        }

        let stop_flag = Arc::new(AtomicBool::new(false));
        let capturing_flag = Arc::new(AtomicBool::new(false));
        *guard = Some(WakeController {
            stop_flag: Arc::clone(&stop_flag),
            capturing: Arc::clone(&capturing_flag),
            locale: locale.clone(),
            silence_ms: clamped_silence,
        });
        drop(guard);

        update_wake_menu_label(&app, true);
        let _ = app.emit(
            "mars-wake-status",
            WakeStatusPayload {
                armed: true,
                capturing: false,
            },
        );

        let thread_app = app;
        thread::spawn(move || {
            let silence_window = Duration::from_millis(clamped_silence);
            let idle_timeout = Duration::from_secs(7);
            let standby_rotate = Duration::from_secs(48);
            let hard_session_cap = Duration::from_secs(56);

            while !stop_flag.load(Ordering::Relaxed) {
                let recognizer = match ensure_authorized_recognizer(locale.as_deref()) {
                    Ok(rec) => rec,
                    Err(_) => {
                        thread::sleep(Duration::from_secs(2));
                        continue;
                    }
                };

                let buffer = Arc::new(Mutex::new(WakeBuffer::default()));
                let cb_buffer = Arc::clone(&buffer);
                let cb_app = thread_app.clone();
                let cb_capturing = Arc::clone(&capturing_flag);

                let session = match LiveRecognition::start_accumulated(&recognizer, move |update| {
                    let transcript = update.transcript.trim().to_string();
                    let is_final = update.is_final;
                    let mut should_emit_wake = false;
                    let mut acknowledge_only = false;
                    let mut emit_transcript: Option<String> = None;

                    if let Ok(mut buf) = cb_buffer.lock() {
                        if !buf.phase_capturing {
                            if let Some(tail) = extract_after_wake(&transcript) {
                                buf.phase_capturing = true;
                                buf.wake_at = Some(Instant::now());
                                should_emit_wake = true;
                                cb_capturing.store(true, Ordering::Relaxed);
                                if tail.is_empty() {
                                    acknowledge_only = true;
                                } else {
                                    buf.captured_prompt = tail.clone();
                                    buf.last_change_at = Some(Instant::now());
                                    emit_transcript = Some(tail);
                                }
                            }
                        } else {
                            let extracted = extract_after_wake(&transcript).unwrap_or(transcript);
                            let cleaned = extracted.trim().to_string();
                            if !cleaned.is_empty() && cleaned != buf.captured_prompt {
                                buf.captured_prompt = cleaned.clone();
                                buf.last_change_at = Some(Instant::now());
                                emit_transcript = Some(cleaned);
                            }
                        }
                        if is_final {
                            buf.apple_final = true;
                        }
                    }

                    if should_emit_wake {
                        play_wake_chime();
                        if acknowledge_only {
                            speak_wake_acknowledgment();
                        }
                        reveal_main_window(&cb_app);
                        let _ = cb_app.emit("mars-wake-detected", ());
                        let _ = cb_app.emit(
                            "mars-wake-status",
                            WakeStatusPayload {
                                armed: true,
                                capturing: true,
                            },
                        );
                    }
                    if let Some(text) = emit_transcript {
                        let _ = cb_app.emit(
                            "mars-smart-transcript",
                            SmartTranscriptPayload { transcript: text },
                        );
                    }
                }) {
                    Ok(session) => session,
                    Err(_) => {
                        thread::sleep(Duration::from_secs(2));
                        continue;
                    }
                };

                let started_at = Instant::now();
                let mut cycle_session = false;
                let mut ready_prompt: Option<String> = None;
                let mut reset_idle = false;

                while !stop_flag.load(Ordering::Relaxed) && !cycle_session {
                    thread::sleep(Duration::from_millis(120));
                    let elapsed = started_at.elapsed();

                    if let Ok(mut buf) = buffer.lock() {
                        if buf.phase_capturing {
                            let quiet_for = buf.last_change_at.map(|t| t.elapsed());
                            let wake_for = buf.wake_at.map(|t| t.elapsed());
                            if !buf.captured_prompt.is_empty()
                                && (buf.apple_final
                                    || quiet_for.is_some_and(|d| d >= silence_window)
                                    || elapsed >= hard_session_cap)
                            {
                                ready_prompt = Some(std::mem::take(&mut buf.captured_prompt));
                                buf.phase_capturing = false;
                                capturing_flag.store(false, Ordering::Relaxed);
                                cycle_session = true;
                            } else if buf.captured_prompt.is_empty()
                                && (buf.apple_final
                                    || wake_for.is_some_and(|d| d >= idle_timeout)
                                    || elapsed >= hard_session_cap)
                            {
                                buf.phase_capturing = false;
                                capturing_flag.store(false, Ordering::Relaxed);
                                reset_idle = true;
                                cycle_session = true;
                            }
                        } else if buf.apple_final || elapsed >= standby_rotate {
                            cycle_session = true;
                        }
                    }
                }

                session.cancel();
                drop(session);

                if let Some(prompt) = ready_prompt {
                    let _ = thread_app.emit(
                        "mars-wake-status",
                        WakeStatusPayload {
                            armed: !stop_flag.load(Ordering::Relaxed),
                            capturing: false,
                        },
                    );
                    let _ = thread_app.emit(
                        "mars-smart-prompt-ready",
                        SmartPromptReadyPayload { prompt },
                    );
                } else if reset_idle {
                    let _ = thread_app.emit(
                        "mars-wake-status",
                        WakeStatusPayload {
                            armed: !stop_flag.load(Ordering::Relaxed),
                            capturing: false,
                        },
                    );
                }

                if !stop_flag.load(Ordering::Relaxed) {
                    thread::sleep(Duration::from_millis(160));
                }
            }

            capturing_flag.store(false, Ordering::Relaxed);
            update_wake_menu_label(&thread_app, false);
            let _ = thread_app.emit(
                "mars-wake-status",
                WakeStatusPayload {
                    armed: false,
                    capturing: false,
                },
            );
        });

        Ok(())
    }

    pub fn auto_arm_if_authorized(app: &AppHandle, wake_state: &WakeState) {
        // Never trigger unsolicited macOS permission popups at login — auto-arm only once already authorized.
        if SpeechRecognizer::authorization_status().is_authorized() {
            let _ = spawn_wake_loop(app.clone(), wake_state, None, 1800);
        }
    }

    pub fn halt_wake_loop(app: &AppHandle, wake_state: &WakeState) {
        if let Ok(mut guard) = wake_state.0.lock() {
            if let Some(controller) = guard.take() {
                controller.stop_flag.store(true, Ordering::Relaxed);
            }
        }
        update_wake_menu_label(app, false);
        let _ = app.emit(
            "mars-wake-status",
            WakeStatusPayload {
                armed: false,
                capturing: false,
            },
        );
    }

    pub fn toggle_wake_loop(app: &AppHandle, wake_state: &WakeState) -> bool {
        let is_armed = wake_state.0.lock().map(|g| g.is_some()).unwrap_or(false);
        if is_armed {
            halt_wake_loop(app, wake_state);
            false
        } else {
            spawn_wake_loop(app.clone(), wake_state, None, 1800).is_ok()
        }
    }

    #[tauri::command]
    pub fn start_wake_listener(
        app: AppHandle,
        state: State<'_, WakeState>,
        locale: Option<String>,
        silence_ms: Option<u64>,
    ) -> Result<(), String> {
        // Restart cleanly if locale or silence window changed.
        if let Ok(guard) = state.0.lock() {
            if let Some(ctrl) = guard.as_ref() {
                let same_locale = ctrl.locale == locale;
                let same_silence = ctrl.silence_ms == silence_ms.unwrap_or(1800).clamp(800, 6000);
                if same_locale && same_silence {
                    return Ok(());
                }
            }
        }
        halt_wake_loop(&app, &state);
        spawn_wake_loop(app, &state, locale, silence_ms.unwrap_or(1800))
    }

    #[tauri::command]
    pub fn stop_wake_listener(app: AppHandle, state: State<'_, WakeState>) -> Result<(), String> {
        halt_wake_loop(&app, &state);
        Ok(())
    }

    #[tauri::command]
    pub fn get_wake_status(state: State<'_, WakeState>) -> WakeStatusPayload {
        if let Ok(guard) = state.0.lock() {
            if let Some(ctrl) = guard.as_ref() {
                return WakeStatusPayload {
                    armed: true,
                    capturing: ctrl.capturing.load(Ordering::Relaxed),
                };
            }
        }
        WakeStatusPayload {
            armed: false,
            capturing: false,
        }
    }
}

#[cfg(not(target_os = "macos"))]
mod native_voice {
    use tauri::{AppHandle, State};

    use super::WakeStatusPayload;

    #[derive(Default)]
    pub struct VoiceState;

    #[derive(Default)]
    pub struct WakeState;

    #[tauri::command]
    pub fn start_voice_recognition(
        _app: AppHandle,
        _state: State<'_, VoiceState>,
        _locale: Option<String>,
    ) -> Result<(), String> {
        Err("Native speech recognition is currently available on macOS only.".to_string())
    }

    #[tauri::command]
    pub async fn stop_voice_recognition(_state: State<'_, VoiceState>) -> Result<String, String> {
        Ok(String::new())
    }

    pub fn auto_arm_if_authorized(_app: &AppHandle, _wake_state: &WakeState) {}
    pub fn halt_wake_loop(_app: &AppHandle, _wake_state: &WakeState) {}
    pub fn toggle_wake_loop(_app: &AppHandle, _wake_state: &WakeState) -> bool {
        false
    }

    #[tauri::command]
    pub fn start_wake_listener(
        _app: AppHandle,
        _state: State<'_, WakeState>,
        _locale: Option<String>,
        _silence_ms: Option<u64>,
    ) -> Result<(), String> {
        Err("Always-on native wake listening is currently available on macOS only.".to_string())
    }

    #[tauri::command]
    pub fn stop_wake_listener(_app: AppHandle, _state: State<'_, WakeState>) -> Result<(), String> {
        Ok(())
    }

    #[tauri::command]
    pub fn get_wake_status(_state: State<'_, WakeState>) -> WakeStatusPayload {
        WakeStatusPayload {
            armed: false,
            capturing: false,
        }
    }
}

#[tauri::command]
fn show_hud_window(app: AppHandle) {
    reveal_main_window(&app);
}

fn login_agent_path() -> Option<PathBuf> {
    std::env::var("HOME")
        .ok()
        .map(|h| PathBuf::from(h).join(format!("Library/LaunchAgents/{LAUNCH_AGENT_LABEL}.plist")))
}

#[tauri::command]
fn get_login_item_status() -> bool {
    login_agent_path().is_some_and(|p| p.is_file())
}

fn update_login_menu_label(app: &AppHandle, enabled: bool) {
    let lifecycle = app.state::<AppLifecycle>();
    if let Ok(guard) = lifecycle.login_menu_item.lock() {
        if let Some(item) = guard.as_ref() {
            let label = if enabled {
                "Launch at Login: ON"
            } else {
                "Launch at Login: OFF"
            };
            let _ = item.set_text(label);
        }
    };
}

#[tauri::command]
fn enable_login_item(app: AppHandle) -> Result<bool, String> {
    let path = login_agent_path().ok_or("HOME directory is unavailable.")?;
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("Could not prepare LaunchAgents: {e}"))?;
    }
    let exe = std::env::current_exe().map_err(|e| format!("Could not locate app binary: {e}"))?;
    let exe_escaped = exe
        .to_string_lossy()
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;");
    let plist = format!(
        r#"<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{LAUNCH_AGENT_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{exe_escaped}</string>
    <string>--hidden</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <false/>
</dict>
</plist>
"#
    );
    fs::write(&path, plist).map_err(|e| format!("Could not write LaunchAgent: {e}"))?;
    update_login_menu_label(&app, true);
    Ok(true)
}

#[tauri::command]
fn disable_login_item(app: AppHandle) -> Result<bool, String> {
    if let Some(path) = login_agent_path() {
        if path.is_file() {
            fs::remove_file(&path).map_err(|e| format!("Could not remove LaunchAgent: {e}"))?;
        }
    }
    update_login_menu_label(&app, false);
    Ok(false)
}

fn setup_tray(app: &AppHandle) -> tauri::Result<()> {
    let open_hud = MenuItem::with_id(app, "show-hud", "Open M.A.R.S HUD", true, None::<&str>)?;
    let toggle_wake =
        MenuItem::with_id(app, "toggle-wake", "Arm Wake \"MARS\"", true, None::<&str>)?;
    let login_enabled = get_login_item_status();
    let toggle_login = MenuItem::with_id(
        app,
        "toggle-login",
        if login_enabled {
            "Launch at Login: ON"
        } else {
            "Launch at Login: OFF"
        },
        true,
        None::<&str>,
    )?;
    let open_skydive =
        MenuItem::with_id(app, "open-skydive", "Launch Skydive", true, None::<&str>)?;
    let sep = PredefinedMenuItem::separator(app)?;
    let quit = MenuItem::with_id(app, "quit", "Quit M.A.R.S", true, None::<&str>)?;

    let menu = Menu::with_items(app, &[&open_hud, &toggle_wake, &toggle_login, &open_skydive, &sep, &quit])?;
    if let Ok(mut guard) = app.state::<AppLifecycle>().wake_menu_item.lock() {
        *guard = Some(toggle_wake);
    }
    if let Ok(mut guard) = app.state::<AppLifecycle>().login_menu_item.lock() {
        *guard = Some(toggle_login);
    }

    let mut builder = TrayIconBuilder::with_id("mars-tray")
        .menu(&menu)
        .tooltip("M.A.R.S — Stark HUD")
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "show-hud" => reveal_main_window(app),
            "toggle-wake" => {
                let wake_state = app.state::<native_voice::WakeState>();
                let armed = native_voice::toggle_wake_loop(app, &wake_state);
                if armed {
                    reveal_main_window(app);
                }
            }
            "toggle-login" => {
                if get_login_item_status() {
                    let _ = disable_login_item(app.clone());
                } else {
                    let _ = enable_login_item(app.clone());
                }
            }
            "open-skydive" => {
                reveal_main_window(app);
                let _ = app.emit("mars-open-skydive", ());
            }
            "quit" => {
                let lifecycle = app.state::<AppLifecycle>();
                lifecycle.quitting.store(true, Ordering::Relaxed);
                native_voice::halt_wake_loop(app, &app.state::<native_voice::WakeState>());
                stop_api_sidecar(&lifecycle);
                app.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                reveal_main_window(tray.app_handle());
            }
        });

    if let Ok(icon) = Image::from_bytes(include_bytes!("../icons/icon.png")) {
        builder = builder.icon(icon);
    }
    builder.build(app)?;
    Ok(())
}

fn main() {
    let app = tauri::Builder::default()
        .manage(AppLifecycle::default())
        .manage(native_voice::VoiceState::default())
        .manage(native_voice::WakeState::default())
        .setup(|app| {
            start_api_sidecar(&app.state::<AppLifecycle>());
            let _ = setup_tray(app.handle());
            if std::env::args().any(|arg| arg == "--hidden") {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.hide();
                }
            }
            // Auto-arm always-on "Mars" / "Hey Mars" wake listening when speech permission is already granted.
            native_voice::auto_arm_if_authorized(app.handle(), &app.state::<native_voice::WakeState>());
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                let lifecycle = window.app_handle().state::<AppLifecycle>();
                if !lifecycle.quitting.load(Ordering::Relaxed) {
                    // Keep M.A.R.S alive in the menu bar so always-on wake word keeps working.
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            native_voice::start_voice_recognition,
            native_voice::stop_voice_recognition,
            native_voice::start_wake_listener,
            native_voice::stop_wake_listener,
            native_voice::get_wake_status,
            show_hud_window,
            get_login_item_status,
            enable_login_item,
            disable_login_item,
        ])
        .build(tauri::generate_context!())
        .expect("error while building M.A.R.S desktop application");

    app.run(|app_handle, event| match event {
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { .. } => {
            reveal_main_window(app_handle);
        }
        RunEvent::ExitRequested { api, .. } => {
            let lifecycle = app_handle.state::<AppLifecycle>();
            if !lifecycle.quitting.load(Ordering::Relaxed) {
                api.prevent_exit();
            }
        }
        RunEvent::Exit => {
            let lifecycle = app_handle.state::<AppLifecycle>();
            native_voice::halt_wake_loop(app_handle, &app_handle.state::<native_voice::WakeState>());
            stop_api_sidecar(&lifecycle);
        }
        _ => {}
    });
}

#[cfg(test)]
mod tests {
    use super::extract_after_wake;

    #[test]
    fn wake_phrase_matches_variants_and_strips_punctuation() {
        assert_eq!(extract_after_wake("Mars, what is my status?"), Some("what is my status?".to_string()));
        assert_eq!(extract_after_wake("hey mars open safari"), Some("open safari".to_string()));
        assert_eq!(extract_after_wake("hi mars"), Some("".to_string()));
        assert_eq!(extract_after_wake("Hello Mars! give me a briefing"), Some("give me a briefing".to_string()));
        assert_eq!(extract_after_wake("yo mars check my screen"), Some("check my screen".to_string()));
        assert_eq!(extract_after_wake("wake up mars"), Some("".to_string()));
        assert_eq!(extract_after_wake("hey marz what time is it"), Some("what time is it".to_string()));
        assert_eq!(extract_after_wake("Okay Mars: give me a briefing"), Some("give me a briefing".to_string()));
        assert_eq!(extract_after_wake("M.A.R.S. check the screen"), Some("check the screen".to_string()));
        assert_eq!(extract_after_wake("uh background noise mars"), Some("".to_string()));
    }

    #[test]
    fn wake_phrase_ignores_partial_words() {
        assert_eq!(extract_after_wake("I bought a marshmallow"), None);
        assert_eq!(extract_after_wake("Martial arts class"), None);
        assert_eq!(extract_after_wake("Good morning"), None);
    }

    #[test]
    fn wake_phrase_handles_multibyte_unicode_safely() {
        assert_eq!(
            extract_after_wake("İstanbul café — hey mars check status"),
            Some("check status".to_string())
        );
    }
}