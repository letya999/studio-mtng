import { http, run, type Moment } from '../protocol'
import { calendars as davCalendars, DavDiscoveryError, events as davEvents, feed, url } from '../caldav'
import { argumentsFor, makeClient, toEvent, toolPayload, unpack, type Scope, type Tool } from '../mcp'

declare const module: { exports: unknown }

type Section = { ID: string | number; NAME: string; COLOR?: string; PERM?: { view_full?: boolean } }
type Event = {
  ID: string | number; SECTION_ID?: string | number; NAME?: string; DELETED?: string
  DESCRIPTION?: string; LOCATION?: string; DT_SKIP_TIME?: string
  DATE_FROM: string; DATE_TO: string; DATE_FROM_FORMATTED?: string; DATE_TO_FORMATTED?: string
  TZ_FROM?: string; TZ_TO?: string; TZ_OFFSET_FROM?: string; TZ_OFFSET_TO?: string
  RECURRENCE_ID?: string; RRULE?: { FREQ?: string }; ORIGINAL_DATE_FROM?: string
}

const noAccess = new Set(['ACCESS_DENIED', 'insufficient_scope', 'INVALID_CREDENTIALS', 'NO_AUTH_FOUND'])
const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const mcpTools = {
  identity: ['profile', 'get_current_user', 'user.current', 'user_current', 'get_profile'],
  calendars: ['calendar.list_calendars', 'calendar.section.get', 'calendar_section_get',
    'list_calendars', 'get_calendars', 'calendar_get_calendars'],
  events: ['calendar.list_events', 'calendar.search_events', 'calendar.event.get', 'calendar_event_get',
    'list_calendar_events', 'get_calendar_events', 'search_calendar_events', 'calendar_get_events'],
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function mcpCalendar(endpoint: string, action: string, input: Scope) {
  let failure = 'calendar_mcp_tools'
  try {
    const rpc = makeClient(endpoint)
    const tools: Tool[] = []
    let cursor: string | undefined
    for (let page = 0; page < 8; page++) {
      const result = rpc('tools/list', cursor ? { cursor } : {})
      if (!Array.isArray(result.tools)) throw Error('Missing tool list')
      tools.push(...result.tools)
      const next = typeof result.nextCursor === 'string' ? result.nextCursor : undefined
      if (!next) break
      if (next === cursor || page === 7) throw Error('Incomplete tool list')
      cursor = next
    }
    const find = (names: string[]) => tools.find((tool) => names.includes(tool.name) && tool.inputSchema)
    const listEvents = find(mcpTools.events)
    if (!listEvents) return { error: failure }
    const call = (tool: Tool, args: object) => toolPayload(rpc('tools/call', { name: tool.name, arguments: args }))
    const collect = (tool: Tool, bounds: Scope, keys: string[]) => {
      const rows: Record<string, unknown>[] = []
      let cursor: string | undefined
      for (let page = 0; page < 8; page++) {
        const args = argumentsFor(tool.inputSchema, { ...bounds, cursor })
        const result = unpack(call(tool, args), keys)
        rows.push(...result.rows)
        if (!result.cursor) return rows
        if (cursor === result.cursor || JSON.stringify(args) === JSON.stringify(
          argumentsFor(tool.inputSchema, { ...bounds, cursor: result.cursor }))) break
        cursor = result.cursor
      }
      throw Error('Incomplete calendar result')
    }
    if (action === 'calendars') {
      const listCalendars = find(mcpTools.calendars)
      const used = new Set<keyof Scope>()
      argumentsFor(listEvents.inputSchema, { start: '2026-01-01T00:00:00Z',
        end: '2026-01-02T00:00:00Z', ...(listCalendars ? { calendar: '1' } : {}) }, used)
      if (!used.has('start') || !used.has('end')) return { error: failure }
      const calendars = listCalendars ? collect(listCalendars, {}, ['calendars', 'sections'])
        : [{ id: 'mcp-events', name: 'Bitrix24' }]
      failure = 'calendar_mcp_identity'
      const profileTool = find(mcpTools.identity)
      if (!profileTool) return { error: failure }
      const response = record(call(profileTool, argumentsFor(profileTool.inputSchema, {})))
      const profile = record(response.result ?? response.user ?? response.profile ?? response)
      const portal = String(profile.portal ?? profile.domain ?? response.domain ?? response.portal ?? '')
      const user = String(profile.id ?? profile.ID ?? profile.userId ?? profile.user_id ?? '')
      if (!portal || !user) return { error: failure }
      const account = String(profile.email ?? profile.EMAIL ?? profile.name ?? profile.NAME ?? user) + ' · ' + portal
      return { account, account_id: portal.toLowerCase() + '/' + user, items: calendars.map((row) => {
        const id = String(row.id ?? row.ID ?? row.calendarId ?? row.calendar_id ?? '')
        if (!id) throw Error('Missing calendar ID')
        return { id, summary: String(row.name ?? row.NAME ?? row.summary ?? row.title ?? id), accessRole: 'reader' }
      }) }
    }
    failure = 'bitrix_calendar_response'
    const bounds = input.calendar === 'mcp-events' ? { start: input.start, end: input.end } : input
    const rows = collect(listEvents, bounds, ['events', 'meetings'])
    return { items: rows.filter((row) => row.DELETED !== 'Y').map((row) => {
      if (typeof row.DATE_FROM === 'string') return event(row as Event)
      return { ...toEvent(row), iCalUID: row.iCalUID ?? row.ical_uid }
    }) }
  } catch {
    return { error: failure }
  }
}

function list<T>(origin: string, method: string, params: object, optional = false) {
  const items: T[] = []
  let start: number | undefined
  do {
    const response = http(origin + '/rest/' + method, 'POST', JSON.stringify({ ...params, start }),
      { 'Content-Type': 'application/json' }, optional ? [403] : [])
    if (optional && response.status === 403) return { items: [] }
    const body = JSON.parse(response.body)
    if (noAccess.has(body.error)) return optional ? { items: [] } : { error: 'bitrix_calendar_permission' }
    if (body.error || !Array.isArray(body.result)) return { error: 'bitrix_calendar_response' }
    items.push(...body.result)
    if (body.next == null) break
    if (!Number.isSafeInteger(body.next) || body.next <= (start ?? 0)) {
      return { error: 'bitrix_calendar_response' }
    }
    start = body.next
  } while (true)
  return { items }
}

function isoLocal(value: string) {
  if (/^\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)?)?$/.test(value)) {
    return value.replace(' ', 'T')
  }
  const numeric = /^(\d{1,2})([./])(\d{1,2})\2(\d{4})(?: (\d{1,2}):(\d\d)(?::(\d\d))?(?: (am|pm))?)?$/i.exec(value)
  if (numeric) {
    const [, first, separator, second, year, hour, minute, seconds = '00', period] = numeric
    const [day, month] = separator === '.' ? [first, second] : [second, first]
    const date = year + '-' + month.padStart(2, '0') + '-' + day.padStart(2, '0')
    if (!hour) return date
    const hours = period ? Number(hour) % 12 + (period.toLowerCase() === 'pm' ? 12 : 0) : Number(hour)
    return date + 'T' + String(hours).padStart(2, '0') + ':' + minute + ':' + seconds
  }
  const formatted = /^\w{3} (\w{3})\s+(\d{1,2}) (\d{4}) (\d\d:\d\d:\d\d)$/.exec(value)
  if (formatted) {
    const [, month, day, year, time] = formatted
    const index = months.indexOf(month)
    if (index >= 0) return year + '-' + String(index + 1).padStart(2, '0') + '-' + day.padStart(2, '0') + 'T' + time
  }
  return ''
}

