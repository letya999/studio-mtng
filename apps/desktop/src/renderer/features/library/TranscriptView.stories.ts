import type { Meta, StoryObj } from '@storybook/svelte-vite'
import { api, finished, job, meeting, snapshot, transcript } from '../../../../tests/desktopFixture'
import { messages } from '../../../shared/i18n'
import TranscriptView from './TranscriptView.svelte'

const recording = { ...job, title: 'Sync Fledge — планирование релиза и открытые вопросы по интеграции' }
const bridge = { ...api }
const storySnapshot = {
  ...snapshot,
  people: [{ id: 'maria', name: 'Мария Волкова', emails: ['maria@example.test'] }],
  events: [{
    ...meeting,
    description: 'Сверяем готовность релиза, обсуждаем риски интеграции и уточняем сроки проверки.',
    attendees: ['Алексей Морозов', 'Мария Волкова', 'Денис Ким', 'Елена Соколова'],
    attendee_contacts: [{ name: 'Мария Волкова', email: 'maria@example.test' }],
    organizer: 'Алексей Морозов',
  }],
  recording_tags: { [job.id]: ['Fledge', 'Weekly sync', 'Release'] },
  tag_colors: { Fledge: 'lilac' as const, 'Weekly sync': 'blue' as const, Release: 'sage' as const },
  summaries: { [job.id]: finished },
}
const noop = () => {}

const meta = {
  title: 'Organisms/Library recording',
  component: TranscriptView,
  args: {
    api: bridge,
    words: messages,
    locale: 'en',
    content: {
      ...transcript, job: recording, audio: true,
      segments: [
        { start: 0, end: 12, timecode: '00:00–00:12', speaker: 'SPEAKER_00', text: 'Давайте сверим статус по задачам.' },
        { start: 12, end: 26, timecode: '00:12–00:26', speaker: 'Мария Волкова', speaker_id: 'SPEAKER_01',
          person_id: 'maria', text: 'Основные изменения готовы. Тестирование завершим к среде.' },
        { start: 26, end: 43, timecode: '00:26–00:43', speaker: 'SPEAKER_00',
          text: 'Осталось обновить примеры и проверить интеграцию. '.repeat(15) },
      ],
      exports: [{ kind: 'transcript', destination: 'demo-drive', url: 'https://drive.google.com/', name: 'Sync Fledge.md' }],
    },
    snapshot: storySnapshot,
    notice: noop, settings: noop, updated: async () => {},
    retry: noop, showMeeting: noop, summarize: noop, removeTranscript: noop,
  },
} satisfies Meta<typeof TranscriptView>
export default meta
type Story = StoryObj<typeof meta>

export const MeetingDetails: Story = {}
export const Transcript: Story = { args: { materialFocus: 'transcript' } }
export const SpeakerGroups: Story = { args: { review: 1 } }
export const Summary: Story = { args: { materialFocus: 'summary' } }
export const Files: Story = {
  play: ({ canvasElement }) => {
    const tab = [...canvasElement.querySelectorAll<HTMLButtonElement>('[role="tab"]')]
      .find((button) => button.textContent?.trim() === messages.libraryFiles)
    tab?.click()
  },
}
