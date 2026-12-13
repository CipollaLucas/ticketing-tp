/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  // loadEnv includes VITE_API_PROXY_TARGET from the Docker environment.
  const env = loadEnv(mode, '.', 'VITE_');
  const target = env.VITE_API_PROXY_TARGET || 'http://localhost:8000';
  return {
    plugins: [react()],
    // Vitest blanks CSS by default; the layout test reads App.css as raw text.
    test: { css: { include: [/App\.css/] } },
    server: { host: '0.0.0.0', proxy: { '/api': { target, changeOrigin: true } } },
  };
});
