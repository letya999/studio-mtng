import { expect, test } from 'bun:test'
import { messages, wordsFor } from './i18n'

test('every built-in label is populated in English', () => {
  for (const label of Object.values(messages)) {
    expect(label.trim()).not.toBe('')
    expect(label).not.toMatch(/\p{Script=Cyrillic}/u)
  }
})

test('Russian supplies the entire interface catalog', () => {
  const translated = wordsFor('ru')
  expect(Object.keys(translated).sort()).toEqual(Object.keys(messages).sort())
  expect(Object.values(translated).every((value) => value.trim())).toBe(true)
  expect(translated.startRecording).toBe('Начать запись')
  expect(wordsFor('en')).toBe(messages)
})
