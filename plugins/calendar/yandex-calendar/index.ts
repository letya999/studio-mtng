import ICAL from 'ical.js'
import { http, run, type EventData, type Moment } from '../protocol'
import { yandexMcp } from './mcp'
import { calendars, decode, events, url } from '../caldav'

declare const module: { exports: unknown }
function setFields(event: ICAL.Event, input: EventData) {
  const time = (part: Moment) => part.date ? ICAL.Time.fromDateString(part.date)
    : ICAL.Time.fromJSDate(new Date(part.dateTime!), true)
  event.summary = input.summary
  event.description = input.description
  event.location = input.location
  event.startDate = time(input.start)
  event.endDate = time(input.end)
  event.component.updatePropertyWithValue('dtstamp', ICAL.Time.fromJSDate(new Date(), true))
}
module.exports = run(({ action, origin, mcp_url, calendar, id, start, end, event, version }) => {
  if (mcp_url && (action === 'calendars' || action === 'events')) {
    return yandexMcp(mcp_url, action, { calendar, start, end })
  }
  if (action === 'calendars') return calendars(origin)
  if (action === 'events') return events(origin, calendar, start, end)
  const headers: Record<string, string> = { 'Content-Type': 'text/calendar; charset=utf-8' }
  if (version) headers['If-Match'] = version
  if (action === 'delete') {
    http(url(origin, id), 'DELETE', undefined, headers)
    return { deleted: true }
  }
  if (action === 'update') {
    const resource = http(url(origin, id))
    const root = new ICAL.Component(ICAL.parse(resource.body))
    const target = new ICAL.Event(root.getFirstSubcomponent('vevent')!)
    if (target.isRecurring() || target.isRecurrenceException() || target.attendees.length) {
      throw Error('Only appointments without guests can be edited here')
    }
    if (resource.etag && !version) headers['If-Match'] = resource.etag
    setFields(target, event)
    http(url(origin, id), 'PUT', root.toString(), headers)
    const changed = http(url(origin, id))
    return { event: decode(changed.body, id, changed.etag ?? '')[0] }
  }
  const path = calendar.replace(/\/$/, '') + '/' + encodeURIComponent(id) + '.ics'
  const root = new ICAL.Component('vcalendar')
  root.addPropertyWithValue('version', '2.0')
  root.addPropertyWithValue('prodid', '-//Studio Meeting//Calendar Connector//EN')
  const target = new ICAL.Event()
  target.uid = id + '@studio-mtng.local'
  setFields(target, event)
  root.addSubcomponent(target.component)
  headers['If-None-Match'] = '*'
  http(url(origin, path), 'PUT', root.toString(), headers, [412])
  const created = http(url(origin, path))
  return { event: decode(created.body, path, created.etag ?? '')[0] }
})
