const browserSession = chrome.storage.session.get('browserSession').then(async ({ browserSession }) => {
  if (browserSession) return browserSession
  const id = crypto.randomUUID()
  await chrome.storage.session.set({ browserSession: id })
  return id
})
const patterns = chrome.runtime.getManifest().content_scripts.flatMap(({ matches }) => matches)
const origin = 'http://127.0.0.1:17654/meet'

function provider(page) {
  if (page.protocol !== 'https:') return ''
  const host = page.hostname
  if (host === 'meet.google.com') return 'Google Meet'
  if (host === 'app.slack.com') return 'Slack Huddle'
  if (['telemost.yandex.ru', 'telemost.yandex.com'].includes(host)) return 'Yandex Telemost'
  if (/(^|\.)zoom\.(us|com)$/.test(host) && page.pathname.startsWith('/wc/')) return 'Zoom'
  return ''
}

async function bridge(route, options = {}) {
  const { pairing: key, body } = options
  const pairing = key ?? (await chrome.storage.local.get('pairing')).pairing
  if (!pairing) return { connection: 'unpaired' }
  try {
    const response = await fetch(origin + route, {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + pairing },
      body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(2000),
    })
    if (response.status === 403) return { connection: 'invalid' }
    if (response.status === 409 && route === '/open') return { connection: 'connected', rejected: true }
    if (!response.ok) return { connection: 'offline' }
    const data = response.status === 204 ? {} : await response.json()
    return { connection: 'connected', ...data }
  } catch { return { connection: 'offline' } }
}

async function signal(tab, url, active) {
  const result = await bridge('', { body: { active, url, tab: `${await browserSession}:${tab}` } })
  const accepted = result.connection === 'connected' && !result.rejected
  await chrome.action.setBadgeText({ tabId: tab, text: active && accepted ? '1' : '' }).catch(() => {})
  return accepted
}

async function popup(message) {
  if (message.studio === 'pair') {
    if (typeof message.key !== 'string' || !/^[\w-]{16,128}$/.test(message.key)) return { connection: 'invalid' }
    const folder = typeof message.folder === 'string' ? message.folder.slice(0, 2048) : ''
    const status = await bridge('/status', { pairing: message.key })
    if (status.connection === 'connected') {
      await chrome.storage.local.set({ pairing: message.key, folder })
    }
    return { ...status, folder: status.connection === 'connected' ? folder : '' }
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  const service = tab?.url ? provider(new URL(tab.url)) : ''
  const { folder } = await chrome.storage.local.get('folder')
  if (!service || tab.id == null) return { ...await bridge('/status'), service, folder }
  if (message.studio === 'open' && tab.id !== message.tab) return { rejected: true }
  const observed = await chrome.tabs.sendMessage(tab.id, { inspect: true }).catch(() => null)
  if (message.studio === 'open' && !observed?.joined) return { rejected: true }
  const result = message.studio === 'open' || observed?.joined
    ? await bridge(message.studio === 'open' ? '/open' : '/state', { body: { tab: `${await browserSession}:${tab.id}` } })
    : await bridge('/status')
  return { ...result, service, folder, tab: tab.id, joined: observed?.joined, needsReload: !observed }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.id !== chrome.runtime.id || !message || typeof message !== 'object') return
  if (sender.url === chrome.runtime.getURL('popup.html') && ['state', 'open', 'pair'].includes(message.studio)) {
    void popup(message).then(respond, () => respond({ connection: 'offline' }))
    return true
  }
  if (sender.tab?.id == null || sender.frameId !== 0 || !sender.url || typeof message.active !== 'boolean') return
  const page = new URL(sender.url)
  if (!provider(page)) return
  const url = page.origin + page.pathname
  const key = 'meetTab:' + sender.tab.id
  const remembered = message.active ? chrome.storage.session.set({ [key]: url })
    : chrome.storage.session.remove(key)
  void remembered.then(() => signal(sender.tab.id, url, message.active)).then(
    respond, () => respond(false),
  )
  return true
})

async function clearTab(tab, next) {
  const key = 'meetTab:' + tab
  const saved = (await chrome.storage.session.get(key))[key]
  if (!saved) return
  if (next) {
    const page = new URL(next)
    if (page.origin + page.pathname === saved) return
  }
  await chrome.storage.session.remove(key)
  await signal(tab, saved, false).catch(() => {})
}

chrome.tabs.onRemoved.addListener((tab) => { void clearTab(tab) })
chrome.tabs.onUpdated.addListener((tab, { url }) => {
  if (url) void clearTab(tab, url)
})

chrome.alarms.onAlarm.addListener(async ({ name }) => {
  if (name !== 'meeting-heartbeat') return
  await bridge('/status')
  const tabs = await chrome.tabs.query({ url: patterns })
  await Promise.allSettled(tabs.map((tab) => chrome.tabs.sendMessage(tab.id, { poll: true })))
})
async function connect() {
  const alarm = await chrome.alarms.get('meeting-heartbeat')
  if (!alarm) await chrome.alarms.create('meeting-heartbeat', { periodInMinutes: 0.5 })
  await bridge('/status')
}
chrome.runtime.onStartup.addListener(() => { void connect() })
chrome.runtime.onInstalled.addListener(() => { void connect() })
chrome.action.setBadgeBackgroundColor({ color: '#218058' })
void connect()
