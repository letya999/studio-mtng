import type { Transcript } from '../../../shared/contracts'

export function transcriptPlainText(content: Transcript, unknown: string, speakerWord: string) {
  const speaker = (label: string, index: number) => {
    if (content.job.overrides[index]) return content.job.overrides[index]
    if (content.job.names[label]) return content.job.names[label]
    if (label === 'UNKNOWN') return unknown
    const match = /^SPEAKER_(\d+)$/.exec(label)
    return match ? speakerWord + ' ' + (Number(match[1]) + 1) : label
  }
  return content.segments.map((line, index) =>
    `[${line.timecode}] ${speaker(line.speaker, index)}: ${line.text}`).join('\n')
}
