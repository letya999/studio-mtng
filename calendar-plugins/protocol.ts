type Xml = [string, string, Xml[]]
type Response = { status: number; body: string; xml?: Xml; etag?: string; session?: string; location?: string; error?: string }
type Moment = { date?: string; dateTime?: string; timeZone?: string }
type EventData = { summary: string; description: string; location: string; start: Moment; end: Moment }
type Command = {
  action: 'describe' | 'calendars' | 'events' | 'create' | 'update' | 'delete'
  origin: string; mcp_url?: string; webhook_user?: string; dav_url?: string
  connection?: string; connection_kind?: 'basic' | 'token' | 'browser' | 'webhook' | 'ical'
  calendar: string; start: string; end: string; event: EventData; id: string; version?: string
}
declare const Host: {
  inputString(): string; outputString(value: string): void
  getFunctions(): { calendar_http(offset: bigint): bigint }
}
declare const Memory: {
  fromString(value: string): { offset: bigint }
  find(offset: bigint): { readString(): string }
}

export function run(handler: (command: Command) => object) {
  return { dispatch() {
    const command: Command = JSON.parse(Host.inputString())
    const result = command.action === 'describe' ? { api: 1 } : handler(command)
    Host.outputString(JSON.stringify(result))
    return 0
  } }
}

export type { EventData, Moment, Xml }

export function http(url: string, method = 'GET', body?: string, headers?: Record<string, string>,
  accepted: number[] = []): Response {
  const payload = Memory.fromString(JSON.stringify({ url, method, headers, body }))
  const response = Memory.find(Host.getFunctions().calendar_http(payload.offset))
  const result: Response = JSON.parse(response.readString())
  if (result.error || (!accepted.includes(result.status) && (result.status < 200 || result.status >= 300))) {
    throw Error('Calendar request failed (' + (result.status ?? result.error) + ')')
  }
  return result
}
