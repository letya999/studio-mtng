import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  workers: 2,
  use: { baseURL: 'http://127.0.0.1:4187', trace: 'retain-on-failure' },
  webServer: {
    timeout: 180_000,
    command: 'bun x --no-install vite build --config tests/vite.config.mts && bun x --no-install vite preview --config tests/vite.config.mts --host 127.0.0.1 --port 4187 --strictPort',
    url: 'http://127.0.0.1:4187/tests/harness.html',
  },
})
