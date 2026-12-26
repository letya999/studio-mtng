import type { Meeting } from '../../../shared/contracts'

export type CalendarOverlap = {
  id: string; start: number; end: number; sharedStart: number; sharedEnd: number; meetings: Meeting[]
}

export function calendarOverlaps(events: Meeting[]): { singles: Meeting[]; overlaps: CalendarOverlap[] } {
  const singles: Meeting[] = []
  const overlaps: CalendarOverlap[] = []
  const timed = events.flatMap((meeting) => {
    const start = Date.parse(meeting.start)
    const end = Date.parse(meeting.end)
    if (meeting.all_day || !Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
      singles.push(meeting)
      return []
    }
    return [{ meeting, start, end }]
  }).sort((a, b) => a.start - b.start || a.end - b.end || a.meeting.id.localeCompare(b.meeting.id))

  let group: CalendarOverlap | undefined
  function save(current: CalendarOverlap) {
    if (current.meetings.length > 1) overlaps.push(current)
    else singles.push(current.meetings[0])
  }
  for (const { meeting, start, end } of timed) {
    if (group && start < group.end) {
      group.end = Math.max(group.end, end)
      group.sharedStart = start
      group.sharedEnd = Math.min(group.sharedEnd, end)
      group.meetings.push(meeting)
    } else {
      if (group) save(group)
      group = { id: 'overlap:' + meeting.id, start, end, sharedStart: start, sharedEnd: end, meetings: [meeting] }
    }
  }
  if (group) save(group)
  return { singles, overlaps }
}
