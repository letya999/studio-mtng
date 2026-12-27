import { calendarCopies, preferredCalendarCopy } from '../../entities/meeting/calendarCopies'
import { calendarSource, calendarSourceLabel } from '../../entities/meeting/calendarSource'
import { localMeetings } from './localMeetings'
import type { Meeting, Snapshot, WorkCalendar } from '../../../shared/contracts'

export type CalendarLayout = {
  sidebarClosed?: boolean; detailMode?: 'dialog' | 'side'
  hiddenAccounts?: Record<string, boolean>; closedAccounts?: Record<string, boolean>
  visibleCalendars?: Record<string, boolean>
}
export function loadCalendarLayout(calendarUIKey: string): CalendarLayout {
  try { return JSON.parse(localStorage.getItem(calendarUIKey) ?? '{}') ?? {} }
  catch { return {} }
}
export function calendarVisible(layout: CalendarLayout, key: string, calendar?: WorkCalendar) {
  return layout.visibleCalendars?.[key] ?? calendar?.selected ?? true
}
export function gridZones(snapshot: Snapshot) {
  return Object.fromEntries(snapshot.calendars.map((item) => {
    const key = item.account + '/' + item.id
    return [key, snapshot.settings.calendar_zones?.[key] ?? item.timeZone ?? snapshot.settings.calendar_zone ?? 'local']
  }))
}

export function calendarData(snapshot: Snapshot, layout: CalendarLayout, recordingLabel: string) {
  const calendarAccounts = snapshot.calendar_accounts ?? snapshot.accounts
  const disconnectedAccounts = new Set(calendarAccounts
    .filter((item) => item.calendar_connected === false).map((item) => item.id))
  const connectedAccounts = calendarAccounts.filter((item) => !disconnectedAccounts.has(item.id))
  const connectedCalendars = snapshot.calendars.filter((item) => item.connected !== false)
  const localEvents = localMeetings(snapshot.jobs, recordingLabel)
  const availableCalendars = new Map(snapshot.calendars.map((item) => [item.account + '/' + item.id, item]))
  const eventCopies = calendarCopies([...snapshot.events, ...localEvents])
  const calendarEvents = [...eventCopies.values()].flatMap((copies) => {
    const visible = copies.filter((item) => {
      const key = item.account + '/' + item.calendar
      const calendar = availableCalendars.get(key)
      return !item.calendar_removed && !disconnectedAccounts.has(item.account) && calendar?.connected !== false
        && !layout.hiddenAccounts?.[item.account] && calendarVisible(layout, key, calendar)
    })
    const primary = visible.filter((item) => availableCalendars.get(item.account + '/' + item.calendar)?.primary)
    const item = preferredCalendarCopy(primary.length ? primary : visible)
    return item ? [{ ...item, copy_ids: copies.map((copy) => copy.id),
      color: snapshot.settings.calendar_colors?.[item.account + '/' + item.calendar] ?? item.color }] : []
  })
  const calendarSources = Object.fromEntries(calendarEvents.map((event) =>
    [event.id, calendarSourceLabel(eventSource(event), false)]))

  function eventSource(event: Meeting) {
    const key = event.account + '/' + event.calendar
    return calendarSource(availableCalendars.get(key), calendarAccounts.find((row) => row.id === event.account),
      snapshot.calendar_plugins ?? [], event, snapshot.settings.calendar_labels?.[key],
      snapshot.settings.account_labels?.[event.account])
  }

  return { calendarAccounts, connectedAccounts, connectedCalendars, disconnectedAccounts,
    availableCalendars, localEvents, eventCopies, calendarEvents, calendarSources, eventSource }
}
