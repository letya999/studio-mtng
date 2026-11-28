import type { Locale } from '../../shared/contracts'

export function dateLabel(value: string | Date, locale: Locale, style: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat(locale, style).format(new Date(value))
}
export const zoneOption = (zone?: string) => zone === 'local' ? undefined : zone
export const shortDate = (value: string | Date, locale: Locale, zone?: string) =>
  dateLabel(value, locale, { day: 'numeric', month: 'short', timeZone: zoneOption(zone) })
export const time = (value: string | Date, locale: Locale, zone?: string) =>
  dateLabel(value, locale, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: zoneOption(zone) })

export function meetingTime(start: string, end: string, zone: string) {
  const clock = (value: string) => time(value, 'en', zone).replace(':', '.')
  return `${clock(start)} - ${clock(end)}`
}

export function dayKey(value: Date = new Date(), zone?: string) {
  if (zoneOption(zone)) {
    return new Intl.DateTimeFormat('sv-SE', {
      year: 'numeric', month: '2-digit', day: '2-digit', timeZone: zone,
    }).format(value)
  }
  const part = (n: number) => String(n).padStart(2, '0')
  return `${value.getFullYear()}-${part(value.getMonth() + 1)}-${part(value.getDate())}`
}
