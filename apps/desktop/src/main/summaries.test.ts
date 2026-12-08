import { expect, test } from 'bun:test'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { SummaryAgent } from '../shared/contracts'
import type { Engine } from './engine'
import { cliArguments, completionUrl, devinFailure, SummaryCommands } from './summaries'

test('summary commands build bounded CLI arguments and normalize safe API endpoints', () => {
  const files = {
    input: 'C:/local path/task.txt', output: 'C:/local path/summary.md',
    transcript: 'C:/local path/input.md', prompt: 'Use Markdown',
  }
  const codex: SummaryAgent = { id: 'cli:codex', name: 'Codex', kind: 'cli', adapter: 'codex', model: 'model', reasoning: 'high' }
  expect(cliArguments(codex, files, '')).toContain('model_reasoning_effort="high"')
  expect(cliArguments({ ...codex, adapter: 'devin' }, files, '')).toEqual([
    '--process-model', 'in-process', '--permission-mode', 'auto', '--respect-workspace-trust', 'false',
    '--verbosity', '0', '--model', 'model', '--prompt-file', files.input, '-p',
  ])
  expect(cliArguments({ ...codex, adapter: 'custom', args: ['--output={summary}', '{transcript}'] }, files, ''))
    .toEqual(['--output=C:/local path/summary.md', 'C:/local path/input.md'])
  expect(completionUrl('http://127.0.0.1:8000')).toBe('http://127.0.0.1:8000/v1/chat/completions')
  expect(completionUrl('https://example.test/api/v2/')).toBe('https://example.test/api/v2/chat/completions')
  expect(() => completionUrl('http://example.test')).toThrow()
  expect(() => completionUrl('https://secret@example.test')).toThrow()
})

test('Devin errors are actionable without leaking its raw output', () => {
  expect(devinFailure(1, 'Unknown model confidential-model')).toContain('Check the model')
  expect(devinFailure(1, 'Not logged in, account@example.test')).toContain('devin auth login')
  expect(devinFailure(12, 'private transcript')).not.toContain('private transcript')
  expect(devinFailure(0, '')).toBe('Devin CLI returned no Markdown.')
})

test('an OpenAI-compatible agent only sends the decrypted key to its configured API', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'studio-summary-api-'))
  const transcript = join(dir, 'input.md')
  await writeFile(transcript, 'Test transcript')
  const received: unknown[] = []
  const server = Bun.serve({
    port: 0, hostname: '127.0.0.1',
    fetch: async (request) => {
      received.push(request.headers.get('authorization'), await request.json())
      return Response.json({ choices: [{ message: { content: '## Test summary' } }] })
    },
  })
  try {
    const settings = {
      agents: [{ id: 'mock-api', kind: 'api', name: 'Mock', base_url: new URL('/v1', server.url).href, model: 'test', reasoning: 'low' }],
      default_agent: 'mock-api', prompts: [], default_prompt: '',
    }
    const calls: Record<string, unknown>[] = []
    const engine = { call: async (method: string, fields: Record<string, unknown>) => {
      if (method === 'summarySettings') return settings
      if (method === 'prepareSummary') return { id: 'job', transcript, token: 'token', prompt: 'Custom prompt', summary: { status: 'running' } }
      if (method === 'summaryAgentSecret') return 'test-cipher'
      if (method === 'finishSummary') { calls.push(fields); return { status: 'ready' } }
      throw new Error('Unexpected command')
    } } as unknown as Engine
    const manager = new SummaryCommands(engine, {
      encrypt: async () => 'test-cipher',
      decrypt: async (cipher) => cipher === 'test-cipher' ? 'test-value' : '',
    })
    expect((await manager.summarize({ id: 'job' }, true)).status).toBe('ready')
    expect(received).toEqual(['Bearer test-value', {
      model: 'test', reasoning_effort: 'low', messages: [
        { role: 'system', content: expect.stringContaining('Custom prompt') },
        { role: 'user', content: 'Test transcript' },
      ],
    }])
    expect(calls).toEqual([{ id: 'job', token: 'token', markdown: '## Test summary', error: '' }])
  } finally {
    await server.stop(true)
    await rm(dir, { recursive: true, force: true })
  }
})
