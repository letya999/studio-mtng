import { http } from './protocol'

type JsonRecord = Record<string, unknown>
type Schema = {
  type?: string; format?: string; properties?: Record<string, Schema>; items?: Schema
  enum?: unknown[]; required?: string[]; anyOf?: Schema[]; default?: unknown
  $ref?: string; $defs?: Record<string, Schema>; definitions?: Record<string, Schema>
}
export type Tool = { name: string; inputSchema: Schema }
export type Scope = { calendar?: string; start?: string; end?: string; cursor?: string }

export function object(value: unknown): JsonRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as JsonRecord : {}
}

export function field(record: JsonRecord, ...keys: string[]): unknown {
  for (const key of keys) {
    const value = record[key]
    if (value != null) return value
  }
}

export function text(value: unknown): string {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}

export function makeClient(url: string) {
  const headers: Record<string, string> = {
    Accept: 'application/json, text/event-stream', 'Content-Type': 'application/json',
  }
  let id = 0

  function rpc(method: string, params: JsonRecord = {}, notification = false) {
    const response = http(url, 'POST', JSON.stringify({
      jsonrpc: '2.0', id: notification ? undefined : ++id, method, params,
    }), headers)
    if (response.session) headers['Mcp-Session-Id'] = response.session
    if (notification) return {}
    const value = object(JSON.parse(response.body))
    if (value.id !== id || value.error || !value.result) throw Error('Unexpected MCP reply')
    return object(value.result)
  }

  const init = rpc('initialize', {
    protocolVersion: '2025-03-26', capabilities: {},
    clientInfo: { name: 'Studio Meeting', version: '1.0' },
  })
  const version = text(init.protocolVersion)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(version)) throw Error('Unexpected MCP version')
  headers['MCP-Protocol-Version'] = version
  rpc('notifications/initialized', {}, true)
  return rpc
}

