import type { Job, Meeting } from '../../../shared/contracts'

export const localAccount = 'local'
export const localCalendar = 'recordings'
export const localCalendarKey = localAccount + '/' + localCalendar
export const localCalendarColor = '#286a70'

export function localMeetings(jobs: Job[], name: string): Meeting[] {
  return jobs.filter((job) => ['file', 'native', 'obs', 'archive'].includes(job.origin) && (!job.event_key || job.event_key === 'local:' + job.id)).map((job) => {
    const start = Date.parse(job.started)
    const end = job.origin === 'archive' ? start + Math.max(60, job.audio_duration || 0) * 1000
      : Date.parse(job.ended ?? job.started)
    return {
      id: 'local:' + job.id, local_job_id: job.id, account: localAccount, calendar: localCalendar,
      calendar_name: name, color: localCalendarColor, title: job.title, description: job.description,
      attendees: job.attendees, start: job.started,
      end: new Date(Math.max(start + 30_000, end)).toISOString(),
      all_day: false, start_date: null, end_date: null, url: '', meeting_url: '',
    }
  })
}
