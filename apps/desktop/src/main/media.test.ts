import { expect, test } from 'bun:test'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { wavResponse } from './media'

test('WAV responses support resumable and suffix seeks', async () => {
  const directory = mkdtempSync(join(tmpdir(), 'studio-media-'))
  try {
    const file = join(directory, 'audio.wav')
    writeFileSync(file, '0123456789')
    const request = (range: string) => new Request('https://localhost/audio', { headers: { Range: range } })
    const part = await wavResponse(file, request('bytes=4-6'))
    expect(part.status).toBe(206)
    expect(part.headers.get('Content-Range')).toBe('bytes 4-6/10')
    expect(part.headers.get('Accept-Ranges')).toBe('bytes')
    expect(await part.text()).toBe('456')
    expect(await (await wavResponse(file, request('bytes=-2'))).text()).toBe('89')
    expect(await (await wavResponse(file, request('bytes=7-'))).text()).toBe('789')
    const invalid = await wavResponse(file, request('bytes=12-'))
    expect(invalid.status).toBe(416)
    expect(invalid.headers.get('Content-Range')).toBe('bytes */10')
  } finally { rmSync(directory, { recursive: true, force: true }) }
})
