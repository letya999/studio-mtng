const field = document.querySelector('#pairing')
document.querySelector('form').addEventListener('submit', async (event) => {
  event.preventDefault()
  await chrome.storage.local.set({ pairing: field.value.trim() })
  field.value = ''
  document.querySelector('output').textContent = 'Saved'
})
