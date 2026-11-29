import type { Words } from './i18n'
import type { Harness } from './contracts'

const names = {
  'gpt-5.4': 'GPT-5.4',
  'gpt-5.3-codex': 'GPT-5.3 Codex',
  'gpt-5.2': 'GPT-5.2',
  'gpt-5.1': 'GPT-5.1',
  'claude-opus-4-6': 'Claude Opus 4.6',
  'claude-sonnet-4-6': 'Claude Sonnet 4.6',
  'claude-haiku-4-5': 'Claude Haiku 4.5',
} as const

const devinNames = {
  ...names,
  'claude-opus-4.6': names['claude-opus-4-6'],
  'claude-sonnet-4.6': names['claude-sonnet-4-6'],
  'claude-haiku-4.5': names['claude-haiku-4-5'],
  opus: 'Claude Opus', sonnet: 'Claude Sonnet', codex: 'OpenAI Codex', gemini: 'Gemini',
} as const

export function modelOptions(adapter?: Harness): Record<string, string> {
  return adapter === 'devin' ? devinNames : names
}

export function modelLabel(value: string, adapter?: Harness) {
  const options = modelOptions(adapter)
  return Object.hasOwn(options, value) ? options[value] : value
}

export function modelValue(name: string, original = '', adapter?: Harness) {
  const next = name.trim()
  if (next === modelLabel(original, adapter)) return original
  return Object.entries(modelOptions(adapter)).findLast(([, label]) => label.toLowerCase() === next.toLowerCase())?.[0] ?? next
}

export function reasoningOptions(words: Words): Record<string, string> {
  return {
    '': words.agentReasoningDefault, auto: words.reasoningAuto, off: words.reasoningOff,
    minimal: words.reasoningMinimal, low: words.reasoningLow, medium: words.reasoningMedium,
    high: words.reasoningHigh, xhigh: words.reasoningExtraHigh, max: words.reasoningMax,
  }
}

export function reasoningLabel(value: string, words: Words) {
  const options = reasoningOptions(words)
  return Object.hasOwn(options, value) ? options[value] : value
}
