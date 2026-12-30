# M.A.R.S Experience Plane

A Tauri 2 + React + TypeScript desktop shell and an Expo React Native mobile client for the M.A.R.S personal intelligence system. The desktop control centre features a **J.A.R.V.I.S.-inspired holographic HUD** across eight screens: **HUD Core**, **Voice**, **Skydive**, **Activity**, **Workspace**, **Integrations**, **Memory**, and **Capabilities**.

## Run the local Experience Plane

Install the JavaScript dependencies once:

```sh
npm install
```

Start the local API in one terminal:

```sh
npm run api:dev
```

Start the desktop web preview in another terminal:

```sh
npm run dev
```

The API binds to `127.0.0.1` by default and stores tasks, projects, personal preferences, and project memories in `data/mars-experience.sqlite3`. It only saves tasks; the Supervisor and execution services are not connected yet. Workspace projects can be created and archived locally, and project files can be uploaded, listed, downloaded, and deleted. Files are stored under the local data directory, limited to 50 per project and 15 MB each, and are not sent to a model automatically. Project memories support create, edit, and delete, and remain separate from personal preferences. Personal preferences are shared by desktop and mobile through this local API; neither personal preferences nor project memories are added to model prompts. For private mobile access, use Tailscale Serve to expose the local API over HTTPS and set `MARS_REMOTE_API_TOKEN`. The API requires that bearer token for direct Tailscale connections and for requests carrying Tailscale Serve identity headers, including requests that Serve proxies to localhost. An optional direct Tailscale IPv4 listener is also supported with `MARS_REMOTE_API_HOST` in `100.64.0.0/10`; the dev launcher requires a bearer token and rejects other remote addresses.

To use the command-line interface, run `npm run cli -- status`, `npm run cli -- doctor`, `npm run cli -- models status`, `npm run cli -- agent list`, `npm run cli -- agent manifests`, `npm run cli -- capability list`, `npm run cli -- capability discover --refresh`, `npm run cli -- tools list`, `npm run cli -- extension list`, `npm run cli -- mcp list`, `npm run cli -- integration list`, `npm run cli -- approval list`, `npm run cli -- approval approve <approval-id>`, `npm run cli -- approval reject <approval-id>`, `npm run cli -- audit`, `npm run cli -- logs`, `npm run cli -- stop --reason "..."`, `npm run cli -- resume`, `npm run cli -- research run "<topic>"`, `npm run cli -- search "<query>"`, `npm run cli -- voice voices`, `npm run cli -- briefing --speak`, `npm run cli -- metrics`, `npm run cli -- task list`, `npm run cli -- task inspect <task-id>`, `npm run cli -- task add "Review this project"`, `npm run cli -- task plan "Research and draft a project brief"`, `npm run cli -- task execute <task-id>`, or `npm run cli -- task cancel <task-id>`. Agent and external cloud integration commands report their current disconnected state until credentials are configured. CLI approval decisions are recorded in the shared inbox; `R3` approvals remain unconsumed until redeemed once by the Tool Broker with a matching SHA-256 `action_hash`. `logs` shows saved task history, and `audit` shows Supervisor, Policy Engine, Tool Broker, Extension Manager, provider-probe, and emergency-stop events. For the private remote API, set `MARS_API_BASE_URL` to its Tailscale URL and `MARS_API_TOKEN` to the same bearer token configured on the host. Keep the token in your shell environment or a local secret manager.

## Run the native desktop app

```sh
npm run tauri:dev
```

The native app requires the Rust toolchain and the platform build prerequisites for Tauri 2. On macOS, Xcode Command Line Tools are also required. Stop a separately running Vite preview before starting Tauri dev, because Tauri starts its own Vite server on port 1420. Build a macOS app and DMG with `npm run tauri:build`.

## Run the mobile client

