import type { Locale, Meeting } from '../../../shared/contracts'
import { meetingTime, shortDate } from '../../shared/dates'

export function meetingSchedule(meeting: Meeting, locale: Locale, zone: string, allDay: string) {
  const start = meeting.all_day && meeting.start_date
    ? shortDate(meeting.start_date + 'T12:00:00', locale) : shortDate(meeting.start, locale, zone)
  const end = meeting.all_day && meeting.end_date
    ? shortDate(new Date(new Date(meeting.end_date + 'T12:00:00').getTime() - 86_400_000), locale)
    : shortDate(meeting.end, locale, zone)
  const dates = start === end ? start : `${start} – ${end}`
  return dates + ' · ' + (meeting.all_day ? allDay : meetingTime(meeting.start, meeting.end, zone))
}
