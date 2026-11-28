chrome.runtime.onMessage.addListener((message, sender) => {
  if (sender.tab?.id == null || !sender.url?.startsWith('https://meet.google.com/')) return
  if (typeof message.active !== 'boolean') return
  void chrome.storage.local.get('pairing').then(({ pairing }) => {
    if (!pairing) return
    return fetch('http://127.0.0.1:17654/meet', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + pairing },
      body: JSON.stringify({ active: message.active, url: sender.url, tab: sender.tab.id }),
    }).catch(() => {})
  })
})