function boundary(raw: string, formatted: string | undefined, timeZone: string | undefined,
  offset: string | undefined, allDay: boolean): Moment {
  const value = isoLocal(raw) || isoLocal(formatted ?? '')
  if (!value) throw Error('Unsupported calendar date')
  if (allDay) return { date: value.slice(0, 10), timeZone }
  if (value.length <= 10) throw Error('Missing calendar time')
  const minutes = Number(offset) / 60
  if (timeZone || /(?:Z|[+-]\d\d:\d\d)$/.test(value) || !Number.isInteger(minutes) || Math.abs(minutes) > 840) {
    return { dateTime: value, timeZone }
  }
  const hours = String(Math.floor(Math.abs(minutes) / 60)).padStart(2, '0')
  const remainder = String(Math.abs(minutes) % 60).padStart(2, '0')
  return { dateTime: value + (minutes < 0 ? '-' : '+') + hours + ':' + remainder }
}

function event(row: Event) {
  if (!row.ID) throw Error('Missing calendar event ID')
  const allDay = row.DT_SKIP_TIME === 'Y'
  const start = boundary(row.DATE_FROM, row.DATE_FROM_FORMATTED, row.TZ_FROM, row.TZ_OFFSET_FROM, allDay)
  const end = boundary(row.DATE_TO, row.DATE_TO_FORMATTED, row.TZ_TO || row.TZ_FROM, row.TZ_OFFSET_TO, allDay)
  const localEnd = isoLocal(row.DATE_TO)
  if (end.date && (end.date === start.date || localEnd.length === 10 || /T23:59(?::59)?$/.test(localEnd))) {
    end.date = new Date(Date.parse(end.date) + 86_400_000).toISOString().slice(0, 10)
  }
  const exception = Number(row.RECURRENCE_ID) > 0
  const recurringEventId = exception ? String(row.RECURRENCE_ID) : row.RRULE?.FREQ ? String(row.ID) : undefined
  const originalStartTime = recurringEventId ? exception && row.ORIGINAL_DATE_FROM
    ? boundary(row.ORIGINAL_DATE_FROM, undefined, row.TZ_FROM, row.TZ_OFFSET_FROM, allDay) : start : undefined
  return { id: String(row.ID), summary: row.NAME, description: row.DESCRIPTION, location: row.LOCATION,
    start, end, recurringEventId, originalStartTime }
}

