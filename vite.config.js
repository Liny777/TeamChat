import { defineConfig } from 'vite'
import { viteSingleFile } from 'vite-plugin-singlefile'

export default defineConfig({
  root: 'src',
  base: './',
  esbuild: { jsx: 'automatic' },
  plugins: [viteSingleFile()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api/': 'http://127.0.0.1:8000',
    },
  },
  build: { outDir: '../dist', emptyOutDir: false, target: 'es2020' },
})
