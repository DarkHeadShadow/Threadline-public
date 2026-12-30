import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import type { Plugin } from 'vite';
import { defineConfig } from 'vitest/config';

const MANUAL = fileURLToPath(new URL('../docs/HASZNALATI-UTMUTATO.html', import.meta.url));

/** The user manual lives in docs/; the build copies it next to the UI so the app's Help page can show it (one source). */
function manual(): Plugin {
  return {
    name: 'threadline-manual',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'hasznalati-utmutato.html', source: readFileSync(MANUAL, 'utf8') });
    },
    configureServer(server) {
      server.middlewares.use('/hasznalati-utmutato.html', (_req, res) => {
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        res.end(readFileSync(MANUAL, 'utf8'));
      });
    },
  };
}

// The built UI is served by the Python backend from ui/dist, so end users never need Node.
export default defineConfig({
  plugins: [react(), manual()],
  base: './',
  build: { outDir: 'dist', emptyOutDir: true, target: 'es2022' },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
});
