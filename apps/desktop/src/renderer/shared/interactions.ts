import type { Words } from '../../shared/i18n'

// Resolve only catalog keys and stable control identifiers. Never record form values.
export function observeControls(words: Words, page: () => string, log: (event: string, control: string) => void) {
  const uiLabels = new Map(Object.entries(words).map(([key, value]) => [value, key]))
  function interaction(event: Event) {
    const target = event.target instanceof Element && event.target.closest(
      'button, a, input, select, textarea, summary, form, dialog, [role="button"], [data-log]',
    )
    if (!target) return
    const label = target.getAttribute('aria-label') ?? target.textContent?.trim() ?? ''
    const field = target.closest('label')
    const caption = field && Array.from(field.childNodes).filter(n => n.nodeType === Node.TEXT_NODE)
      .map(n => n.textContent?.trim()).join('').trim()
    const group = target.parentElement?.closest('[data-log]')?.getAttribute('data-log')
    const index = Array.from(target.parentElement?.children ?? []).indexOf(target)
    const fallback = [group, target.tagName.toLowerCase(), index].filter((part) => part != null).join('.')
    const key = target.getAttribute('data-log') ?? uiLabels.get(label) ?? uiLabels.get(caption || '') ?? fallback
    const control = page() + ':' + key
    if (/^[a-zA-Z0-9_.:-]{1,140}$/.test(control)) log(event.type, control)
  }
  const interactions = ['click', 'change', 'submit', 'cancel']
  for (const event of interactions) document.addEventListener(event, interaction, true)
  return () => { for (const event of interactions) document.removeEventListener(event, interaction, true) }
}