Install the mobile dependencies with `npm --prefix apps/mobile install`, then start Expo with `npm run mobile:start`. Use a development build on iOS or Android; Expo Go does not include the native speech recognition module. From `apps/mobile`, create and install a local development build with `npx expo run:ios` or `npx expo run:android`. Dictation is configured for on-device recognition and only becomes a provider request after you review the text and tap Send. The client stores the host URL and remote token with Expo SecureStore, lists tasks, submits requests, cancels queued tasks, manages shared personal preferences and project memories, supports explicit-submit voice and text conversations, and attaches images or documents to requests. Conversation history stays in the app session; memories and attachments are not sent to a model automatically. Attachments are limited to five files per request and 15 MB per file, validated by the host, and stored locally on the Mac.

For private remote access, install Tailscale on the Mac and phone and sign both into the same tailnet. Add a long random token to `.env.local`:

```env
MARS_REMOTE_API_TOKEN=your-random-token
```

Generate the token locally with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Start the API, then run `tailscale serve 8000` on the Mac. Tailscale Serve prints an HTTPS URL ending in `.ts.net`; enter that URL and the same token in the mobile app. Both devices must be online in the same tailnet. The mobile app requires HTTPS for this remote URL. For a direct Tailscale IPv4 listener instead, also set `MARS_REMOTE_API_HOST` to the Mac's address in `100.64.0.0/10`; that direct endpoint is intended for trusted CLI use, while the mobile client requires the HTTPS Serve URL.

The mobile client currently supports task review, request submission, queued cancellation, shared personal preferences and project memories, project file upload and opening, explicit-submit voice and text chat, an in-app approval inbox, on-device approval alerts, and file or image attachments. Project files stay on the host until you choose Open; M.A.R.S downloads the selected file to device cache and opens the system share sheet. The inbox refreshes with host data while the app is open. On-device alerts are optional and only fire when the app is open and checking for new requests; they contain no request title or detail. Remote push alerts are opt-in; Expo receives the device push token and a generic notice, while approval titles and details stay on the M.A.R.S host. Remote delivery requires an EAS project ID plus configured Apple and Google push credentials; no additional API key belongs in `.env`. Approval decisions are recorded but do not execute actions. Remote Mac controls and running-task cancellation need later Plane One and execution-service work.

### Set up remote push with EAS

Remote approval push is implemented in the app and API. Complete the platform setup below before the mobile app's **Enable** button becomes available. Expo Go cannot receive push notifications for SDK 53 and newer; install an EAS development or preview build on the device you want to test.

1. From `apps/mobile`, sign in to Expo and link or create the M.A.R.S EAS project:

   ```sh
   npx eas-cli@latest login
   npx eas-cli@latest init
   npx eas-cli@latest build:configure
   ```

   `eas init` writes the account owner and `extra.eas.projectId` into `apps/mobile/app.json`. Review and commit those app configuration changes. The EAS project ID is configuration, not an API key.

2. Configure credentials for Android push:

   - Create or select a Firebase project and register an Android app with package name `com.mars.mobile`.
   - Download `google-services.json` into `apps/mobile/google-services.json`. It contains public app identifiers, is ignored by Git, and is included in EAS builds through `.easignore`.
   - In Firebase project settings, create a service-account private key for FCM v1. Keep that JSON outside the repository and out of chat. Upload it to Expo with `npx eas-cli@latest credentials --platform android`; Expo stores it as the project's Android push credential. Never commit or add that key to `.env`.

3. Rebuild and install the Android app after adding the Firebase config. Open M.A.R.S, connect to the host over Tailscale, and tap **Enable** under **Remote push alerts**. The device token is stored on that M.A.R.S host. When an approval is created, the host sends Expo the stored token, a generic title and body, and an `approval.pending` marker; the approval title and details stay on the host. Tapping the alert opens and refreshes the approval inbox. iOS push credentials are a separate setup.

No extra provider key or push API key is needed in `.env`. See Expo's [EAS CLI guide](https://docs.expo.dev/eas/cli/), [push setup guide](https://docs.expo.dev/push-notifications/push-notifications-setup/), and [FCM v1 credentials guide](https://docs.expo.dev/push-notifications/fcm-credentials/) for account and credential steps.

## API configuration

