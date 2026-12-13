import type { PluginModuleReview } from '../shared/contracts'

// The Extism PDK links helpers even when a connector does not call them.
// Its HTTP access and filesystem mounts stay disabled in the calendar runner.
const extism = new Set([
  'alloc', 'free', 'get_log_level', 'length', 'length_unsafe', 'input_length',
  'input_load_u8', 'input_load_u64', 'load_u8', 'load_u64', 'store_u8', 'store_u64',
  'output_set', 'error_set', 'config_get', 'var_get', 'var_set',
  'http_request', 'http_headers', 'http_status_code',
  'log_trace', 'log_debug', 'log_info', 'log_warn', 'log_error',
])
const wasi = new Set([
  'clock_time_get', 'environ_get', 'environ_sizes_get', 'random_get', 'proc_exit',
  'fd_close', 'fd_fdstat_get', 'fd_prestat_get', 'fd_prestat_dir_name', 'fd_read', 'fd_seek', 'fd_write',
])

export async function reviewWasm(encoded: string): Promise<PluginModuleReview> {
  let module: WebAssembly.Module
  try { module = await WebAssembly.compile(Uint8Array.from(Buffer.from(encoded, 'base64'))) }
  catch { return { imports: [], problem: 'malformed' } }
  const entries = WebAssembly.Module.imports(module)
  const imports = [...new Set(entries.slice(0, 128).map(({ module, name }) =>
    (module + ' · ' + name).slice(0, 160).replace(/\p{C}/gu, '�')))].sort()
  if (!WebAssembly.Module.exports(module).some(({ name, kind }) => name === 'dispatch' && kind === 'function')) {
    return { imports, problem: 'interface' }
  }
  if (entries.length > 128 || entries.some((entry) => !(entry.kind === 'function' && (
      entry.module === 'extism:host/env' && extism.has(entry.name)
      || entry.module === 'wasi_snapshot_preview1' && wasi.has(entry.name)
      || entry.module === 'extism:host/user' && entry.name === 'calendar_http'
    )))) {
    return { imports, problem: 'imports' }
  }
  return { imports }
}
