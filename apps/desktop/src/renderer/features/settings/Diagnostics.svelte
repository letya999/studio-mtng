<script lang="ts">
  import { Copy, RefreshCw } from '@lucide/svelte'
  import type { Desktop, DiagnosticEntry } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'

  let { api, words, notice, detail }: {
    detail?: string; api: Pick<Desktop, 'logs'>; words: Words; notice: (text: string, error?: boolean) => void
  } = $props()
  let entries = $state<DiagnosticEntry[]>([])
  let filter = $state<'all' | 'ui' | 'system' | 'error'>('all')
  let shown = $state(100)
  let opened = $state(false)
  let loading = $state(false)
  const filtered = $derived(entries.filter((row) => filter === 'all'
    || (filter === 'error' ? row.level === 'error' : row.source === filter)))

  async function load() {
    shown = 100
    loading = true
    try { entries = await api.logs() }
    catch (error) { notice((error as Error).message, true) }
    finally { loading = false }
  }

  async function copy() {
    try {
      const rows = await api.logs()
      await navigator.clipboard.writeText(JSON.stringify(rows, null, 2))
      notice(words.copied)
    } catch (error) { notice((error as Error).message, true) }
  }
</script>

<div class="diagnostics" data-log="settings.diagnostics">
  <div><h2>{words.eventLog}</h2><p>{detail ?? words.diagnosticsDetail}</p></div>
  <div class="form">
    <div class="row wrap">
      <Button onclick={() => { opened = !opened; if (opened) void load() }}>
        {opened ? words.hideLogs : words.showLogs}
      </Button>
      <Button onclick={() => void copy()}><Copy />{words.copyLogs}</Button>
    </div>
    {#if opened}
      <div class="row wrap">
        <select bind:value={filter} onchange={() => shown = 100} aria-label={words.diagnostics}>
          <option value="all">{words.logAll}</option>
          <option value="ui">{words.logUi}</option>
          <option value="system">{words.logSystem}</option>
          <option value="error">{words.logErrors}</option>
        </select>
        <Button tone="icon" label={words.sync} disabled={loading} onclick={() => void load()}><RefreshCw /></Button>
      </div>
      <div class="log-list" aria-busy={loading}>
        {#each filtered.slice(0, shown) as row (row)}
          <details>
            <summary>
              <time datetime={row.time}>{new Date(row.time).toLocaleString('en-GB', { dateStyle: 'short', timeStyle: 'medium' })}</time>
              <span class:error={row.level === 'error'}>{row.source} · {row.event}</span>
              {#if row.details.control ?? row.details.stage}
                <span class="log-context">{row.details.control ?? row.details.stage}</span>
              {/if}
              {#if row.details.status}<span class="log-context">{row.details.status}</span>{/if}
              {#if row.details.durationMs !== undefined}<span class="log-context">{row.details.durationMs} ms</span>{/if}
              {#if row.details.errorType || row.details.reason}
                <span class="error">{row.details.errorType || row.details.reason}</span>
              {/if}
            </summary>
            <pre>{JSON.stringify(row.details, null, 2)}</pre>
          </details>
        {:else}<p>{words.logEmpty}</p>{/each}
        {#if shown < filtered.length}
          <Button onclick={() => shown += 100}>{words.logMore} · {shown} / {filtered.length}</Button>
        {/if}
      </div>
    {/if}
  </div>
</div>

<style>
  .diagnostics { display: grid; gap: 10px; grid-column: 1 / -1; }
  .diagnostics p { color: var(--muted); }
  .log-list { max-height: 360px; overflow: auto; border-top: 1px solid var(--line); }
  details { border-bottom: 1px solid var(--line); padding: 7px 0; }
  summary { cursor: pointer; overflow-wrap: anywhere; }
  time { display: inline-block; margin-right: 9px; color: var(--muted); }
  .log-context { margin-left: 8px; color: var(--muted); }
  pre { margin: 5px 0 0 14px; white-space: pre-wrap; overflow-wrap: anywhere; }
  .error { color: var(--danger); }
</style>
