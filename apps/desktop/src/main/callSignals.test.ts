import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

const source = readFileSync(new URL('../../resources/meet-extension/call.js', import.meta.url), 'utf8')
const background = readFileSync(new URL('../../resources/meet-extension/background.js', import.meta.url), 'utf8')

function callPage(hostname: string, labels: string[]) {
  const signals: boolean[] = []
  let scan = () => {}
  let changed = () => {}
  let queued = () => {}
  let now = 1_000
  let hidden = false
  runInNewContext(source, {
    location: { hostname },
    Date: { now: () => now },
    document: {
      querySelectorAll: () => labels.map((label) => ({
        getClientRects: () => hidden ? [] : [{}],
        getAttribute: (name: string) => name === 'aria-label' ? label : null,
      })),
    },
    MutationObserver: class {
      constructor(callback: () => void) { changed = callback }
      observe() {}
    },
    setTimeout: (callback: () => void) => { queued = callback; return 1 },
    chrome: { runtime: {
      sendMessage: async ({ active }: { active: boolean }) => { signals.push(active); return true },
      onMessage: { addListener: () => {} },
    } },
    setInterval: (callback: () => void) => { scan = callback },
    addEventListener: () => {},
  })
  return {
    signals, scan: () => scan(), mutate: () => { changed(); queued() },
    hideControls: () => { hidden = true },
    advance: (ms: number) => { now += ms; scan() },
  }
}

test('Zoom offers recording after joining and clears the call after leaving', () => {
  const labels = ['Join', 'Leave', 'Microphone']
  const { signals, scan } = callPage('app.zoom.us', labels)
  expect(signals).toEqual([])
  labels.shift()
  scan()
  expect(signals).toEqual([true])
  labels.splice(0, labels.length, 'Join')
  scan()
  expect(signals).toEqual([true, false])
})

test('Meet control changes notify the app before the next interval', () => {
  const labels = ['Join now', 'Microphone']
  const { mutate, signals } = callPage('meet.google.com', labels)
  expect(signals).toEqual([])
  labels[0] = 'Leave call'
  mutate()
  expect(signals).toEqual([true])
})

test('Meet keeps sending heartbeats while controls are hidden and times out a missing call', () => {
  const labels = ['Leave call', 'Turn off microphone']
  const { signals, hideControls, advance } = callPage('meet.google.com', labels)
  hideControls()
  advance(90_000)
  expect(signals).toEqual([true, true])
  labels.length = 0
  advance(30_000)
  expect(signals).toEqual([true, true, true])
  advance(45_000)
  expect(signals).toEqual([true, true, true, false])
})

test('Telemost sharing sustains a joined call, and Stop sharing alone cannot start one', () => {
  const labels = ['Идёт демонстрация']
  const { signals, scan, advance } = callPage('telemost.yandex.ru', labels)
  expect(signals).toEqual([])
  labels.push('Выйти из видеовстречи', 'Выключить микрофон')
  scan()
  labels.splice(1)
  advance(90_000)
  expect(signals).toEqual([true, true])
  labels.splice(0, 1, 'Подключиться')
  scan()
  expect(signals).toEqual([true, true, false])
})

test.each([
  ['meet.google.com', 'Leave call', 'Turn off microphone'],
  ['app.slack.com', 'Leave huddle', 'Mute'],
  ['telemost.yandex.ru', 'Выйти из видеовстречи', 'Выключить микрофон'],
])('%s recognizes joined call controls', (host, leave, microphone) => {
  expect(callPage(host, [leave, microphone]).signals).toEqual([true])
})

test.each([
  ['https://meet.google.com/abc-defg-hij', 'Google Meet'],
  ['https://app.zoom.us/wc/123456789/join', 'Zoom'],
  ['https://app.slack.com/client/T1/C1', 'Slack Huddle'],
  ['https://telemost.yandex.ru/j/123456789', 'Yandex Telemost'],
])('Chrome worker opens Studio only for the live call in %s', async (url, service) => {
  type MessageHandler = (message: object, sender: object, respond: (reply: unknown) => void) => unknown
  let handle: MessageHandler = () => {}
  let joined = false
  const opened: string[] = []
  const popupUrl = 'chrome-extension://studio/popup.html'
  const event = { addListener: () => {} }
  runInNewContext(background, {
    URL, AbortSignal,
    chrome: {
      storage: { session: { get: async () => ({ browserSession: 'profile' }) },
        local: { get: async () => ({ pairing: 'fixture-pairing-key' }) } },
      runtime: { id: 'studio', getURL: () => popupUrl, getManifest: () => ({ content_scripts: [] }),
        onStartup: event, onInstalled: event,
        onMessage: { addListener: (next: MessageHandler) => { handle = next } } },
      tabs: { query: async () => [{ id: 7, url }], sendMessage: async () => ({ joined }),
        onRemoved: event, onUpdated: event },
      alarms: { onAlarm: event, get: async () => true },
      action: { setBadgeBackgroundColor: () => {} },
    },
    fetch: async (address: string, request: { body?: string }) => {
      if (address.endsWith('/open')) opened.push(JSON.parse(request.body ?? '{}').tab)
      const status = address.endsWith('/status') ? 204 : 200
      return { status, ok: true, json: async () => ({ state: 'ready' }) }
    },
  })
  const invoke = (message: object) => new Promise((resolve) => handle(message, { id: 'studio', url: popupUrl }, resolve))
  expect(await invoke({ studio: 'state' })).toMatchObject({ service, joined: false })
  expect(await invoke({ studio: 'open', tab: 7 })).toEqual({ rejected: true })
  joined = true
  expect(await invoke({ studio: 'state' })).toMatchObject({ service, joined: true, state: 'ready' })
  const untrusted = { id: 'studio', url, tab: { id: 7 }, frameId: 0 }
  expect(handle({ studio: 'open', tab: 7 }, untrusted, () => {})).toBeUndefined()
  expect(await invoke({ studio: 'open', tab: 8 })).toEqual({ rejected: true })
  expect(await invoke({ studio: 'open', tab: 7 })).toMatchObject({ connection: 'connected' })
  expect(opened).toEqual(['profile:7'])
})
