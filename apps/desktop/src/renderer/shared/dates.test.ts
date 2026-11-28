import { expect, test } from 'bun:test'
import { meetingTime } from './dates'

test('meeting time uses the owning calendar time zone and dotted 24-hour clocks', () => {
  const start = '2026-01-14T10:05:00Z'
  const end = '2026-01-14T10:40:00Z'
  expect(meetingTime(start, end, 'Europe/Moscow')).toBe('13.05 - 13.40')
  expect(meetingTime(start, end, 'America/New_York')).toBe('05.05 - 05.40')
})
