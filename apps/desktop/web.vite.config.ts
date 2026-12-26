import { resolve } from 'node:path'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'vite'

export default defineConfig({
  root: 'src/web',
  plugins: [svelte()],
  build: { outDir: resolve('dist/web'), emptyOutDir: true },
})