function listDavCalendars(origin: string, selected?: string) {
  const defaults = ['/bitrix/groupdav.php/', '/.well-known/caldav', '/bitrix/groupdav.php', '/']
  if (!selected) return davCalendars(origin, defaults)
  const explicit = davCalendars(origin, [selected])
  if (!/^\/bitrix\/groupdav\.php\/[^/]+\/[^/]+\/calendar\/\d+\/?$/.test(selected.slice(origin.length))) {
    return explicit
  }

  // Some Bitrix portals serve the requested Exchange section but omit it from discovery.
  try {
    const automatic = davCalendars(origin, defaults)
    const sections = new Set(explicit.items.map((item) => url(origin, item.id).replace(/\/$/, '')))
    return { ...automatic, items: [
      ...automatic.items.filter((item) => !sections.has(url(origin, item.id).replace(/\/$/, ''))),
      ...explicit.items,
    ] }
  } catch (error) {
    if (error instanceof DavDiscoveryError) return explicit
    throw error
  }
}

module.exports = run(({ action, origin, webhook_user, calendar, start, end, connection_kind, mcp_url, dav_url }) => {
  if (mcp_url) return mcpCalendar(mcp_url, action, { calendar, start, end })
  if (connection_kind === 'ical') return feed(origin, action, start, end)
  if (connection_kind === 'basic') {
    if (action === 'calendars') {
      try {
        return listDavCalendars(origin, dav_url)
      } catch (error) {
        if (error instanceof DavDiscoveryError) return { error: error.code }
        throw error
      }
    }
    if (action === 'events') return davEvents(origin, calendar, start, end)
  }
  if (action === 'calendars') {
    const personal = list<Section>(origin, 'calendar.section.get', { type: 'user', ownerId: Number(webhook_user) })
    if ('error' in personal) return personal
    const company = list<Section>(origin, 'calendar.section.get', { type: 'company_calendar', ownerId: 0 }, true)
    if ('error' in company) return company
    const convert = (rows: Section[], prefix: string) => rows
      .filter((row) => /^[1-9]\d*$/.test(String(row.ID)) && row.PERM?.view_full !== false)
      .map((row) => ({ id: prefix + row.ID, summary: row.NAME || String(row.ID),
        backgroundColor: /^#[0-9a-f]{6}$/i.test(row.COLOR ?? '') ? row.COLOR : undefined, accessRole: 'reader' }))
    return { items: [...convert(personal.items, 'user/' + webhook_user + '/'), ...convert(company.items, 'company_calendar/0/')] }
  }
  if (action === 'events') {
    const section = /^(user|company_calendar)\/(\d+)\/([1-9]\d*)$/.exec(calendar)
    if (!section) return { error: 'bitrix_calendar_response' }
    const [, type, owner, id] = section
    if (owner !== (type === 'user' ? webhook_user : '0')) return { error: 'bitrix_calendar_permission' }
    // Bitrix filters by calendar dates. Include adjacent days for events across time zones.
    const day = (value: string, offset: number) => new Date(Date.parse(value) + offset).toISOString().slice(0, 10)
    const entries = list<Event>(origin, 'calendar.event.get', { type, ownerId: Number(owner),
      section: [Number(id)], from: day(start, -86_400_000), to: day(end, 86_400_000) })
    if ('error' in entries) return entries
    try {
      return { items: entries.items.filter((row) => row.DELETED !== 'Y' && String(row.SECTION_ID ?? id) === id).map(event) }
    } catch {
      return { error: 'bitrix_calendar_response' }
    }
  }
  return { error: 'bitrix_calendar_permission' }
})
