import ICAL from 'ical.js'
import { http, type Moment, type Xml } from './protocol'

const namespaces = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'

function children(node: Xml | undefined, name: string): Xml[] {
  return node?.[2].filter((child) => child[0] === name) ?? []
}
function child(node: Xml | undefined, name: string) { return children(node, name)[0] }
function value(node: Xml | undefined, name: string) { return child(node, name)?.[1]?.trim() ?? '' }
function properties(row: Xml) {
  return children(row, 'propstat').filter((state) => value(state, 'status').includes(' 200 '))
    .map((state) => child(state, 'prop')).filter((prop): prop is Xml => !!prop)
}
export function url(origin: string, path: string) { return path.startsWith('/') ? origin + path : path }
function propfind(origin: string, path: string, properties: string, depth = '0', probe?: (status: number) => void) {
  const redirects = [301, 302, 307, 308]
  const allowed = probe ? [...redirects, 401, 403, 404, 405, 501] : redirects
  const request = (address: string) => http(address, 'PROPFIND',
    '<d:propfind ' + namespaces + '><d:prop>' + properties + '</d:prop></d:propfind>',
    { Depth: depth, 'Content-Type': 'application/xml' }, allowed)
  let response = request(url(origin, path))
  for (let index = 0; index < 2 && redirects.includes(response.status) && response.location; index++) {
    const target = url(origin, response.location)
    if (!target.startsWith(origin + '/')) throw Error('Calendar discovery redirected to a different site')
    response = request(target)
  }
  if (probe) {
    probe(response.status)
    if (response.status >= 300 || !response.xml) return []
  }
  if (!response.xml) throw Error('Calendar discovery returned no XML')
  return children(response.xml, 'response')
}
function href(rows: Xml[], property: string) {
  for (const row of rows) for (const props of properties(row)) {
    const path = value(child(props, property), 'href')
    if (path) return path
  }
  return ''
}
export class DavDiscoveryError extends Error {
  constructor(readonly code: string) { super(code) }
}

