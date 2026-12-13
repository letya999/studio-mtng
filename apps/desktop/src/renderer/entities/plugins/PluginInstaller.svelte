<script lang="ts">
  import { ChevronRight, FileCode2 } from '@lucide/svelte'
  import type { CalendarConnector, CalendarPluginAccess, PluginAccessChange, StudioPluginPreview } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { candidate, words, locale, busy, issue, close, confirm }: {
    candidate: StudioPluginPreview; words: Words; locale?: string; busy: boolean; issue: string
    close: () => void; confirm: (approve: boolean) => void
  } = $props()
  let approve = $state(false)
  let detail = $state<'manifest' | 'imports'>()
  const description = $derived(locale === 'ru'
    ? candidate.manifest.description_ru || candidate.manifest.description : candidate.manifest.description)
  const version = $derived(candidate.update.previous
    ? candidate.update.previous + ' → ' + candidate.manifest.version : candidate.manifest.version)
  const networkLabel = $derived({
    calendar: words.pluginNetworkCalendar, signIn: words.pluginNetworkSignIn,
    token: words.pluginNetworkToken, identity: words.pluginNetworkIdentity,
  } satisfies Record<CalendarPluginAccess['network'][number]['kind'], string>)
  const moduleProblem = $derived(candidate.type === 'calendar' && candidate.module.problem
    ? { malformed: words.pluginWasmMalformed, interface: words.pluginWasmInterface,
      imports: words.pluginWasmImports }[candidate.module.problem] : '')

  function credentials(manifest: CalendarConnector) {
    if (manifest.connections?.length) return [...new Set(manifest.connections.map((method) => ({
      basic: words.pluginBasicAuth, token: words.calendarAccessToken, browser: words.pluginOAuthBrowser,
      webhook: words.calendarWebhookUrl, ical: words.calendarIcalLink,
    })[method.kind]))]
    return [{
      google: words.pluginGoogleOAuth, token: manifest.oauth_url ? words.pluginOAuthToken : words.calendarAccessToken,
      password: words.pluginBasicAuth, webhook: words.calendarWebhookUrl, none: words.pluginNoCredentials,
    }[manifest.auth]]
  }

  function changeLabel(change: PluginAccessChange) {
    if (change.kind === 'write') return words.pluginWriteCalendar
    if (change.kind === 'credentials') return words.pluginChangedSignIn
    if (change.kind === 'command') return change.value ? words.pluginChangedCli + ' · ' + change.value : words.pluginChangedCli
    if (change.kind === 'connection' && candidate.type === 'calendar') {
      const connection = candidate.manifest.connections?.find(({ id }) => id === change.value)
      return (locale === 'ru' && connection?.label_ru) || connection?.label || change.value
    }
    return change.value
  }
</script>

