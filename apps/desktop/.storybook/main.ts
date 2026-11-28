import type { StorybookConfig } from '@storybook/svelte-vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'

const config: StorybookConfig = {
  framework: '@storybook/svelte-vite',
  stories: ['../src/renderer/**/*.stories.ts'],
  core: { disableTelemetry: true },
  viteFinal: (config) => ({ ...config, plugins: [svelte(), ...(config.plugins ?? [])] }),
}

export default config
