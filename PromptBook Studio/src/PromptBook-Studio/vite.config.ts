import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
export default defineConfig({
  plugins:[react()],
  clearScreen:false,
  server:{
    host:process.env.TAURI_DEV_HOST || '127.0.0.1',
    port:1420,
    strictPort:true,
    watch:{ignored:['**/src-tauri/**','**/launcher/**','**/logs/**']}
  },
  envPrefix:['VITE_','TAURI_ENV_*'],
  build:{
    target:process.env.TAURI_ENV_PLATFORM === 'windows' ? 'chrome105' : 'safari13',
    sourcemap:!!process.env.TAURI_ENV_DEBUG
  },
  test:{
    environment:'jsdom',
    globals:true,
    include:['src/**/*.test.ts','src/**/*.test.tsx']
  }
});
