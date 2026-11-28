import { expect, mock, test } from 'bun:test'
import { openLink } from './openLink'

test('falls back to another browser when Windows cannot open an OAuth URL', async () => {
  const url = 'https://accounts.google.com/o/oauth2/v2/auth?state=example&scope=email'
  const system = mock(async () => { throw new Error('Application not found (0x800401F5)') })
  const fallback = mock(async () => {})

  await openLink(url, system, fallback)

  expect(system).toHaveBeenCalledWith(url)
  expect(fallback).toHaveBeenCalledWith(url)
})

test('keeps invalid links out of both launchers and prefers a working default browser', async () => {
  const system = mock(async () => {})
  const fallback = mock(async () => {})

  await expect(openLink('file:///C:/example', system, fallback)).rejects.toThrow('Invalid link')
  await expect(openLink('https://user:pass@example.test', system, fallback)).rejects.toThrow('Invalid link')
  expect(system).not.toHaveBeenCalled()
  await openLink('https://example.test/', system, fallback)
  expect(system).toHaveBeenCalledTimes(1)
  expect(fallback).not.toHaveBeenCalled()
})
