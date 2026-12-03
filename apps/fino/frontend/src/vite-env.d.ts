/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_FINO_API_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
