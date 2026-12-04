import { mount } from 'svelte'
import App from './App.svelte'
import icon from '../../resources/icon.png'
import './theme.css'
import { setupRecorder } from './recording'
import DictationWidget from './features/dictation/DictationWidget.svelte'
import type { Theme } from '../shared/contracts'
import { wordsFor } from '../shared/i18n'
import { applyTheme } from './shared/theme'

const favicon = document.createElement('link')
favicon.rel = 'icon'
favicon.href = icon
document.head.append(favicon)
const parameters = new URLSearchParams(location.search)
const view = parameters.get('view')
const target = document.getElementById('app')!
if (view === 'dictation' && window.studio) {
  const preferred = parameters.get('theme')
  let theme: Theme = preferred === 'light' || preferred === 'dark' ? preferred : 'system'
  const system = matchMedia('(prefers-color-scheme: dark)')
  const updateTheme = () => applyTheme(theme)
  document.documentElement.dataset.surface = 'dictation'
  updateTheme()
  system.addEventListener('change', updateTheme)
  window.studio.onEvent(({ event, data }) => {
    if (event !== 'themeChanged' || !data.theme) return
    theme = data.theme
    updateTheme()
  })
  mount(DictationWidget, { target, props: {
    api: window.studio, words: wordsFor(parameters.get('locale') === 'ru' ? 'ru' : 'en'),
    autostart: parameters.get('start') === 'yes',
  } })
} else {
  if (view !== 'tray') setupRecorder()
  mount(App, { target })
}
