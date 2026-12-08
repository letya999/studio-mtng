import type { Transcript } from '../../../shared/contracts'

export function transcriptPlainText(content: Transcript, unknown: string, speakerWord: string, withSpeakers: boolean) {
  if (!withSpeakers) return content.segments.map((line) => line.text).join('\n\n')
  const speaker = (label: string) => {
    if (label === 'UNKNOWN') return unknown
    const match = /^SPEAKER_(\d+)$/.exec(label)
    return match ? speakerWord + ' ' + (Number(match[1]) + 1) : label
  }
  return content.segments.map((line) =>
    `[${line.timecode}] ${speaker(line.speaker)}: ${line.text}`).join('\n')
}
