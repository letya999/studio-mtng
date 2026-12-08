export function tagName(value: string) {
  return value.trim().replace(/\s+/gu, ' ')
}

export function tagKey(value: string) {
  return tagName(value).normalize('NFC').toLowerCase()
}

export function distinctTags(values: string[]) {
  const tags = new Map<string, string>()
  for (const value of values) {
    const key = tagKey(value)
    if (key && !tags.has(key)) tags.set(key, value)
  }
  return [...tags.values()]
}
