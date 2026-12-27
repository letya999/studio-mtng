import { cpSync } from 'node:fs'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'vite'

const outDir = 'dist/test-ui'

export default defineConfig({
  plugins: [svelte(), {
    name: 'test-extension',
    apply: 'build',
    writeBundle() {
      cpSync('resources/meet-extension', outDir + '/resources/meet-extension', { recursive: true })
    },
  }],
  build: {
    outDir,
    rolldownOptions: { input: ['tests/harness.html', 'src/web/index.html'] },
  },
})
