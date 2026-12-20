import { defineConfig } from 'vite'
import { viteSingleFile } from 'vite-plugin-singlefile'

export default defineConfig({
  root: 'src',
  base: './',
  esbuild: { jsx: 'automatic' },
  plugins: [viteSingleFile()],
  build: { outDir: '../dist', emptyOutDir: false, target: 'es2020' },
})
