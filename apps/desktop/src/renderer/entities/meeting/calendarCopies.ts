import type { Meeting } from '../../../shared/contracts'

export function calendarCopies(events: Meeting[]) {
  const copies = new Map<string, Meeting[]>()
  for (const event of events) {
    const key = event.occurrence ?? event.id
    const group = copies.get(key)
    if (group) group.push(event)
    else copies.set(key, [event])
  }
  return copies
}

export function preferredCalendarCopy(events: Meeting[]) {
  return [...events].sort((a, b) => b.attendees.length - a.attendees.length
    || (b.attendee_contacts?.length ?? 0) - (a.attendee_contacts?.length ?? 0)
    || Number(Boolean(b.organizer_copy)) - Number(Boolean(a.organizer_copy)))[0]
}
