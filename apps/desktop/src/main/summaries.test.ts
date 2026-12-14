import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { basename, dirname, extname, join } from 'node:path'
import type { SummaryAgent } from '../shared/contracts'
import type { Engine } from './engine'
import { discoverHarnesses, HarnessPlugins, parseHarness } from './harnessPlugins'
import { cliArguments, cliFailure, completionUrl, SummaryCommands } from './summaries'

const supplied = (id: string) => parseHarness(readFileSync(new URL(`../../../../plugins/harness/${id}/manifest.json`, import.meta.url)))

test('summary commands build bounded CLI arguments and normalize safe API endpoints', () => {
  const files = {
    input: 'C:/local path/task.txt', output: 'C:/local path/summary.md',
    transcript: 'C:/local path/input.md', prompt: 'Use Markdown',
  }
  const codex: SummaryAgent = { id: 'cli:codex', name: 'Codex', kind: 'cli', adapter: 'codex', model: 'model', reasoning: 'high' }
  expect(cliArguments({ ...codex, args: ['--label', 'with spaces'] }, files, '', supplied('codex')).slice(-7))
    .toEqual(['--model', 'model', '-c', 'model_reasoning_effort="high"', '--label', 'with spaces', '-'])
  expect(cliArguments({ ...codex, adapter: 'devin' }, files, '', supplied('devin'))).toEqual([
    '--process-model', 'in-process', '--permission-mode', 'auto', '--respect-workspace-trust', 'false',
    '--verbosity', '0', '--model', 'model', '--prompt-file', files.input, '-p',
  ])
  expect(cliArguments({ ...codex, adapter: 'custom', args: ['--output={summary}', '{transcript}'] }, files, '', supplied('custom')))
    .toEqual(['--output=C:/local path/summary.md', 'C:/local path/input.md'])
  expect(completionUrl('http://127.0.0.1:8000')).toBe('http://127.0.0.1:8000/v1/chat/completions')
  expect(completionUrl('https://example.test/api/v2/')).toBe('https://example.test/api/v2/chat/completions')
  expect(() => completionUrl('http://example.test')).toThrow()
  expect(() => completionUrl('https://secret@example.test')).toThrow()
})

test('Devin errors are actionable without leaking its raw output', () => {
  const plugin = supplied('devin')
  expect(cliFailure(plugin, 1, 'Unknown model confidential-model')).toBe(
    'Devin CLI rejected the model. Check the model in Harnesses or use the default.')
  expect(cliFailure(plugin, 1, 'Not logged in, account@example.test')).toBe(
    'Devin CLI needs you to sign in. Run devin auth login, then retry.')
  expect(cliFailure(plugin, 12, 'private transcript')).toBe(
    'Devin CLI failed (exit 12). Check its login and parameters in Harnesses.')
  expect(cliFailure(plugin, 0, '')).toBe('Devin CLI returned no Markdown.')
})

