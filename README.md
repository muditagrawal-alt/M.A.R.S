# M.A.R.S Experience Plane

A Tauri 2 + React + TypeScript desktop shell and an Expo React Native mobile client for the M.A.R.S personal intelligence system. The desktop control centre includes Overview, Voice, Activity, Workspace, Integrations, Memory, and Capabilities.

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

To use the command-line interface, run `npm run cli -- status`, `npm run cli -- doctor`, `npm run cli -- models status`, `npm run cli -- agent list`, `npm run cli -- capability list`, `npm run cli -- capability discover --refresh`, `npm run cli -- integration list`, `npm run cli -- approval list`, `npm run cli -- approval approve <approval-id>`, `npm run cli -- approval reject <approval-id>`, `npm run cli -- audit`, `npm run cli -- logs`, `npm run cli -- stop --reason "..."`, `npm run cli -- resume`, `npm run cli -- task list`, `npm run cli -- task inspect <task-id>`, `npm run cli -- task add "Review this project"`, `npm run cli -- task plan "Research and draft a project brief"`, or `npm run cli -- task cancel <task-id>`. Agent and integration commands report their current disconnected state. CLI approval decisions are recorded in the shared inbox; they do not execute actions. `logs` shows saved task history, and `audit` shows Supervisor, Policy Engine, approval, provider-probe, and emergency-stop events. For the private remote API, set `MARS_API_BASE_URL` to its Tailscale URL and `MARS_API_TOKEN` to the same bearer token configured on the host. Keep the token in your shell environment or a local secret manager.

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

The desktop shell, Voice Centre, Supervisor intent & DAG planning engine, local capability discovery & gap checker, independent R0–R4 Policy Engine with hash-bound expiring approvals, emergency stop control, append-only audit history, local task and project API, authenticated Tailscale access, Expo mobile task client, and CLI are implemented. The API supports task creation, Supervisor planning (`POST /api/v1/tasks/plan` and `POST /api/v1/tasks/{id}/plan` with explicit opt-in context controls), task attachment upload/download/delete, listing, inspection, queued cancellation (cascading to active plan nodes), project create/archive, project-file CRUD, project-memory CRUD, shared personal preference CRUD, approval request recording and decisions (single-use, expiring, hash-bound for policy-generated R3 steps), audit events, emergency stop/resume, opt-in push token registration, explicit model provider probing (`POST /api/v1/models/probe`), and read-only host capability discovery (`GET /api/v1/capabilities/discovery` and `POST /api/v1/capabilities/gaps`). Voice history and speech settings remain local to each device; personal preferences and project memories are stored on the host and are never added to Voice Centre prompts (and only enter Supervisor planning when explicitly opted in per request). The Voice Centre supports explicit-submit text or speech conversations and read-aloud playback. Submitted conversations route only to Gemini and an explicitly enabled Groq fallback; task execution remains disconnected. Approval decisions are recorded but do not execute actions. Push payloads contain a generic notice and no approval title or details. The Model Gateway supports Gemini, a selectable NVIDIA NIM primary for general requests, structured outputs, and local usage accounting. Live provider connectivity has not yet been verified successfully. Mobile dictation uses on-device recognition in a custom iOS or Android development build; native microphone behavior has not been exercised on a device in this environment. Mobile users can upload project files and open selected files through the system share sheet. On-device approval alerts use local notifications while the app is open and polling; remote delivery needs EAS/APNs/FCM setup and has not been tested on a device. The web preview uses host speech support when available; the macOS app routes voice input through Apple's on-device Speech framework after microphone and speech permissions are granted. Native voice recognition currently requires macOS 13 or later. Wake-word activation, continuous hands-free conversation, remote Mac controls, research reports, generated assets, third-party integrations, MCP tool execution, Extension Manager installs, and task execution remain incomplete.
