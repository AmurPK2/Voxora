import { defineConfig } from 'vitest/config';
import { svelte } from '@sveltejs/vite-plugin-svelte';

export default defineConfig({
  plugins: [svelte()],
  server: { host: '127.0.0.1', port: 1420, strictPort: true },
  build: { target: 'es2022', license: { fileName: 'UI-NOTICES.md' } },
  resolve: { conditions: ['browser'] },
  test: { environment: 'jsdom' }
});
