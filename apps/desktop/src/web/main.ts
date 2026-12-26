import { mount } from 'svelte'
import '../renderer/theme.css'
import Web from './Web.svelte'

mount(Web, { target: document.getElementById('app')! })
