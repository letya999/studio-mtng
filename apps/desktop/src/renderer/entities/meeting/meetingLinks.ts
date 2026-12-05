import type { Message } from '../../../shared/i18n'

export function webLink(value?: string | null) {
  if (!value) return undefined
  try {
    const url = new URL(value)
    if (url.protocol === 'https:' && !url.username && !url.password) return url
  } catch { /* Calendar entries can contain plain text or malformed links. */ }
}

export function joinLabel(url: URL): Message {
  const host = url.hostname
  if (host === 'meet.google.com') return 'joinGoogleMeet'
  if (host === 'telemost.yandex.ru' || host === 'telemost.yandex.com') return 'joinTelemost'
  if (host === 'teams.microsoft.com' || host === 'teams.live.com') return 'joinTeams'
  return 'openMeetingLink'
}

export function eventLabel(url: URL): Message {
  if (url.hostname === 'calendar.google.com'
    || url.hostname === 'www.google.com' && url.pathname.startsWith('/calendar/')) return 'openEvent'
  if (url.hostname === 'outlook.office.com' || url.hostname === 'outlook.live.com') return 'openOutlookEvent'
  return 'openCalendarEvent'
}
