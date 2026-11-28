import { resolve } from 'node:path'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'electron-vite'

export default defineConfig({
  main: {
    build: { outDir: resolve('dist/main'), rollupOptions: { input: resolve('src/main/index.ts') } },
  },
  preload: {
    build: { outDir: resolve('dist/preload'), rollupOptions: { input: resolve('src/preload/index.ts') } },
  },
  renderer: {
    root: 'src/renderer',
    plugins: [svelte()],
    build: {
      outDir: resolve('dist/renderer'),
      rollupOptions: { input: resolve('src/renderer/index.html') },
    },
  },
})
