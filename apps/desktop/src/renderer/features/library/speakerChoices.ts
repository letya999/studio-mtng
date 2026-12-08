import type { AttendeeContact, Person } from '../../../shared/contracts'

export type SpeakerChoice = { speaker_id: string } | { person_id: string } | { create_name: string }
  | { attendee_email: string } | { unnamed: true }
export type SpeakerOption = {
  key: string; name: string; emails: string[]; group: 'suggested' | 'meeting' | 'people' | 'voices'
  choice: SpeakerChoice
}

export function speakerChoices(people: Person[], contacts: AttendeeContact[], suggested?: string): SpeakerOption[] {
  const addresses = new Set(contacts.map(({ email }) => email.toLowerCase()))
  const linked = new Set(people.flatMap((person) => person.emails ?? []))
  return [
    ...people.map((person): SpeakerOption => ({
      key: person.id, name: person.name, emails: person.emails ?? [],
      group: person.name === suggested ? 'suggested' : person.emails?.some((email) => addresses.has(email)) ? 'meeting' : 'people',
      choice: { person_id: person.id },
    })),
    ...contacts.filter(({ email }) => !linked.has(email.toLowerCase())).map(({ name, email }): SpeakerOption => ({
      key: 'email:' + email, name, emails: [email], group: 'meeting', choice: { attendee_email: email },
    })),
  ]
}
