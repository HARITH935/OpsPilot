/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_DESKBASKET_MODE: 'live' | 'demo' // checked in vite.config.ts before anything is built
}

declare const OPSPILOT_LAST_TEST: { right: number; of: number } // how often it found the right cause (vite.config.ts)
