import { randomBytes, timingSafeEqual } from 'node:crypto'
import { rmSync } from 'node:fs'
import { mkdir, rename, rm, writeFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { join } from 'node:path'

const allowed = new Set([
  'recordStart', 'recordingStatus', 'submitTranscription', 'submitTranscriptionBatch', 'batchStatus', 'tasks',
  'summaryOptions', 'summarize', 'getSummary', 'setSummary', 'materials',
])

export async function startMcpControl(
  data: string, run: (method: string, args: Record<string, unknown>) => Promise<unknown>,
) {
  const token = randomBytes(32).toString('hex')
  const expected = Buffer.from(`Bearer ${token}`)
  const endpoint = join(data, '.mcp-control.json')
  const temporary = endpoint + '.' + process.pid
  const server = createServer({ headersTimeout: 5000, requestTimeout: 10000 }, async (req, res) => {
    function reply(status: number, body: unknown) {
      if (res.destroyed) return
      res.writeHead(status, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify(body))
    }
    const authorization = Buffer.from(req.headers.authorization ?? '')
    if (authorization.length !== expected.length || !timingSafeEqual(authorization, expected)) {
      reply(401, { error: 'Unauthorized desktop command' })
      return
    }
    const method = req.url?.slice(1)
    if (req.method !== 'POST' || !method || !allowed.has(method) ||
        req.headers['content-type'] !== 'application/json') {
      reply(400, { error: 'Invalid desktop command' })
      return
    }
    try {
      const chunks: Buffer[] = []
      let size = 0
      for await (const chunk of req) {
        size += chunk.length
        if (size > 65_536) { reply(413, { error: 'Desktop request is too large' }); return }
        chunks.push(chunk)
      }
      const args = JSON.parse(Buffer.concat(chunks).toString('utf8'))
      if (!args || typeof args !== 'object' || Array.isArray(args)) throw new Error('Invalid command fields')
      reply(200, { result: await run(method, args) })
    } catch (error) {
      reply(400, { error: (error as Error).message })
    }
  })
  try {
    await new Promise<void>((resolve, reject) => {
      server.once('error', reject)
      server.listen(0, '127.0.0.1', resolve)
    })
    const address = server.address()
    if (!address || typeof address === 'string') throw new Error('No local command port')
    await mkdir(data, { recursive: true })
    await writeFile(temporary, JSON.stringify({ port: address.port, token }), { mode: 0o600, flag: 'wx' })
    await rename(temporary, endpoint)
  } catch (error) {
    server.close()
    await rm(temporary, { force: true })
    throw error
  }
  return () => {
    server.close()
    try { rmSync(endpoint, { force: true }) } catch { /* The port is closed even if cleanup fails. */ }
  }
}
