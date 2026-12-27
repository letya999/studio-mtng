import { expect, test } from 'bun:test'
import { PhraseBuffer } from './phraseBuffer'

test('the microphone test retains quiet audio, pauses and the last partial frame', () => {
  const buffer = new PhraseBuffer()
  expect(buffer.push(Float32Array.of(-0.002, 0.001))).toBeCloseTo(0.002)
  buffer.push(new Float32Array(16000))
  buffer.push(Float32Array.of(0.003))
  const sample = buffer.finish()!
  expect(sample.length).toBe(16003)
  expect(buffer.quiet).toBe(true)
  expect(sample[0]).toBeCloseTo(-0.04)
  expect(sample[1]).toBeCloseTo(0.02)
  expect(sample[16001]).toBe(0)
  expect(sample.at(-1)).toBeCloseTo(0.06)
})

test('normal microphone levels are preserved', () => {
  const buffer = new PhraseBuffer()
  const pcm = Float32Array.of(0.15, -0.3, 0.7)
  buffer.push(pcm)
  expect(buffer.quiet).toBe(false)
  expect(buffer.finish()).toEqual(pcm)
})

test('silent input is not offered for transcription', () => {
  const buffer = new PhraseBuffer()
  buffer.push(new Float32Array(320))
  expect(buffer.finish()).toBeUndefined()
})
