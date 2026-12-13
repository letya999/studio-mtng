import type { Meta, StoryObj } from '@storybook/svelte-vite'
import { wordsFor } from '../../../shared/i18n'
import MeetingSource from './MeetingSource.svelte'

const source = { calendar: 'Рабочий календарь', provider: 'Bitrix24 Calendar', account: 'name@example.test' }
const meta = {
  title: 'Molecules/Meeting calendar source',
  component: MeetingSource,
  args: { source, color: '#568d76', words: wordsFor('ru') },
} satisfies Meta<typeof MeetingSource>
export default meta
type Story = StoryObj<typeof meta>

export const CalendarDetails: Story = {}
export const Confirmation: Story = { args: { showAccount: true } }
