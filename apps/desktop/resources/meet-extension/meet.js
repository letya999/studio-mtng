const leave = /^(leave (call|meeting)|покинуть (звонок|встречу)|выйти из (звонка|встречи))/i

function detect() {
  const active = [...document.querySelectorAll('button[aria-label], [role="button"][aria-label]')]
    .some((button) => button.getClientRects().length && leave.test(button.getAttribute('aria-label')))
  void chrome.runtime.sendMessage({ active }).catch(() => {})
}

detect()
setInterval(detect, 2000)
