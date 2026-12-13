import type { Meta, StoryObj } from '@storybook/svelte-vite'
import type { Desktop, Job } from '../../../shared/contracts'
import { wordsFor } from '../../../shared/i18n'
import { demo } from '../../shared/fixture'
import MeetingDetails from './MeetingDetails.svelte'

const meeting = {
  ...demo.events[0], title: 'Синхронизация команд', calendar_name: 'Рабочий календарь',
  description: 'Сверяем прогресс по процессу разработки и распределяем ответственность за следующие шаги. ' +
    'Обсуждаем риски релиза, фиксируем решения, согласовываем сроки и ответственных за открытые вопросы. ' +
    'В конце сверяем следующий контрольный срок, чтобы у каждой команды был план действий.',
  attendees: ['Алексей Морозов', 'Мария Волкова', 'Денис Ким', 'Елена Соколова', 'Никита Орлов'],
  meeting_url: 'https://telemost.yandex.ru/j/123456789', url: 'https://calendar.google.com/calendar/event?eid=demo',
}
const recording: Job = {
  id: 'release-story', title: 'Запись встречи', description: '', attendees: [], source: '/demo/call.webm',
  started: meeting.start, ended: meeting.end, origin: 'file', state: 'ready', stage: null,
  progress: 1, audio_duration: 2520, audio_processed: 2520, error: null, event_key: meeting.id,
  meeting_url: '', model: null, diarize: 1, speaker_count: null, track: null,
  result: '/demo/call.md', names: {}, overrides: {},
}
const bridge = {
  call: async <T,>() => null as T,
  openLink: async () => {},
  choose: async () => null,
  openMeetingFile: async () => {},
} satisfies Pick<Desktop, 'call' | 'choose' | 'openLink' | 'openMeetingFile'>
const noop = () => {}

const meta = {
  title: 'Organisms/Meeting details',
  component: MeetingDetails,
  args: {
    meeting, calendar: meeting.calendar_name, provider: 'Google Calendar', account: 'work@example.test',
    sourceColor: '#568d76', words: wordsFor('ru'), locale: 'ru', zone: 'local',
    alternate: 'side', api: bridge, tags: [], switchView: noop, close: noop,
    saveTags: async () => {}, importRecording: async () => {}, recordMeeting: async () => {},
    openRecording: noop, transcribe: noop, summarize: noop,
  },
} satisfies Meta<typeof MeetingDetails>
export default meta
type Story = StoryObj<typeof meta>

export const Ready: Story = {
  args: {
    recordings: [recording],
    summaries: { [recording.id]: {
      id: recording.id, status: 'ready', path: '/demo/summary.md', available: true, updated_at: meeting.end,
    } },
  },
}

export const Empty: Story = {
  args: {
    meeting: { ...meeting, title: 'Планирование релиза', description: '', attendees: [],
      meeting_url: 'https://teams.microsoft.com/l/meetup-join/demo', url: 'https://outlook.office.com/calendar/item/demo' },
    calendar: 'Календарь команды',
    provider: 'Bitrix24 Calendar',
  },
}

export const Processing: Story = {
  args: { recordings: [{ ...recording, state: 'running', progress: 0.42, result: null }] },
}

export const CalendarActions: Story = {
  args: { meeting: { ...meeting, attendees: [] }, editEvent: noop, deleteEvent: noop },
}