<Modal title={words.pluginReview} label={words.close} {close}>
  <div class="review">
    <div class="intro stack">
      <h3>{candidate.manifest.name}</h3>
      <small class="muted">{candidate.type === 'calendar' ? words.calendar : words.agentAdapter} · {version}</small>
      <p>{description || (candidate.type === 'calendar' ? words.pluginCalendarDescription
        : candidate.manifest.kind === 'api' ? words.harnessApiConnection : words.pluginCliData)}</p>
    </div>
    <dl class="access">
      <div>
        <dt>{words.pluginCapabilities}</dt>
        <dd>
          {#if candidate.type === 'calendar'}
            <span>{words.pluginReadCalendar}</span>
            {#if candidate.access.write}<span>{words.pluginWriteCalendar}</span>{/if}
          {:else}
            {#if candidate.manifest.kind === 'cli'}
              <span>{candidate.manifest.executable
                ? words.harnessRunsExecutable.replace('{name}', candidate.manifest.executable)
                : words.agentPath}</span>
            {/if}
            <span>{words.pluginCliData}</span>
          {/if}
        </dd>
      </div>
      <div>
        <dt>{words.pluginNetwork}</dt>
        <dd>
          {#if candidate.type === 'calendar'}
            {#each candidate.access.network as entry (entry.kind + entry.url)}
              <span><small class="muted">{networkLabel[entry.kind]}</small> {entry.url}</span>
            {/each}
            {#if candidate.access.dynamic}<small class="muted">{words.pluginDynamicServer}</small>{/if}
          {:else}
            {candidate.manifest.kind === 'cli' ? words.pluginCliNetwork : words.pluginApiNetwork}
          {/if}
        </dd>
      </div>
      <div>
        <dt>{words.pluginCredentials}</dt>
        <dd>
          {#if candidate.type === 'calendar'}
            <span>{credentials(candidate.manifest).join(' · ')}</span>
            {#if candidate.manifest.auth !== 'none'}<small class="muted">{words.pluginManagedCredentials}</small>{/if}
          {:else if candidate.manifest.kind === 'cli'}
            <span>{words.pluginCliCredentials}</span>
            {#if candidate.environment.length}
              <small class="muted">{words.pluginEnvironment} · {candidate.environment.join(', ')}</small>
            {/if}
          {:else}
            {words.pluginApiCredentials}
          {/if}
        </dd>
      </div>
    </dl>
    {#if candidate.update.additions.length}
      <div class="changes">
        <strong>{words.pluginNewAccess}</strong>
        <ul>
          {#each candidate.update.additions as change}
            <li>{changeLabel(change)}</li>
          {/each}
        </ul>
        {#if candidate.update.blocked}
          <p role="alert">{words.pluginReconnectBlocked}</p>
        {:else}
          {#if candidate.update.reconnect}<p>{words.pluginReconnectAfter}</p>{/if}
          <label class="check"><input type="checkbox" bind:checked={approve} disabled={busy} />{words.pluginGrantAccess}</label>
        {/if}
      </div>
    {/if}
    <details class="contents">
      <summary><ChevronRight />{words.pluginContents}</summary>
      <div class="file">
        <span class="row"><FileCode2 />manifest.json</span>
        <button type="button" class="text-link" aria-expanded={detail === 'manifest'}
          onclick={() => { detail = detail === 'manifest' ? undefined : 'manifest' }}>{words.pluginOpenManifest}</button>
      </div>
      {#if detail === 'manifest'}
        <textarea class="raw" readonly rows="7" spellcheck={false} aria-label="manifest.json" value={candidate.source}></textarea>
      {/if}
      {#if candidate.type === 'calendar'}
        <div class="file">
          <span class="row"><FileCode2 />connector.wasm</span>
          <button type="button" class="text-link" aria-expanded={detail === 'imports'}
            onclick={() => { detail = detail === 'imports' ? undefined : 'imports' }}>{words.pluginShowImports}</button>
        </div>
        {#if detail === 'imports'}
          <textarea class="raw" readonly rows="7" spellcheck={false} aria-label="connector.wasm"
            value={candidate.module.imports.join('\n') || moduleProblem || words.pluginNoImports}></textarea>
        {/if}
      {/if}
      <small class="digest muted">SHA-256 <code>{candidate.digest}</code></small>
    </details>
    {#if moduleProblem || issue}<p class="issue" role="alert">{moduleProblem || issue}</p>
    {:else}<small class="muted">{words.pluginFormatChecked}</small>{/if}
    <div class="modal-footer">
      <Button disabled={busy} onclick={close}>{words.cancel}</Button>
      <Button tone="primary" disabled={busy || !!moduleProblem || candidate.update.blocked || (candidate.update.additions.length > 0 && !approve)}
        onclick={() => confirm(approve)}>{candidate.update.previous ? words.pluginUpdate : words.pluginInstallConfirm}</Button>
    </div>
  </div>
</Modal>

<style>
  .review { display: grid; gap: 12px; overflow-wrap: anywhere; }
  .intro { gap: 3px; }
  .intro h3 { font-size: 19px; }
  .intro p { margin-top: 3px; }
  .access { margin: 0; }
  .access > div { display: grid; grid-template-columns: minmax(116px, .35fr) minmax(0, 1fr);
    gap: 12px; padding: 10px 0; border-block-start: 1px solid var(--line); }
  dt { font-weight: 590; }
  dd { margin: 0; display: grid; gap: 3px; }
  dd span small { margin-inline-end: 5px; }
  .contents { border-block: 1px solid var(--line); }
  summary { display: flex; gap: 7px; align-items: center; padding: 10px 0; cursor: pointer; font-weight: 630; }
  summary::-webkit-details-marker { display: none; }
  summary :global(svg), .file :global(svg) { width: 15px; height: 15px; flex: none; color: var(--muted); }
  .contents[open] summary :global(svg) { transform: rotate(90deg); }
  .file { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 4px 12px; padding: 3px 0; border-block-start: 1px solid var(--line); }
  .raw { display: block; width: 100%; margin: 2px 0 8px; padding: 8px; background: var(--soft);
    font-family: ui-monospace, monospace; }
  .digest { display: block; padding: 6px 0 9px; }
  .changes { display: grid; gap: 7px; padding: 9px 12px; background: var(--soft); border-radius: 6px; }
  .changes ul { margin: 0; padding-inline-start: 19px; }
  .issue, .changes [role='alert'] { color: var(--danger); }
  .modal-footer { border-block-start: 1px solid var(--line); }
  @media (max-width: 510px) { .access > div { grid-template-columns: minmax(0, 1fr); gap: 4px; } }
</style>
