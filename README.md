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

To use the command-line interface, run `npm run cli -- status`, `npm run cli -- doctor`, `npm run cli -- task list`, `npm run cli -- task inspect <task-id>`, `npm run cli -- task add "Review this project"`, or `npm run cli -- task cancel <task-id>`.

## Run the native desktop app

```sh
npm run tauri:dev
```

The native app requires the Rust toolchain and the platform build prerequisites for Tauri 2. On macOS, Xcode Command Line Tools are also required. Stop a separately running Vite preview before starting Tauri dev, because Tauri starts its own Vite server on port 1420. Build a macOS app and DMG with `npm run tauri:build`.

## API configuration

Copy `.env.example` to `.env.local` only if you need to change the local API endpoint or data directory. The frontend and API currently use local preview data, so no third-party API credentials are required. `VITE_` values are bundled into the client; never put model-provider secrets or private access tokens in them.

Model-provider credentials will belong in the backend environment when the Model Gateway is implemented. The initial provider in the product brief is Gemini; other providers remain optional and should only be configured when their adapters are added. Native macOS voice input uses Apple's on-device Speech framework and does not require a model-provider key.

## Current scope

The desktop screens, local task API, WebSocket task events, and CLI are implemented as the first Experience Plane slice. The API supports task creation, listing, inspection, and cancellation while a task is queued; the CLI exposes the same local task flow and can check local service health. The web preview uses host speech support when available; the macOS app routes voice input through Apple's on-device Speech framework after microphone and speech permissions are granted. Native voice recognition currently requires macOS 13 or later. Task planning and execution, application integrations, cross-device memory, and approval enforcement remain future slices. The UI labels preview data and unavailable connections rather than presenting them as live.
