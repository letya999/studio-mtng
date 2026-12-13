import { http, run } from '../protocol'

declare const module: { exports: unknown }
const base = 'https://www.googleapis.com/calendar/v3'

function list(url: string) {
  const result = []
  let next = ''
  do {
    const page = next ? url + (url.includes('?') ? '&' : '?') + 'pageToken=' + encodeURIComponent(next) : url
    const value = JSON.parse(http(page).body)
    result.push(...(value.items ?? []))
    next = value.nextPageToken
  } while (next)
  return { items: result }
}

module.exports = run((command) => {
  const { calendar, id, start, end, action, event, version } = command
  if (action === 'calendars') return list(base + '/users/me/calendarList')
  const collection = base + '/calendars/' + encodeURIComponent(calendar) + '/events'
  if (action === 'events') return list(collection + '?timeMin=' + encodeURIComponent(start)
    + '&timeMax=' + encodeURIComponent(end) + '&singleEvents=true&maxResults=2500')
  const resource = collection + '/' + encodeURIComponent(id)
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (version) headers['If-Match'] = version
  if (action === 'delete') {
    http(resource + '?sendUpdates=none', 'DELETE', undefined, headers)
    return { deleted: true }
  }
  if (action === 'update') return { event: JSON.parse(http(resource + '?sendUpdates=none',
    'PATCH', JSON.stringify(event), headers).body) }
  const created = http(collection + '?sendUpdates=none', 'POST', JSON.stringify({ ...event, id }),
    headers, [409])
  return { event: JSON.parse(created.status === 409 ? http(resource).body : created.body) }
})
