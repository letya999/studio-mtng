import type { Meta, StoryObj } from '@storybook/svelte-vite'
import StoryCalendar from './StoryCalendar.svelte'

const meta = {
  title: 'Organisms/Calendar',
  component: StoryCalendar,
  args: { locale: 'en', theme: 'light', empty: false },
} satisfies Meta<typeof StoryCalendar>
export default meta
type Story = StoryObj<typeof meta>
export const FourAccounts: Story = {}
export const Dark: Story = { args: { theme: 'dark' } }
export const Empty: Story = { args: { empty: true } }
