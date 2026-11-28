import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

async function openWindowsBrowser(url: string) {
  const browsers = [
    'Google/Chrome/Application/chrome.exe',
    'Microsoft/Edge/Application/msedge.exe',
    'Mozilla Firefox/firefox.exe',
  ]
  const directories = [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA]
  for (const browser of browsers) {
    for (const directory of new Set(directories)) {
      if (!directory) continue
      const executable = join(directory, browser)
      if (!existsSync(executable)) continue
      try {
        await new Promise<void>((resolve, reject) => {
          const child = spawn(executable, [url], { detached: true, stdio: 'ignore' })
          child.once('error', reject)
          child.once('spawn', () => { child.unref(); resolve() })
        })
        return
      } catch {
        // Try the next installed browser if Windows refuses to start this one.
      }
    }
  }
  throw new Error('Windows could not open the link. Select an installed browser in Default apps and try again.')
}

export async function openLink(
  link: string,
  openExternal: (url: string) => Promise<void>,
  fallback = process.platform === 'win32' ? openWindowsBrowser : undefined,
) {
  const url = new URL(link)
  if (url.protocol !== 'https:' || url.username || url.password) throw new Error('Invalid link')
  try {
    await openExternal(url.href)
  } catch (error) {
    if (!fallback) throw error
    await fallback(url.href)
  }
}
