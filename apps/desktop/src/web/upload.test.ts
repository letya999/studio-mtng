import { expect, test } from 'bun:test'
import { uploadFile } from './upload'

const original = 'a'.repeat(64)
const file = new Blob(['abcdef'])

test('resumes from the confirmed byte and sends only the remaining chunks', async () => {
  const calls: string[] = []
  const data = new Blob([new Uint8Array(4 * 1024 ** 2), 'end'])
  const result = await uploadFile('id', data, async (path, body) => {
    calls.push(path)
    if (body === '') return { offset: 1 }
    if (calls.length === 2) return { offset: 1 + body.size }
    expect(await body.text()).toBe('nd')
    return { offset: data.size, original }
  }, () => {})
  expect(result).toBe(original)
  expect(calls).toEqual(['upload/id/0/4194307', 'upload/id/1/4194307', 'upload/id/4194305/4194307'])
})

test('rejects inconsistent acknowledgements instead of registering a partial upload', async () => {
  for (const reply of [{ offset: -1 }, { offset: 0.5 }, { offset: 7 }, { offset: 1, original },
    { offset: 6 }, { offset: 6, original: 'invalid' }]) {
    await expect(uploadFile('id', file, async () => reply, () => {})).rejects.toThrow()
  }
  await expect(uploadFile('id', file, async () => ({ offset: 0 }), () => {})).rejects.toThrow()
})
