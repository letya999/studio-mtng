export function clockText(seconds: number) {
  const total = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor(total / 60) % 60
  const short = [minutes, total % 60].map((value) => String(value).padStart(2, '0')).join(':')
  return hours ? hours + ':' + short : short
}
