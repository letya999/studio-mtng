import type { Words } from './i18n'

const names = {
  'gpt-5.4': 'GPT-5.4',
  'gpt-5.3-codex': 'GPT-5.3 Codex',
  'gpt-5.2': 'GPT-5.2',
  'gpt-5.1': 'GPT-5.1',
  'claude-opus-4-6': 'Claude Opus 4.6',
  'claude-sonnet-4-6': 'Claude Sonnet 4.6',
  'claude-haiku-4-5': 'Claude Haiku 4.5',
} as const

export function modelLabel(value: string, options: Record<string, string> = {}) {
  if (Object.hasOwn(options, value)) return options[value]
  return Object.hasOwn(names, value) ? names[value as keyof typeof names] : value
}

export function modelValue(name: string, original = '', options: Record<string, string> = {}) {
  const next = name.trim()
  if (next === modelLabel(original, options)) return original
  return Object.entries(options).find(([, label]) => label.toLowerCase() === next.toLowerCase())?.[0] ?? next
}

export function reasoningOptions(words: Words, levels?: string[]): Record<string, string> {
  const options: Record<string, string> = {
    '': words.agentReasoningDefault, auto: words.reasoningAuto, off: words.reasoningOff,
    minimal: words.reasoningMinimal, low: words.reasoningLow, medium: words.reasoningMedium,
    high: words.reasoningHigh, xhigh: words.reasoningExtraHigh, max: words.reasoningMax,
  }
  if (!levels?.length) return options
  return Object.fromEntries(['', ...levels].map((value) =>
    [value, Object.hasOwn(options, value) ? options[value] : value]))
}

export function reasoningLabel(value: string, words: Words) {
  const options = reasoningOptions(words)
  return Object.hasOwn(options, value) ? options[value] : value
}
