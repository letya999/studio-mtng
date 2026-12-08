const phone = /mute|microphone|camera|микрофон|камер|включить звук|выключить звук/i
const hangUp = /^(?:leave (?:call|meeting|huddle)|exit huddle|end (?:call|meeting)|покинуть (?:аудиовстречу|видеовстречу|звонок|встречу)|выйти из (?:аудиовстречи|видеовстречи|звонка|встречи)|завершить (?:видеовстречу|звонок|встречу)|повесить трубку)(?:$|[\s:.,(])/i
const simpleLeave = /^(leave|end|выйти|завершить)$/i
const join = /^(join(?: now| meeting| with video)?|ask to join|подключиться|присоединиться)$/i
const host = location.hostname
const hasShortLeave = host.endsWith('.zoom.us') || host.endsWith('.zoom.com')
  || host === 'zoom.us' || host === 'zoom.com' || host.startsWith('telemost.yandex.')
let joined = false
let lastSignal = 0
let scanTimer

function detect(force = false) {
  const labels = [...document.querySelectorAll('button, [role="button"]')]
    .filter((button) => button.getClientRects().length && !button.disabled
      && button.getAttribute('aria-disabled') !== 'true')
    .map((button) => (button.getAttribute('aria-label') || button.title || button.textContent).trim())
  const active = labels.some((label) => phone.test(label))
    && (labels.some((label) => hangUp.test(label))
      || hasShortLeave && labels.some((label) => simpleLeave.test(label)) && !labels.some((label) => join.test(label)))
  const now = Date.now()
  if ((!active && !joined) || (!force && active === joined && now - lastSignal < 15000)) return
  joined = active
  lastSignal = now
  const sentAt = lastSignal
  function retry() { if (lastSignal === sentAt) lastSignal = 0 }
  void chrome.runtime.sendMessage({ active }).then((sent) => { if (!sent) retry() }, retry)
}

detect()
new MutationObserver(() => {
  if (scanTimer !== undefined) return
  scanTimer = setTimeout(() => { scanTimer = undefined; detect() }, 250)
}).observe(document.documentElement, {
  subtree: true, childList: true, attributes: true, attributeFilter: ['aria-label', 'title', 'hidden'],
})
setInterval(detect, 1000)
chrome.runtime.onMessage.addListener((message, _sender, respond) => {
  if (message.poll === true) detect(true)
  if (message.inspect === true) {
    detect()
    respond({ joined })
  }
})
addEventListener('pagehide', () => {
  if (joined) void chrome.runtime.sendMessage({ active: false }).catch(() => {})
  joined = false
})