function schemaShape(entry: Schema, root: Schema): Schema {
  const variant = entry.anyOf?.find((item) => item.type !== 'null') ?? entry
  const ref = variant.$ref?.match(/^#\/(\$defs|definitions)\/([^/]+)$/)
  return ref ? root[ref[1] as '$defs' | 'definitions']?.[ref[2]] ?? variant : variant
}

function scalar(value: string | undefined, schema: Schema, root: Schema): unknown {
  if (value == null) return undefined
  const shape = schemaShape(schema, root)
  if (shape.type === 'array') return [scalar(value, shape.items ?? {}, root)]
  if (shape.type === 'integer' || shape.type === 'number') {
    const parsed = Number(value)
    if (!Number.isSafeInteger(parsed)) throw Error('Invalid numeric calendar identifier')
    return parsed
  }
  return shape.format === 'date' ? value.slice(0, 10) : value
}

const startNames = new Set([
  'from', 'start', 'since', 'datestart', 'startdate', 'starttime', 'startdatetime',
  'datemin', 'timemin', 'datefrom', 'timefrom', 'periodstart', 'startat',
  'fromdate', 'fromdatetime', 'fromtime', 'rangestart', 'intervalstart', 'startperiod', 'calendarstart',
  'startts', 'fromts', 'begindate', 'eventdatetimefrom', 'sinceat', 'rangefrom',
])
const endNames = new Set([
  'to', 'end', 'until', 'dateend', 'enddate', 'endtime', 'enddatetime',
  'datemax', 'timemax', 'dateto', 'timeto', 'periodend', 'endat',
  'todate', 'todatetime', 'totime', 'rangeend', 'intervalend', 'endperiod', 'calendarend',
  'endts', 'tots', 'eventdatetimeto', 'untilat', 'rangeto',
])

export function argumentsFor(schema: Schema, input: Scope, used = new Set<keyof Scope>(), root = schema): JsonRecord {
  const args: JsonRecord = {}
  for (const [name, entry] of Object.entries(schema.properties ?? {})) {
    const normalized = name.toLowerCase().replace(/[^a-z]/g, '')
    const shape = schemaShape(entry, root)
    let value: unknown
    if (startNames.has(normalized)) {
      value = scalar(input.start, shape, root)
      if (value !== undefined) used.add('start')
    } else if (endNames.has(normalized)) {
      value = scalar(input.end, shape, root)
      if (value !== undefined) used.add('end')
    } else if (['calendarid', 'calendarids', 'calendar', 'calendars', 'layerid', 'layerids'].includes(normalized)) {
      value = scalar(input.calendar, shape, root)
      if (value !== undefined) used.add('calendar')
    } else if (['pagetoken', 'cursor', 'continuationtoken', 'pagecursor'].includes(normalized)) {
      value = scalar(input.cursor, shape, root)
    } else if (normalized === 'timezone' || normalized === 'tz') {
      value = 'UTC'
    } else if (shape.properties && ['range', 'timerange', 'daterange', 'period', 'interval', 'filter', 'searchfilter',
      'timeinterval', 'dateinterval', 'pagination', 'request', 'query', 'params', 'input'].includes(normalized)) {
      const nested = argumentsFor(shape, input, used, root)
      if (Object.keys(nested).length) value = nested
    }
    if (value === undefined && schema.required?.includes(name)) {
      if (entry.default !== undefined) value = entry.default
      else if (shape.enum?.length === 1) value = shape.enum[0]
      else throw Error('Unsupported required MCP tool argument')
    }
    if (value !== undefined) args[name] = value
  }
  return args
}

export function toolPayload(reply: JsonRecord) {
  if (reply.isError) throw Error('Yandex tool failed')
  if (reply.structuredContent != null) return reply.structuredContent
  if (!Array.isArray(reply.content)) throw Error('Expected MCP tool results')
  const parts = reply.content.map(object).filter((part) => part.type === 'text')
  if (parts.length !== 1 || typeof parts[0].text !== 'string') throw Error('Expected JSON tool results')
  return JSON.parse(parts[0].text)
}

export function unpack(payload: unknown, keys: string[], depth = 0): { rows: JsonRecord[]; cursor?: string } {
  if (Array.isArray(payload)) return { rows: payload.map(object) }
  if (depth >= 4) throw Error('Unexpected nested MCP tool results')
  const record = object(payload)
  const cursor = text(field(record, 'nextPageToken', 'next_page_token', 'nextCursor', 'next_cursor'))
  for (const key of [...keys, 'items', 'data', 'result', 'results', 'value']) {
    if (record[key] == null) continue
    const inner = unpack(record[key], keys, depth + 1)
    return { ...inner, cursor: cursor || inner.cursor }
  }
  throw Error('Expected MCP list results')
}

function date(value: unknown, timezone?: string): { date?: string; dateTime?: string; timeZone?: string } | undefined {
  const item = object(value)
  let raw = text(field(item, 'date', 'dateTime', 'datetime', 'date_time', 'value', 'time') ?? value)
  if (/^\d{10}(?:\d{3})?$/.test(raw)) raw = new Date(Number(raw) * (raw.length === 10 ? 1000 : 1)).toISOString()
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return { date: raw }
  if (!/^\d{4}-\d{2}-\d{2}T/.test(raw) || !isFinite(Date.parse(raw))) return undefined
  return { dateTime: raw, timeZone: text(field(item, 'timeZone', 'timezone', 'time_zone', 'tz')) || timezone }
}

export function toEvent(record: JsonRecord) {
  const row = { ...record, ...object(record.event) }
  const id = text(field(row, 'id', 'eventId', 'event_id', 'uid'))
  const timezone = text(field(row, 'timezone', 'timeZone', 'time_zone', 'tz')) || undefined
  const range = object(field(row, 'period', 'dateTime', 'date_time', 'time_range'))
  const start = date(field(row, 'start', 'startAt', 'start_at', 'startDate', 'start_date', 'startTime',
    'start_time', 'startDateTime', 'start_datetime', 'start_date_time', 'dateFrom', 'date_from', 'from')
    ?? field(range, 'start', 'from'), timezone)
  const end = date(field(row, 'end', 'endAt', 'end_at', 'endDate', 'end_date', 'endTime',
    'end_time', 'endDateTime', 'end_datetime', 'end_date_time', 'dateTo', 'date_to', 'to')
    ?? field(range, 'end', 'to'), timezone)
  if (!id || !start || !end) throw Error('Unexpected MCP event fields')
  const attendees = field(row, 'attendees', 'participants', 'members')
  const meeting = object(field(row, 'conference', 'telemost', 'videoConference', 'video_conference'))
  return {
    id, start, end, iCalUID: text(field(row, 'iCalUID', 'ical_uid', 'uid')) || id,
    summary: text(field(row, 'summary', 'title', 'name', 'subject')),
    description: text(field(row, 'description', 'details')),
    location: text(field(row, 'location', 'place')),
    htmlLink: text(field(row, 'url', 'htmlLink', 'html_link', 'web_url')),
    hangoutLink: text(field(row, 'meeting_url', 'telemost_url', 'conference_url')
      ?? field(meeting, 'url', 'join_url', 'link')),
    status: text(row.status) === 'canceled' ? 'cancelled' : text(row.status),
    attendees: Array.isArray(attendees) ? attendees.map((item) => {
      const person = object(item)
      const address = object(field(person, 'person', 'user', 'contact'))
      return {
        email: text(field(person, 'email', 'address') ?? field(address, 'email', 'address') ?? item),
        displayName: text(field(person, 'displayName', 'display_name', 'name') ?? field(address, 'name')),
      }
    }) : [],
  }
}
