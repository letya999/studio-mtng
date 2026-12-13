import type { Meta, StoryObj } from '@storybook/svelte-vite'
import type { Desktop } from '../../../shared/contracts'
import { wordsFor } from '../../../shared/i18n'
import { demo } from '../../shared/fixture'
import CalendarEventDialog from './CalendarEventDialog.svelte'

const meeting = { ...demo.events[0], title: 'Планирование релиза' }
const target = { ...demo.calendars[1], name: 'Личный календарь', plugin: 'demo.google', writable: true }
const savedMeeting = { ...meeting, account: target.account, calendar: target.id }
const account = { ...demo.accounts[1], calendar_plugin: target.plugin }
const plugin = { id: target.plugin, name: 'Google Calendar', origin: 'https://example.test',
  api: 1, version: '1.0.0', auth: 'google' as const, write: true }
const bridge = {
  call: async <T,>(method: string) => (method === 'authorize' ? 'https://example.test/authorize' : meeting) as T,
  onEvent: () => () => {},
  openLink: async () => {},
} satisfies Pick<Desktop, 'call' | 'onEvent' | 'openLink'>

const meta = {
  title: 'Organisms/Calendar event dialog',
  component: CalendarEventDialog,
  args: {
    action: 'copy', meeting, calendars: [target], accounts: [account], plugins: [plugin],
    events: [meeting], api: bridge, words: wordsFor('ru'), locale: 'ru', close: () => {}, saved: async () => {},
  },
} satisfies Meta<typeof CalendarEventDialog>
export default meta
type Story = StoryObj<typeof meta>

export const Copy: Story = {}
export const NeedsPermission: Story = { args: { calendars: [{ ...target, writable: false, can_authorize_write: true }] } }
export const Edit: Story = { args: { action: 'update', meeting: savedMeeting } }
export const Delete: Story = { args: { action: 'delete', meeting: savedMeeting } }
