# M.A.R.S Experience Plane

A Tauri 2 + React + TypeScript desktop shell for the M.A.R.S personal intelligence system. This first slice focuses on the desktop control centre: Overview, Activity, Workspace, Integrations, Memory, Capabilities, and a voice-aware command composer.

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

The API binds to `127.0.0.1` and stores preview tasks in `data/mars-experience.sqlite3`. It only saves tasks; the Supervisor and execution services are not connected yet. Keep it on loopback; remote access and authentication belong to a later secured phase.

To use the command-line interface, run `npm run cli -- status`, `npm run cli -- doctor`, `npm run cli -- models status`, `npm run cli -- task list`, `npm run cli -- task inspect <task-id>`, `npm run cli -- task add "Review this project"`, or `npm run cli -- task cancel <task-id>`.

## Run the native desktop app

```sh
npm run tauri:dev
```

The native app requires the Rust toolchain and the platform build prerequisites for Tauri 2. On macOS, Xcode Command Line Tools are also required. Stop a separately running Vite preview before starting Tauri dev, because Tauri starts its own Vite server on port 1420. Build a macOS app and DMG with `npm run tauri:build`.

## API configuration

Copy `.env.example` to `.env.local` or `.env` to configure the local API, data directory, or Model Gateway. The API reads `.env.local` first, then uses `.env` for values that are not already set. To enable Gemini, set `GEMINI_API_KEY` in either file and keep it backend-only. Groq can be added as an optional fallback with `GROQ_API_KEY` and `MARS_GROQ_MODEL`; fallback remains disabled until `MARS_ENABLE_PROVIDER_FALLBACK=true`. `VITE_` values are bundled into the client; never put model-provider secrets or private access tokens in them. The default model is `gemini-3.8-flash`; requests are capped by `MARS_MAX_OUTPUT_TOKENS` and the daily token allowance in `MARS_DAILY_TOKEN_LIMIT`.

The Model Gateway sends stateless Gemini Interactions requests and records token usage locally without persisting prompts or responses. If a provider omits token counts, the gateway accounts a conservative estimate against the daily allowance. It does not execute tools or tasks. A Groq fallback is opt-in and only runs after a transient primary-provider failure; configure it only if you accept its account's inference terms and limits. Native macOS voice input uses Apple's on-device Speech framework and does not require a model-provider key.

## Current scope

The desktop screens, local task API, WebSocket task events, and CLI are implemented as the first Experience Plane slice. The API supports task creation, listing, inspection, and cancellation while a task is queued; the CLI exposes the same local task flow and can check local service health. The backend Model Gateway supports stateless Gemini requests, structured outputs, local usage accounting, and an explicitly enabled Groq fallback; inference stays inactive until a provider is configured. The web preview uses host speech support when available; the macOS app routes voice input through Apple's on-device Speech framework after microphone and speech permissions are granted. Native voice recognition currently requires macOS 13 or later. Task planning and execution, application integrations, cross-device memory, and approval enforcement remain future slices. The UI labels preview data and unavailable connections rather than presenting them as live.
