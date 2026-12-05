import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * 开发代理：前端一律用相对路径（默认 ``/api/v1``），由 Vite 代理到本地 FastAPI。
 * 生产构建不做代理，由同域反向代理（或 ``VITE_API_BASE_URL``）承担。
 */
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: false,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  preview: {
    port: 4173,
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    target: 'es2022',
    chunkSizeWarningLimit: 900,
  },
});