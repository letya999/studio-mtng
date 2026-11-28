import { extname, resolve } from 'node:path'

export const mediaExtensions = ['mp4', 'mkv', 'webm', 'mp3', 'wav', 'vav', 'm4a', 'mov', 'flac', 'aac', 'ogg']

export function launchMedia(args: string[], directory: string) {
  const requested = args.indexOf('--transcribe')
  const path = requested >= 0 ? args[requested + 1] : args.length === 1 ? args[0] : undefined
  if (!path || !mediaExtensions.includes(extname(path).slice(1).toLowerCase())) return undefined
  return resolve(directory, path)
}
