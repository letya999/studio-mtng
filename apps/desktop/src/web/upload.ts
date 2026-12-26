type Reply = { offset: number; original?: string }
const chunkSize = 4 * 1024 ** 2

export async function uploadFile(id: string, file: Blob, post: (route: string, body: Blob | '') => Promise<Reply>,
  progress: (percent: number) => void) {
  if (!file.size) throw new Error('Empty recording')
  const route = (offset: number) => `upload/${id}/${offset}/${file.size}`
  let reply = await post(route(0), '')
  if (!Number.isSafeInteger(reply.offset) || reply.offset < 0 || reply.offset > file.size) {
    throw new Error('Invalid upload offset')
  }
  while (reply.offset < file.size) {
    if (reply.original !== undefined) throw new Error('Incomplete recording')
    const end = Math.min(reply.offset + chunkSize, file.size)
    reply = await post(route(reply.offset), file.slice(reply.offset, end))
    if (reply.offset !== end) throw new Error('Invalid upload offset')
    progress(Math.round(end / file.size * 100))
  }
  if (typeof reply.original !== 'string' || !/^[a-f0-9]{64}$/.test(reply.original)) {
    throw new Error('Missing recording identifier')
  }
  return reply.original
}
