import { expect, test } from 'bun:test'
import { PhraseBuffer } from './phraseBuffer'

const pcmFrame = 320

function frame(value: number, count = pcmFrame) {
  return new Float32Array(count).fill(value)
}

test('keeps only the last 400 ms before a phrase and includes the whole 400 ms tail in order', () => {
  const buffer = new PhraseBuffer()
  buffer.push(frame(0.003))
  for (let index = 0; index < 20; index++) expect(buffer.push(frame(0.004))).toBeUndefined()
  expect(buffer.push(frame(0.25))).toBeUndefined()
  for (let index = 0; index < 19; index++) expect(buffer.push(frame(0.005))).toBeUndefined()
  const phrase = buffer.push(frame(0.006))!

  expect(phrase.length).toBe(41 * pcmFrame)
  expect(phrase.slice(0, 20 * pcmFrame)).toEqual(frame(0.004, 20 * pcmFrame))
  expect(phrase.slice(20 * pcmFrame, 21 * pcmFrame)).toEqual(frame(0.25))
  expect(phrase.slice(21 * pcmFrame, 40 * pcmFrame)).toEqual(frame(0.005, 19 * pcmFrame))
  expect(phrase.slice(40 * pcmFrame)).toEqual(frame(0.006))
  expect(buffer.finish()).toBeUndefined()
})

test('stop drains the last short PCM block and leaves a quiet run without a phrase', () => {
  const buffer = new PhraseBuffer()
  buffer.push(frame(0.003))
  expect(buffer.finish()).toBeUndefined()

  buffer.push(frame(0.2))
  buffer.push(frame(0.004, 17))
  expect(buffer.finish()).toEqual(Float32Array.of(...frame(0.2), ...frame(0.004, 17)))
})
