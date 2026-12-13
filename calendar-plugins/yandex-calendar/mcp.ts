import { http } from '../protocol'
import { argumentsFor, field, makeClient, object, text, toEvent, toolPayload, unpack,
  type Scope, type Tool } from '../mcp'

export function yandexMcp(url: string, action: 'calendars' | 'events', input: Scope) {
  let error = 'yandex_calendar_service'
  try {
    const rpc = makeClient(url)
    error = 'yandex_calendar_tools'
    const name = action === 'calendars' ? 'calendar.list_calendars' : 'calendar.list_events'
    let tool: Tool | undefined
    let listCursor: string | undefined
    for (let page = 0; page < 4 && !tool; page++) {
      const listed = rpc('tools/list', listCursor ? { cursor: listCursor } : {})
      if (!Array.isArray(listed.tools)) throw Error('Missing Yandex calendar tool list')
      tool = (listed.tools as Tool[]).find((item) => item.name === name)
      listCursor = text(listed.nextCursor)
      if (!listCursor) break
    }
    if (!tool?.inputSchema) throw Error('Missing Yandex calendar tool')
    error = 'yandex_calendar_format'
    const rows: JsonRecord[] = []
    let cursor: string | undefined
    for (let page = 0; page < 8; page++) {
      const used = new Set<keyof Scope>()
      const args = argumentsFor(tool.inputSchema, { ...input, cursor }, used)
      if (action === 'events' && !(['calendar', 'start', 'end'] as const).every((key) => used.has(key))) {
        throw Error('The Yandex tool does not accept a calendar and date range')
      }
      const result = unpack(toolPayload(rpc('tools/call', { name, arguments: args })), [action])
      rows.push(...result.rows)
      if (!result.cursor) break
      if (page === 7 || result.cursor === cursor
          || JSON.stringify(args) === JSON.stringify(argumentsFor(tool.inputSchema, { ...input, cursor: result.cursor }))) {
        throw Error('Could not finish reading Yandex calendar pages')
      }
      cursor = result.cursor
    }
    if (action === 'events') return { items: rows.map(toEvent) }

    error = 'yandex_calendar_identity'
    const identity = object(JSON.parse(http('https://login.yandex.ru/info').body))
    const account = text(field(identity, 'default_email', 'login'))
    const accountId = text(identity.id)
    if (!account || !accountId) throw Error('Missing Yandex account')
    error = 'yandex_calendar_format'
    return { account, account_id: accountId, items: rows.map((item) => {
      const row = { ...item, ...object(item.calendar) }
      const id = text(field(row, 'id', 'calendarId', 'calendar_id', 'layer_id'))
      if (!id) throw Error('Missing Yandex calendar ID')
      return {
        id, summary: text(field(row, 'title', 'summary', 'name')) || id, accessRole: 'reader',
        primary: field(row, 'primary', 'isPrimary', 'is_primary', 'is_default') === true,
        timeZone: text(field(row, 'timeZone', 'time_zone', 'timezone', 'tz')) || undefined,
      }
    }) }
  } catch {
    return { error }
  }
}
