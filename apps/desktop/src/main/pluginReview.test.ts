import { expect, test } from 'bun:test'
import { reviewWasm } from '../shared/pluginReview'

function guestImport(namespace: string, name: string) {
  const asName = (value: string) => [value.length, ...Buffer.from(value)]
  const imports = [1, ...asName(namespace), ...asName(name), 0, 0]
  // Export the imported function without ever instantiating the module.
  const exports = [1, ...asName('dispatch'), 0, 0]
  return Buffer.from([
    0, 97, 115, 109, 1, 0, 0, 0,
    1, 4, 1, 96, 0, 0,
    2, imports.length, ...imports,
    7, exports.length, ...exports,
  ]).toString('base64')
}

test('preview compiles the module and accepts the calendar broker import', async () => {
  await expect(reviewWasm(guestImport('extism:host/user', 'calendar_http')))
    .resolves.toEqual({ imports: ['extism:host/user · calendar_http'] })
})

test('preview rejects a valid module requesting filesystem or undeclared host access', async () => {
  await expect(reviewWasm(guestImport('wasi_snapshot_preview1', 'path_open')))
    .resolves.toEqual({ imports: ['wasi_snapshot_preview1 · path_open'], problem: 'imports' })
  await expect(reviewWasm(guestImport('extism:host/user', 'unapproved_operation')))
    .resolves.toMatchObject({ problem: 'imports' })
  await expect(reviewWasm(Buffer.from('invalid module').toString('base64')))
    .resolves.toEqual({ imports: [], problem: 'malformed' })
})
