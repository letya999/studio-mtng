import { createReadStream } from 'node:fs'
import { stat } from 'node:fs/promises'
import { Readable } from 'node:stream'

export async function wavResponse(path: string, request: Request): Promise<Response> {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return new Response(null, { status: 405, headers: { Allow: 'GET, HEAD' } })
  }
  const { size } = await stat(path)
  const headers = new Headers({ 'Accept-Ranges': 'bytes', 'Content-Type': 'audio/wav',
    'Cache-Control': 'no-store' })
  const range = request.headers.get('Range')
  let start = 0
  let end = size - 1
  if (range) {
    const match = /^bytes=(\d*)-(\d*)$/.exec(range)
    if (match?.[1]) {
      start = Number(match[1])
      if (match[2]) end = Math.min(end, Number(match[2]))
    } else if (match?.[2]) {
      start = Math.max(0, size - Number(match[2]))
    }
    if (!match || (!match[1] && !match[2]) || start > end) {
      headers.set('Content-Range', `bytes */${size}`)
      return new Response(null, { status: 416, headers })
    }
    headers.set('Content-Range', `bytes ${start}-${end}/${size}`)
  }
  headers.set('Content-Length', String(end - start + 1))
  const body = request.method === 'HEAD' || size === 0 ? null
    : Readable.toWeb(createReadStream(path, { start, end })) as unknown as BodyInit
  return new Response(body, { status: range ? 206 : 200, headers })
}
