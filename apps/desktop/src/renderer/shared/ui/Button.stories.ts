import type { Meta, StoryObj } from '@storybook/svelte-vite'
import StoryButton from './StoryButton.svelte'

const meta = {
  title: 'Atoms/Button',
  component: StoryButton,
  args: { label: 'Start recording', tone: 'primary' },
} satisfies Meta<typeof StoryButton>
export default meta
type Story = StoryObj<typeof meta>
export const Primary: Story = {}
export const Recording: Story = { args: { tone: 'record', label: 'Stop recording' } }
export const Unavailable: Story = { args: { disabled: true } }
