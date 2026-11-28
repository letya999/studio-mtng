import { mount } from 'svelte'
import App from './App.svelte'
import icon from '../../resources/icon.png'
import './theme.css'
import { setupRecorder } from './recording'

const favicon = document.createElement('link')
favicon.rel = 'icon'
favicon.href = icon
document.head.append(favicon)
if (new URLSearchParams(location.search).get('view') !== 'tray') setupRecorder()
mount(App, { target: document.getElementById('app')! })
