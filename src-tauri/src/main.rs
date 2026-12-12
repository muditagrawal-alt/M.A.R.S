#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(target_os = "macos")]
mod native_voice {
    use std::{
        sync::{mpsc, Mutex},
        time::Duration,
    };

    use serde::Serialize;
    use speech::{live::LiveRecognition, recognizer::SpeechRecognizer};
    use tauri::{AppHandle, Emitter, State};

    #[derive(Default)]
    pub struct VoiceState(Mutex<Option<ActiveVoice>>);

    struct ActiveVoice {
        recognition: LiveRecognition,
        final_transcript: mpsc::Receiver<String>,
    }

    #[derive(Clone, Serialize)]
    struct TranscriptPayload {
        transcript: String,
        is_final: bool,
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

        let recognizer = match locale.filter(|value| !value.trim().is_empty()) {
            Some(locale) => SpeechRecognizer::with_locale(locale.trim()),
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
}

#[cfg(not(target_os = "macos"))]
mod native_voice {
    use tauri::{AppHandle, State};

    #[derive(Default)]
    pub struct VoiceState;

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
}

fn main() {
    tauri::Builder::default()
        .manage(native_voice::VoiceState::default())
        .invoke_handler(tauri::generate_handler![
            native_voice::start_voice_recognition,
            native_voice::stop_voice_recognition
        ])
        .run(tauri::generate_context!())
        .expect("error while running M.A.R.S desktop application");
}
