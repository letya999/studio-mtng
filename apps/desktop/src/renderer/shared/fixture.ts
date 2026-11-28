import type { Meeting, Snapshot, WorkCalendar } from '../../shared/contracts'

const calendars: WorkCalendar[] = [
  { id: 'north', account: '1', name: 'Product', color: '#5b83cb', primary: true },
  { id: 'line', account: '2', name: 'Design', color: '#568d76', primary: true },
  { id: 'pulse', account: '3', name: 'Operations', color: '#ac8351', primary: true },
  { id: 'forma', account: '4', name: 'Advisory', color: '#9476b4', primary: true },
]
const items = [
  [23, '09:30', '10:15', 0, 'Weekly planning'],
  [23, '11:30', '12:20', 1, 'Interface audit'],
  [23, '15:00', '15:50', 2, 'Launch coordination'],
  [24, '10:00', '10:45', 2, 'Delivery status'],
  [24, '11:00', '12:00', 3, 'Client meeting'],
  [24, '11:30', '12:25', 0, 'Metrics review'],
  [24, '14:00', '15:30', 1, 'Working session'],
  [25, '09:30', '10:30', 0, 'Product sync'],
  [25, '11:15', '12:00', 1, 'Design review'],
  [25, '13:30', '14:30', 3, 'December planning'],
  [25, '16:30', '17:15', 2, 'Launch retrospective'],
  [26, '10:00', '10:45', 3, 'Materials review'],
  [26, '12:00', '13:00', 0, 'Release plan'],
  [26, '15:00', '15:45', 1, 'Feedback review'],
  [27, '09:00', '09:45', 2, 'Weekly status'],
  [27, '11:00', '11:50', 1, 'Team demo'],
  [27, '14:00', '15:00', 3, 'November retrospective'],
] as const
const events: Meeting[] = items.map(([day, start, end, group, title], i) => ({
  id: String(i + 1), account: calendars[group].account, calendar: calendars[group].id,
  calendar_name: calendars[group].name, color: calendars[group].color,
  title, description: 'Discuss decisions, next steps, and owners.',
  attendees: ['Anna Parker', 'Michael Reed', 'Elena Blake'],
  start: `2026-11-${day}T${start}:00`, end: `2026-11-${day}T${end}:00`,
  all_day: false, start_date: null, end_date: null, url: '', meeting_url: '',
}))
export const demo: Snapshot = {
  version: 1, default_model: 'gigaam-v3-e2e-rnnt',
  events, calendars,
  accounts: calendars.map((calendar) => ({
    id: calendar.account, name: calendar.name, email: `team@${calendar.id}.example`,
    full_drive: false,
  })),
  jobs: [], destinations: [], models: [], settings: { theme: 'light' },
  obs: { connected: true, recording: false, started: '', origin: 'obs', binary: '', problem: '' },
  syncing: false, paths: { recordings: '', outputs: '', models: '' }, export_progress: {},
}