export function calendars(origin: string, entrypoints?: string[]) {
  let principal = '', home = ''
  let denied = 0
  const collectionProperties = '<d:displayname/><d:resourcetype/><d:current-user-privilege-set/>'
  const remember = (status: number) => { if (status === 401 || status === 403) denied ||= status }
  const itemsFrom = (rows: Xml[]) => rows.flatMap((row) => properties(row).flatMap((props) => {
    if (!child(child(props, 'resourcetype'), 'calendar')) return []
    const privileges = children(child(props, 'current-user-privilege-set'), 'privilege')
      .flatMap((item) => item[2].map((entry) => entry[0]))
    const id = value(row, 'href')
    return id ? [{ id, summary: value(props, 'displayname') || id,
      accessRole: privileges.some((item) => ['write', 'write-content', 'all'].includes(item))
        ? 'writer' : 'reader' }] : []
  }))
  for (const path of entrypoints ?? ['/']) {
    const rows = propfind(origin, path,
      '<d:current-user-principal/><c:calendar-home-set/>' + collectionProperties,
      '0', entrypoints ? remember : undefined)
    const direct = itemsFrom(rows)
    if (direct.length) return { items: direct, account: '' }
    principal = href(rows, 'current-user-principal')
    home = href(rows, 'calendar-home-set')
    if (principal || home) break
    if (entrypoints && rows.some((row) => properties(row)
      .some((props) => child(child(props, 'resourcetype'), 'collection')))) {
      const contents = itemsFrom(propfind(origin, path, collectionProperties, '1', remember))
      if (contents.length) return { items: contents, account: '' }
    }
  }
  if (!principal && !home) throw new DavDiscoveryError(denied === 401 ? 'caldav_credentials' :
    denied === 403 ? 'caldav_forbidden' : 'caldav_endpoint')
  if (!home) home = href(propfind(origin, principal, '<c:calendar-home-set/>'), 'calendar-home-set')
  if (!home) throw new DavDiscoveryError('caldav_endpoint')
  const items = itemsFrom(propfind(origin, home, collectionProperties, '1'))
  const account = decodeURIComponent(/\/principals\/users\/([^/?#]+)/.exec(principal)?.[1] ?? '')
  return { items, account }
}
function minutes(time: ICAL.Time): Moment {
  if (time.isDate) return { date: time.toString() }
  const zone = time.zone.tzid
  if (zone === 'floating') return { dateTime: time.toString() }
  return { dateTime: time.toJSDate().toISOString(), timeZone: zone }
}
export function events(origin: string, calendar: string, start: string, end: string) {
  const bound = (date: string) => new Date(date).toISOString().replace(/[-:]|\.\d{3}/g, '')
  const response = http(url(origin, calendar), 'REPORT', '<c:calendar-query ' + namespaces + '>'
    + '<d:prop><d:getetag/><c:calendar-data><c:expand start="' + bound(start) + '" end="' + bound(end)
    + '"/></c:calendar-data></d:prop><c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
    + '<c:time-range start="' + bound(start) + '" end="' + bound(end)
    + '"/></c:comp-filter></c:comp-filter></c:filter></c:calendar-query>',
    { Depth: '1', 'Content-Type': 'application/xml' })
  if (!response.xml) throw Error('Calendar listing returned no XML')
  return { items: children(response.xml, 'response').flatMap((row) => properties(row).flatMap((props) => {
    const data = child(props, 'calendar-data')?.[1]
    return data ? decode(data, value(row, 'href'), value(props, 'getetag'), start, end) : []
  })) }
}
export function decode(data: string, id: string, etag: string, start?: string, end?: string) {
  return decodeCalendar(new ICAL.Component(ICAL.parse(data)), id, etag, start, end)
}

export function feed(origin: string, action: string, start: string, end: string) {
  const data = http(origin, 'GET').body.replace(/^\uFEFF/, '').trim()
  try {
    const root = new ICAL.Component(ICAL.parse(data))
    if (root.name !== 'vcalendar') return { error: 'invalid_ical_feed' }
    if (action === 'calendars') {
      const title = root.getFirstPropertyValue('x-wr-calname')
      return { items: [{ id: 'ical', summary: typeof title === 'string' && title.trim() || 'Bitrix24 iCal',
        accessRole: 'reader' }] }
    }
    return { items: decodeCalendar(root, '', '', start, end) }
  } catch {
    return { error: 'invalid_ical_feed' }
  }
}

function decodeCalendar(root: ICAL.Component, id: string, etag: string, start?: string, end?: string) {
  for (const zone of root.getAllSubcomponents('vtimezone')) {
    ICAL.TimezoneService.register(new ICAL.Timezone(zone))
  }
  const components = root.getAllSubcomponents('vevent')
  const lower = start ? ICAL.Time.fromJSDate(new Date(start), true) : undefined
  const upper = end ? ICAL.Time.fromJSDate(new Date(end), true) : undefined
  const items = []
  for (const component of components) {
    const event = new ICAL.Event(component)
    if (!id && (!event.uid || !event.startDate)) continue
    if (event.isRecurrenceException() && components.some((main) => main !== component &&
      main.getFirstPropertyValue('uid') === event.uid && main.hasProperty('rrule'))) continue
    function append(item: ICAL.Event, from: ICAL.Time, to: ICAL.Time, occurrence?: ICAL.Time) {
      if (upper && from.compare(upper) >= 0 || lower && to.compare(lower) <= 0) return
      items.push({
        id: id || item.uid, etag, iCalUID: item.uid,
        status: String(item.component.getFirstPropertyValue('status') ?? '').toLowerCase(),
        recurringEventId: occurrence ? item.uid : undefined,
        originalStartTime: occurrence ? minutes(occurrence) : undefined,
        summary: item.summary, description: item.description, location: item.location,
        start: minutes(from), end: minutes(to),
        attendees: item.attendees.map((property) => {
          const address = String(property.getFirstValue() ?? '')
          return address.toLowerCase().startsWith('mailto:')
            ? { email: address.slice(7), displayName: property.getParameter('cn') } : undefined
        }).filter(Boolean),
      })
    }
    if (!event.isRecurring() || !upper) {
      append(event, event.startDate, event.endDate, event.recurrenceId ?? undefined)
      continue
    }
    const iterator = event.iterator()
    for (let count = 0; ; count++) {
      const next = iterator.next()
      if (!next || next.compare(upper) >= 0) break
      if (count >= 12_000) throw Error('Recurrence limit exceeded')
      const details = event.getOccurrenceDetails(next)
      append(details.item, details.startDate, details.endDate, next)
    }
  }
  return items
}
