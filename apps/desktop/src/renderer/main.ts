import { mount } from 'svelte'
import App from './App.svelte'
import icon from '../../resources/icon.png'
import './theme.css'
import { setupRecorder } from './recording'
import DictationWidget from './features/dictation/DictationWidget.svelte'
import { wordsFor } from '../shared/i18n'

const favicon = document.createElement('link')
favicon.rel = 'icon'
favicon.href = icon
document.head.append(favicon)
const parameters = new URLSearchParams(location.search)
const view = parameters.get('view')
const target = document.getElementById('app')!
if (view === 'dictation' && window.studio) {
  mount(DictationWidget, { target, props: {
    api: window.studio, words: wordsFor(parameters.get('locale') === 'ru' ? 'ru' : 'en'),
    autostart: parameters.get('start') === 'yes',
  } })
} else {
  if (view !== 'tray') setupRecorder()
  mount(App, { target })
}
