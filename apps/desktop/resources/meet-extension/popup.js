const ru = navigator.language.startsWith('ru')
const words = ru ? {
  checking: 'Проверяем подключение…', connected: 'Studio подключена',
  unpaired: 'Подключите Studio', invalid: 'Ключ не принят', offline: 'Studio недоступна',
  other: 'Откройте Google Meet, Zoom, Slack Huddle или Яндекс Телемост.',
  waiting: 'Сервис открыт. Войдите в звонок.', reload: 'Обновите вкладку, чтобы Studio увидела звонок.',
  noticing: 'Звонок обнаружен. Проверяем Studio…', ready: 'Звонок обнаружен',
  busy: 'В Studio уже идёт другая запись.', off: 'Обнаружение этого звонка выключено в Studio.',
  recording: 'Запись идёт в Studio', record: 'Записать звонок', panel: 'Открыть Meeting Panel',
  configure: 'Подключение', cancel: 'Отмена', label: 'Данные подключения', connect: 'Подключить',
  help: 'В Studio откройте Настройки → Дополнительно и скопируйте путь и ключ.',
  badConfig: 'Вставьте данные подключения целиком или ключ из Studio.',
  failed: 'Studio не открыла запись. Проверьте состояние звонка и попробуйте ещё раз.',
} : {
  checking: 'Checking connection…', connected: 'Connected to Studio',
  unpaired: 'Connect to Studio', invalid: 'Pairing key rejected', offline: 'Studio is unavailable',
  other: 'Open Google Meet, Zoom, Slack Huddle, or Yandex Telemost.',
  waiting: 'Service open. Join the call.', reload: 'Refresh the tab to let Studio detect your call.',
  noticing: 'Call detected. Checking Studio…', ready: 'Call detected',
  busy: 'Studio is recording another call.', off: 'Detection for this call is off in Studio.',
  recording: 'Recording in Studio', record: 'Record call', panel: 'Open Meeting Panel',
  configure: 'Connection', cancel: 'Cancel', label: 'Connection details', connect: 'Connect',
  help: 'In Studio, open Settings → Advanced and copy the folder and key.',
  badConfig: 'Paste the full connection details or the key from Studio.',
  failed: 'Studio could not open recording. Check the call and try again.',
}

document.documentElement.lang = ru ? 'ru' : 'en'
const element = (id) => document.getElementById(id)
const field = element('pairing')
const form = element('setup')
const configure = element('configure')
const record = element('record')
const problem = element('problem')
let state = { connection: 'checking' }
let editing = false
let busy = false
let refreshing = false
let setupRevision = 0

element('setup-label').textContent = words.label
element('setup-help').textContent = words.help
element('connect').textContent = words.connect

function draw() {
  const connected = state.connection === 'connected'
  element('connection').textContent = words[state.connection]
  element('connection').parentElement.dataset.connected = String(connected)
  configure.hidden = !connected
  configure.textContent = editing ? words.cancel : words.configure
  form.hidden = !editing && (connected || state.connection === 'checking')
  element('folder').hidden = !editing || !state.folder
  element('folder').textContent = state.folder || ''
  element('call').hidden = !connected || editing
  const service = ru && state.service === 'Yandex Telemost' ? 'Яндекс Телемост' : state.service
  element('provider').textContent = service || ''
  element('provider').hidden = !service
  element('call-status').textContent = !service ? words.other : state.needsReload ? words.reload
    : !state.joined ? words.waiting : words[['ready', 'off', 'busy', 'recording'].includes(state.state)
      ? state.state : 'noticing']
  record.hidden = !state.joined || !['ready', 'recording'].includes(state.state)
  record.disabled = busy
  record.textContent = state.state === 'recording' ? words.panel : words.record
  element('connect').disabled = busy
}

function error(message = '') {
  problem.textContent = message
  problem.hidden = !message
}

async function refresh() {
  if (editing || busy || refreshing) return
  refreshing = true
  const revision = setupRevision
  try {
    const next = await chrome.runtime.sendMessage({ studio: 'state' })
    if (!editing && !busy && revision === setupRevision) state = next ?? { connection: 'offline' }
  } catch { if (revision === setupRevision) state = { connection: 'offline' } }
  finally { refreshing = false; draw() }
}

function connectionDetails(value) {
  const input = value.trim()
  const config = input.startsWith('{') ? JSON.parse(input) : { key: input }
  if (typeof config?.key !== 'string' || !/^[\w-]{16,128}$/.test(config.key)) throw new Error(words.badConfig)
  return { key: config.key, folder: typeof config.folder === 'string' ? config.folder : '' }
}

form.addEventListener('submit', async (event) => {
  event.preventDefault()
  error()
  let details
  try { details = connectionDetails(field.value) }
  catch { error(words.badConfig); return }
  setupRevision++
  busy = true
  draw()
  try {
    const result = await chrome.runtime.sendMessage({ studio: 'pair', ...details })
    if (result?.connection !== 'connected') { error(words[result?.connection] ?? words.offline); return }
    editing = false
    field.value = ''
    state = result
  } catch { error(words.offline) }
  finally { busy = false; draw(); void refresh() }
})

configure.addEventListener('click', () => {
  editing = !editing
  field.value = ''
  error()
  draw()
  if (editing) field.focus()
  else void refresh()
})

record.addEventListener('click', async () => {
  busy = true
  error()
  draw()
  try {
    const result = await chrome.runtime.sendMessage({ studio: 'open', tab: state.tab })
    if (result?.connection === 'connected' && !result.rejected) { window.close(); return }
    error(words.failed)
  } catch { error(words.failed) }
  finally { busy = false; draw(); void refresh() }
})

draw()
void refresh()
setInterval(refresh, 1600)
