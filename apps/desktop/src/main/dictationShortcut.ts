const modifiers = new Map([
  ['ctrl', 'Ctrl'], ['control', 'Ctrl'], ['commandorcontrol', 'CommandOrControl'],
  ['alt', 'Alt'], ['shift', 'Shift'], ['super', 'Super'],
])
const functionKey = /^F(?:[6-9]|1[0-9]|2[0-4])$/i

export function dictationAccelerator(value: unknown, hold: boolean, platform: NodeJS.Platform) {
  if (typeof value !== 'string' || value.length > 60) return
  if (hold && (platform !== 'win32' || !functionKey.test(value))) return
  if (functionKey.test(value)) return value.toUpperCase()
  const parts = value.split('+')
  const base = parts.pop()?.trim() ?? ''
  if (!parts.length || !/^(?:[a-z0-9]|Space|F(?:[1-9]|1[0-9]|2[0-4]))$/i.test(base)) return
  const keys = parts.map((part) => modifiers.get(part.trim().toLowerCase()))
    .map((part) => platform !== 'darwin' && part === 'Ctrl' ? 'CommandOrControl' : part)
  if (keys.includes(undefined) || new Set(keys).size !== keys.length) return
  return [...keys.sort(), base.toLowerCase() === 'space' ? 'Space' : base.toUpperCase()].join('+')
}
