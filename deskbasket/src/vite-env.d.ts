/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_DESKBASKET_MODE: 'live' | 'demo' // checked in vite.config.ts before anything is built
}
