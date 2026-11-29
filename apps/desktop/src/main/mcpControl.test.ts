import { expect, test } from 'bun:test'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { startMcpControl } from './mcpControl'

test('local MCP control rejects unknown or unauthorized commands and forwards approved fields', async () => {
  const data = await mkdtemp(join(tmpdir(), 'studio-control-'))
  const calls: unknown[] = []
  const close = await startMcpControl(data, async (method, fields) => {
    calls.push([method, fields])
    return { id: 'queued' }
  })
  try {
    const { port, token } = JSON.parse(await readFile(join(data, '.mcp-control.json'), 'utf8'))
    const url = `http://127.0.0.1:${port}`
    const submit = { media: 'recording.wav', metadata: { title: 'Review', diarize: false } }
    const post = (method: string, credential: string) => fetch(`${url}/${method}`, {
      method: 'POST', body: JSON.stringify(submit),
      headers: { Authorization: `Bearer ${credential}`, 'Content-Type': 'application/json' },
    })
    expect((await post('submitTranscription', 'wrong')).status).toBe(401)
    expect((await post('removeTranscript', token)).status).toBe(400)
    expect((await post('saveSummaryAgent', token)).status).toBe(400)
    expect((await post('summaryAgentSecret', token)).status).toBe(400)
    const response = await post('submitTranscription', token)
    expect(await response.json()).toEqual({ result: { id: 'queued' } })
    expect((await post('summarize', token)).status).toBe(200)
    expect((await post('materials', token)).status).toBe(200)
    expect(calls).toEqual([
      ['submitTranscription', submit], ['summarize', submit], ['materials', submit],
    ])
  } finally {
    close()
    await rm(data, { recursive: true, force: true })
  }
})