test('an external harness is detected, receives the real task, and produces a summary', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'studio-harness-'))
  const before = process.env.STUDIO_TEST_UNRELATED_SECRET
  process.env.STUDIO_TEST_UNRELATED_SECRET = 'unrelated fixture credential'
  try {
    const transcript = join(dir, 'input.md')
    const executable = basename(process.execPath, extname(process.execPath))
    const manifest = {
      api: 1, id: 'fixture-cli', name: 'Fixture CLI', kind: 'cli', version: '1.0.0',
      detect: { executable, directories: [] }, stdin: true, output: 'file-or-text',
      modelArgs: ['--model={model}'], args: ['-e',
        'if (Bun.env.STUDIO_TEST_UNRELATED_SECRET) process.exit(22); const text=await Bun.stdin.text(); await Bun.write(process.argv.at(-2), text.trimEnd()+String.fromCharCode(10)+process.argv.at(-1))',
        '--', '{summary}', '{model_args}'],
    }
    await writeFile(transcript, '# Unique transcript')
    const registry = new HarnessPlugins(join(dir, 'installed'))
    expect(await registry.preview(manifest)).toMatchObject({ id: 'fixture-cli', executable })
    await registry.install(manifest)
    const candidates = await discoverHarnesses((await registry.list()).values(), dirname(process.execPath))
    const detected = candidates.find(({ id }) => id === 'cli:fixture-cli')!
    expect(detected.executable).toBe(process.execPath)
    const saved = { ...detected, model: 'fixture-model' }
    const finished: Record<string, unknown>[] = []
    const engine = { call: async (method: string, fields: Record<string, unknown>) => {
      if (method === 'summarySettings') return { agents: [saved], default_agent: saved.id, prompts: [], default_prompt: '' }
      if (method === 'prepareSummary') {
        return { id: 'job', transcript, token: 'token', prompt: 'Unique instructions', summary: { status: 'running' } }
      }
      if (method === 'finishSummary') { finished.push(fields); return { status: 'ready' } }
      throw new Error('Unexpected command ' + method)
    } } as unknown as Engine
    const service = new SummaryCommands(engine, { encrypt: async () => '', decrypt: async () => '' }, registry)
    expect((await service.summarize({ id: 'job' }, true)).status).toBe('ready')
    expect(finished).toEqual([{ id: 'job', token: 'token', error: '',
      markdown: expect.stringContaining('Unique instructions\n\n<transcript>\n# Unique transcript\n</transcript>\n--model=fixture-model'),
    }])
    await registry.remove(manifest.id)
    expect((await service.settings()).agents.find(({ id }) => id === saved.id)?.harnessMissing).toBe(true)
    await expect(service.summarize({ id: 'job' }, true)).rejects.toThrow('Install the harness plugin')
    await expect(service.auto('job')).resolves.toBeUndefined()
    expect(finished).toHaveLength(1)
    await registry.install(manifest)
    expect((await service.settings()).agents.find(({ id }) => id === saved.id))
      .toMatchObject({ executable: saved.executable, model: 'fixture-model', harnessMissing: false })
  } finally {
    if (before === undefined) delete process.env.STUDIO_TEST_UNRELATED_SECRET
    else process.env.STUDIO_TEST_UNRELATED_SECRET = before
    await rm(dir, { recursive: true, force: true })
  }
})

test('existing profiles import the supplied packages once and retain legacy overrides', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'studio-harness-override-'))
  try {
    const installed = join(dir, 'installed')
    const catalog = join(dir, 'catalog')
    await mkdir(installed)
    await mkdir(catalog)
    const base = supplied('codex')
    const devin = supplied('devin')
    for (const manifest of [base, devin]) await writeFile(join(catalog, manifest.id + '.stplug'), 'fixture package')
    const inspect = async (file: string) => basename(file) === 'codex.stplug' ? base : devin
    const cleanProfile = new HarnessPlugins(join(dir, 'fresh'), catalog, inspect)
    expect([...(await cleanProfile.list()).keys()]).toEqual([])
    expect([...(await cleanProfile.packaged()).keys()]).toEqual(['codex', 'devin'])
    await writeFile(join(installed, 'codex.studioharness'), JSON.stringify({ ...base, version: '1.0.1' }))
    const registry = new HarnessPlugins(installed, catalog, inspect, true)
    expect((await registry.list()).get('devin')).toEqual(devin)
    const override = { ...base, version: '1.2.0' }
    const preview = await registry.preview(override)
    expect(preview.update.previous).toBe('1.0.1')
    expect(preview.update.additions).toEqual([])
    const changed = { ...override, args: ['--fixture'] }
    const review = (await registry.preview(changed)).update
    expect(review.additions).toEqual([{ kind: 'command', value: 'codex' }])
    await expect(registry.install(changed, false, review)).rejects.toThrow('confirm the plugin’s new access')
    expect((await registry.list()).get('codex')?.version).toBe('1.0.1')
    await registry.install(override)
    expect((await registry.list()).get('codex')?.version).toBe('1.2.0')
    await registry.remove('codex')
    const reopened = new HarnessPlugins(installed, catalog, inspect, true)
    expect((await reopened.list()).has('codex')).toBe(false)
    expect(await reopened.packagePath('codex')).toBe(join(catalog, 'codex.stplug'))
    await reopened.install(base)
    expect((await reopened.list()).get('codex')).toEqual(base)
  } finally { await rm(dir, { recursive: true, force: true }) }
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
      if (method === 'finishSummary') { calls.push(fields); return { status: fields.error ? 'failed' : 'ready' } }
      throw new Error('Unexpected command')
    } } as unknown as Engine
    const registry = new HarnessPlugins(join(dir, 'installed'))
    await registry.install(supplied('openai-compatible'))
    const manager = new SummaryCommands(engine, {
      encrypt: async () => 'test-cipher',
      decrypt: async (cipher) => cipher === 'test-cipher' ? 'test-value' : '',
    }, registry)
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
