import type { Preview } from '@storybook/svelte-vite'
import { applyTheme } from '../src/renderer/shared/theme'
import '../src/renderer/theme.css'

const preview: Preview = {
  parameters: { layout: 'padded' },
  initialGlobals: { theme: 'light' },
  globalTypes: { theme: { toolbar: { icon: 'mirror', items: ['light', 'dark'] } } },
  beforeEach: ({ globals }) => { applyTheme(globals.theme === 'dark' ? 'dark' : 'light') },
}
export default preview
