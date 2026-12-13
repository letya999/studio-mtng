import type { Account, CalendarConnector, Meeting, WorkCalendar } from '../../../shared/contracts'

export type CalendarSource = { calendar: string; provider: string; account: string }

export function calendarSource(
  calendar: WorkCalendar | undefined, account: Account | undefined, plugins: CalendarConnector[],
  meeting?: Meeting, name?: string, accountName?: string,
): CalendarSource {
  const plugin = calendar?.plugin ?? account?.calendar_plugin ?? meeting?.calendar_plugin
  const provider = plugins.find((item) => item.id === plugin)?.name ?? plugin
  return {
    calendar: name || calendar?.name || meeting?.calendar_name || '',
    provider: provider ?? '',
    account: accountName || account?.email || '',
  }
}

export function calendarSourceLabel(source: CalendarSource, showAccount = true) {
  return [...new Set([source.calendar, source.provider, showAccount ? source.account : ''].filter(Boolean))].join(' · ')
}
