/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_GATEWAY_URL?: string
  readonly VITE_REPLAY?: string
  readonly VITE_WITH_SHOP?: string
  readonly VITE_REAL_SHOP?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
