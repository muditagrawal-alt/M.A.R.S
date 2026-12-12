/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_MARS_API_BASE_URL?: string
  readonly VITE_MARS_WS_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
