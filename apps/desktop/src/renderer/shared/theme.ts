import type { Theme } from '../../shared/contracts'

export function applyTheme(theme: Theme = 'system') {
  document.documentElement.dataset.theme = theme === 'system'
    ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
    : theme
}