Copy `.env.example` to `.env.local` or `.env` to configure the local API, data directory, or Model Gateway. The API reads `.env.local` first, then uses `.env` for values that are not already set. Gemini is the default primary provider. NVIDIA NIM can be selected for general Model Gateway requests with `MARS_PRIMARY_PROVIDER=nvidia`, `NVIDIA_API_KEY`, and `MARS_NVIDIA_MODEL`; the key alone does not route Voice Centre messages to NVIDIA. The NVIDIA adapter uses the [NIM chat completions API](https://docs.api.nvidia.com/nim/reference/llm-apis). Groq can be added as an optional fallback with `GROQ_API_KEY` and `MARS_GROQ_MODEL`; fallback remains disabled until `MARS_ENABLE_PROVIDER_FALLBACK=true`. Explicit Voice Centre messages use Gemini, with Groq used only when fallback is enabled; they never use NVIDIA. `VITE_` values are bundled into the client; never put model-provider secrets or private access tokens in them. Requests are capped by `MARS_MAX_OUTPUT_TOKENS` and the daily token allowance in `MARS_DAILY_TOKEN_LIMIT`.

The Voice Centre sends a submitted message and up to eight recent local messages to Gemini for a response. If Gemini is unavailable and Groq fallback is enabled, the request may go to Groq; Voice Centre requests never go to NVIDIA. Conversation history stays on the device. The Model Gateway uses stateless requests and records token usage locally without persisting prompts or responses. If a provider omits token counts, the gateway accounts a conservative estimate against the daily allowance. It does not execute tools or tasks. A Groq fallback is opt-in and only runs after a transient primary-provider failure; configure it only if you accept its account's inference terms and limits. NVIDIA NIM is an optional primary provider for general gateway requests. Native macOS speech recognition uses Apple's on-device Speech framework.

## Current scope

All laptop/desktop phases (**Phases 0–8 & foundational Phase 10**) are implemented and verified locally:
- **Phase 0 & 1 (Foundation & Model Gateway):** Local FastAPI + SQLite API, Gemini default (`gemini-3.5-flash-lite`, verified live in ~1.7–2.7 s), selectable NVIDIA NIM primary (`nvidia/nemotron-3.5-lightning-30b-a3b`), opt-in Groq fallback (note: check `GROQ_API_KEY` validity if enabling fallback), strict timeouts, structured JSON Schema validation, daily token accounting, and `POST /api/v1/models/probe`.
- **Phase 2 (Supervisor, Intent & Planning):** Open-domain intent interpretation, opt-in Context Manager with transparent `context_manifest`, DAG plan validation (Kahn's topological sort + cycle rejection), and `POST /api/v1/tasks/plan` / `POST /api/v1/tasks/{id}/plan`.
- **Phase 3 (Capability Registry, Policy Engine & Tool Broker):** Read-only host discovery (`GET /api/v1/capabilities/discovery` + gap checker), independent `R0–R4` Policy Engine (escalates risk upward, blocks `R4`, requires single-use expiring hash-bound approval for `R3`), central Tool Broker (`/api/v1/tools`, `/api/v1/tools/execute`, `/api/v1/tool-calls`), emergency stop/resume (`HTTP 423`), and append-only audit trail.
- **Phase 4 (Extension Manager):** Curated open-source catalog with `DISCOVER → PROPOSE → APPROVE → VERIFY → REMOVE` workflow backed by `R2` approvals; never executes arbitrary install scripts or purchases paid software.
- **Phase 5 (Connectors & MCP Client):** Sandboxed local filesystem (`DATA_DIR/workspace`, `fs_delete` requires `R3` approval), read-only local Git inspector, FFmpeg media studio (`media_inspect`, `media_extract_thumbnail`, real 1280×720 H.264 `.mp4` `media_render_montage`), native macOS helper (telemetry, safe argv-bound notifications, JARVIS voice), SSRF-hardened web fetcher, optional read-only `GITHUB_TOKEN` connector, and isolated stdio MCP JSON-RPC 2.0 client (never leaks host API keys; all discovered tools route through the Tool Broker). Cloud OAuth connectors (Gmail, Calendar, Slack, Discord, Notion, Framer, WhatsApp Business) remain honestly `not_connected` until credentials are configured.
- **Phase 6 (Agents & Coding Orchestrator):** 8 specialist `AgentManifest` roles, DAG executor (`POST /api/v1/tasks/{id}/execute`) with bounded retries, Tool Broker integration, live WebSocket events, automatic pause for `R3` approval and resume after approval, and isolated Git worktree coding orchestrator (`DATA_DIR/worktrees/`).
- **Phase 7 (Research, Knowledge & Creative):** Free public arXiv + Crossref research engine with citation verification, local offline SQLite FTS5 search (`/api/v1/search`), structured creative briefs with original SVG concept generation, and generated asset gallery (`/api/v1/assets`).
- **Phase 8 (Voice, HUD & Standalone Mac App):** Built-in British **JARVIS-style** voice profile powered by macOS `say` (`Daniel`, `en-GB`, default `178 wpm`, validated against installed voices via `--input-file` with Web Speech fallback — no cloned copyrighted actor audio), composed British assistant persona, auto-read toggle, barge-in stop, holographic obsidian-navy HUD with interactive `JarvisCoreOrb` and `Pause FX` / `Play FX` motion control, glowing arc-reactor app icon (`src-tauri/icons/icon.icns`), menu-bar/tray persistence (closing the window keeps the wake listener alive), automatic FastAPI sidecar startup/shutdown when launching `/Applications/M.A.R.S.app`, and opt-in macOS LaunchAgent login-item commands.
- **M.A.R.S Skydive (Live Vision & Computer Control):** Native Swift macOS helper (`scripts/mars_skydive_helper.swift`, compiled to `src-tauri/bin/mars-skydive-helper` and bundled in `M.A.R.S.app`) paired with Gemini multimodal vision (`POST /api/v1/skydive/guide`, `POST /api/v1/skydive/propose-action`, `POST /api/v1/skydive/execute-action`). **Guide Mode (R0)** captures your display and overlays numbered target reticles and spoken instructions. **Execute Mode (R2/R3)** proposes single policy-gated cursor/keyboard/app-launch actions; sensitive screen actions (`delete`, `remove`, `trash`, `password`, `payment`, `send`, `publish`, `deploy`) always escalate to `R3` requiring explicit confirmation, `R4` operations are blocked, and visible screen text is wrapped as untrusted data to block prompt injections.
- **Smart Always-On Voice Input:** Click **ARM WAKE "MARS"** in the top bar (or menu bar tray) to start on-device Apple `SFSpeechRecognizer` listening with seamless ~48 s standby session rotation. Say `"mars"` / `"hey mars"` / `"ok mars"` / `"m.a.r.s"` from anywhere on your Mac (even when the window is hidden), wait for the subtle chime and HUD summon, speak your request, and pause (`silenceDelayMs`, default `1800 ms`, tunable `1000–3500 ms`). M.A.R.S automatically dispatches your spoken prompt through `POST /api/v1/smart-command` to answer directly, run a safe local tool, open a Skydive screen guide, build a morning briefing, run research/creative work, queue `R3` approval requests, or plan and execute multi-step tasks.
- **Phase 10 (Foundational):** Real FFmpeg MP4 preview montage pipeline, executive morning briefing (`/api/v1/briefing`, spoken in JARVIS voice), and SQLite observability metrics (`/api/v1/metrics`).
- **Mobile (Phase 9 — deferred as requested):** Existing Expo client stays API-compatible; mobile push/device work is paused until you return to it.

External user setup still required on macOS: grant **Microphone**, **Speech Recognition**, **Screen Recording**, and **Accessibility** permissions to `M.A.R.S.app` in *System Settings → Privacy & Security* for full always-on wake-word and Skydive control. Rotate `GROQ_API_KEY` if you want optional Groq fallback. OAuth cloud connectors (Gmail, Calendar, Slack, Discord, Notion, Framer, WhatsApp Business) and automated package installation remain intentionally unconfigured/incomplete.
