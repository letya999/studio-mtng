<script lang="ts">
  import { ChevronRight, Plus, Trash2 } from '@lucide/svelte'
  import type { Account, CalendarConnectionMethod, CalendarConnector, Desktop, WorkspaceApi, Snapshot, WorkCalendar } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import CalendarDriveSettings from './CalendarDriveSettings.svelte'

  let { api, words, snapshot, refresh, server = false }: {
    api: Desktop | WorkspaceApi; server?: boolean; words: Words; snapshot: Snapshot; refresh: () => Promise<void>
  } = $props()

  type Removal = { name: string; account: string; calendar?: string }
  type Flow = (Removal & { kind: 'remove' }) | {
    kind: 'credentials'; plugin: CalendarConnector; account?: Account
    login: string; credential: string; browser: boolean; auth: CalendarConnector['auth']
    method?: CalendarConnectionMethod; portal: string; attempt?: string
  }
  let flow = $state<Flow>()
  let busy = $state(false)
  let issue = $state('')
  const plugins = $derived(snapshot.calendar_plugins ?? [])
  const accounts = $derived(snapshot.calendar_accounts ?? snapshot.accounts)
  const orphaned = $derived(accounts.filter((account) => !plugins.some((plugin) => plugin.id === account.calendar_plugin)))
  const authorizing = $derived(Boolean(snapshot.google_authorizing))

  $effect(() => {
    if (flow?.kind !== 'credentials' || !flow.attempt) return
    const id = flow.attempt
    let watching = true
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const result = await api.call<{ status: string; message?: string }>('calendarPluginAuthStatus', { id })
        if (!watching || flow?.kind !== 'credentials') return
        if (result.status === 'waiting') {
          timer = setTimeout(poll, 700)
          return
        }
        if (result.status === 'connected') {
          flow = undefined
          await refresh()
        } else {
          flow.attempt = undefined
          issue = result.message ?? ''
        }
      } catch (error) {
        if (watching) {
          if (flow?.kind === 'credentials') flow.attempt = undefined
          issue = error instanceof Error ? error.message : String(error)
        }
      }
    }
    timer = setTimeout(poll, 700)
    return () => {
      watching = false
      clearTimeout(timer)
      void api.call('calendarPluginAuthCancel', { id }).catch(() => {})
    }
  })

  function accountState(account: Account, plugin?: CalendarConnector) {
    if (!plugin && !server) return 'missing'
    if (account.calendar_connected === false) return 'paused'
    if (account.needs_sign_in || account.sync_error === 'permission') return 'signIn'
    if (account.sync_error) return 'error'
    return 'active'
  }

  async function perform(task: () => Promise<void>) {
    if (busy) return
    busy = true
    issue = ''
    try { await task() }
    catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      issue = message.replace(/^Error invoking remote method 'studio:call': (?:Error: )?/, '')
    }
    finally { busy = false }
  }

  function signIn(plugin: CalendarConnector, account?: Account, write?: boolean) {
    if (busy) return
    if (plugin.auth === 'google') {
      void perform(async () => {
        flow = undefined
        const url = await api.call<string>('authorize', { calendar_plugin: plugin.id,
          ...(account ? { account: account.id } : {}), ...(write === undefined ? {} : { calendar_write: write }) })
        try { await api.openLink(url) }
        catch (error) { await api.call('cancelAuthorize'); throw error }
        await refresh()
      })
      return
    }
    const auth = account && plugin.oauth_api === 'yandex-calendar-mcp' && account.calendar_auth !== 'token'
      ? 'password' : plugin.auth
    const method = account ? plugin.connections?.find((entry) => entry.id === account.calendar_connection
      || !account.calendar_connection && entry.kind === 'webhook') : plugin.connections?.[0]
    issue = ''
    flow = { kind: 'credentials', plugin, account, method, login: account?.calendar_login ?? account?.email ?? '',
      credential: '', portal: account?.calendar_portal ?? '', auth: methodAuth(method, auth),
      browser: Boolean(!method && plugin.oauth_url && auth !== 'password') }
    if (flow.browser && plugin.oauth_url) openSignIn(plugin.oauth_url)
  }

  function methodAuth(method: CalendarConnectionMethod | undefined, legacy: CalendarConnector['auth']) {
    return !method ? legacy : method.kind === 'basic' ? 'password' :
      method.kind === 'browser' ? 'none' : method.kind === 'ical' ? 'token' : method.kind
  }

  function signInHost(form: Extract<Flow, { kind: 'credentials' }>) {
    const portal = form.portal.trim()
    const address = form.auth === 'webhook' || form.method?.kind === 'ical' ? form.credential.trim() :
      form.method?.kind === 'basic' ? (portal.includes('://') ? portal : 'https://' + portal) :
      form.method?.endpoint || form.plugin.oauth_url
    if (!address) return ''
    try {
      const url = new URL(address)
      return url.protocol === 'https:' && !url.username && !url.password ? url.host : ''
    } catch { return '' }
  }

  function chooseMethod(form: Extract<Flow, { kind: 'credentials' }>, id: string) {
    const method = form.plugin.connections?.find((item) => item.id === id)
    if (!method) return
    issue = ''
    form.method = method
    form.auth = methodAuth(method, form.plugin.auth)
    form.credential = ''
    form.portal = ''
    form.login = ''
    form.attempt = undefined
  }

  function connect(form: Extract<Flow, { kind: 'credentials' }>) {
    void perform(async () => {
      const fields = { plugin: form.plugin.id, ...(form.method ? { connection: form.method.id } : {}),
        ...(form.account ? { expected_account: form.account.id } : {}) }
      if (form.method?.kind === 'browser') {
        const attempt = await api.call<{ id: string; url: string }>('calendarPluginAuthorize', fields)
        try { await api.openLink(attempt.url) }
        catch (error) { await api.call('calendarPluginAuthCancel', { id: attempt.id }); throw error }
        form.attempt = attempt.id
        return
      }
      const credential = form.auth === 'token' || form.auth === 'webhook'
        ? { token: form.credential } : { password: form.credential }
      await api.call('calendarPluginConnect', { ...fields, login: form.auth === 'password' ? form.login :
        form.method ? '' : form.login, ...(form.method?.kind === 'basic' ? { portal: form.portal } : {}),
        ...credential })
      flow = undefined
      await refresh()
    })
  }

  function openSignIn(url: string) {
    void perform(async () => { await api.openLink(url) })
  }

  function chooseClient() {
    void perform(async () => {
      if (!('choose' in api)) return
      const path = await api.choose('oauth')
      if (path) { await api.call('setOAuthClient', { path }); await refresh() }
    })
  }

  function syncConnection(account: string, connected: boolean, calendar?: string) {
    void perform(async () => {
      await api.call('calendarConnection', { account, connected, ...(calendar ? { calendar } : {}) })
      await refresh()
    })
  }

  function askRemove(removal: Removal) {
    issue = ''
    flow = { kind: 'remove', ...removal }
  }

  function remove(removal: Removal) {
    void perform(async () => {
      const { account, calendar } = removal
      await api.call('calendarRemoveConnection', { account, ...(calendar ? { calendar } : {}) })
      flow = undefined
      await refresh()
    })
  }

  function editCalendar(field: 'calendar_zones' | 'calendar_colors' | 'account_labels' | 'calendar_labels' | 'calendar_detectors',
    key: string, value: string) {
    void perform(async () => {
      const entries: Record<string, string> = { ...snapshot.settings[field] }
      if (value.trim()) entries[key] = value.trim()
      else delete entries[key]
      await api.call('preferences', { values: { [field]: entries } })
      await refresh()
    })
  }
</script>

{#snippet optionCalendar(calendar: WorkCalendar, canSync: boolean)}
  {@const key = calendar.account + '/' + calendar.id}
  {@const name = snapshot.settings.calendar_labels?.[key] || calendar.name}
  <div class="calendar-row" class:sync-columns={canSync}>
    <details>
      <summary class="calendar-summary"><ChevronRight />{name}</summary>
      <div class="calendar-fields stack">
        <div class="form-grid">
          <label class="field">{words.localName}
            <input disabled={busy} maxlength="120" placeholder={calendar.name} value={snapshot.settings.calendar_labels?.[key] ?? ''}
              onchange={(event) => editCalendar('calendar_labels', key, event.currentTarget.value)} />
          </label>
          <label class="field">{words.eventCalendarZone}
            <input disabled={busy} list="iana-zones" placeholder={calendar.timeZone ?? words.importedZone}
              value={snapshot.settings.calendar_zones?.[key] ?? ''}
              onchange={(event) => editCalendar('calendar_zones', key, event.currentTarget.value)} />
          </label>
          {#if !server}
          <label class="field">{words.calendarDetector}
            <select disabled={busy} value={snapshot.settings.calendar_detectors?.[key] ?? ''}
              onchange={(event) => editCalendar('calendar_detectors', key, event.currentTarget.value)}>
              <option value="">{words.clientDefault}</option>
              <option value="off">{words.off}</option><option value="observe">{words.observe}</option><option value="auto">{words.auto}</option>
            </select>
          </label>
          {/if}
          <div class="row wrap calendar-color">
            <label class="row small muted">{words.calendarColor}
              <input type="color" disabled={busy} value={snapshot.settings.calendar_colors?.[key] ?? calendar.color}
                onchange={(event) => editCalendar('calendar_colors', key, event.currentTarget.value)} />
            </label>
            {#if snapshot.settings.calendar_colors?.[key]}
              <Button disabled={busy} onclick={() => editCalendar('calendar_colors', key, '')}>{words.resetCalendarColor}</Button>
            {/if}
          </div>
        </div>
        {#if !server}
        <CalendarDriveSettings value={snapshot.settings.calendar_drive?.[key]} destinations={snapshot.destinations}
          accounts={snapshot.accounts} {words} {busy} save={(destination, kinds) => void perform(async () => {
            await api.call('calendarDrive', { calendar: key, destination, kinds })
            await refresh()
          })} />
        {/if}
      </div>
    </details>
    {#if canSync}
      <input class="sync-checkbox" type="checkbox" aria-label={words.calendarSync + ' · ' + name}
        disabled={busy} checked={calendar.connected !== false} onchange={(event) => {
          const connected = event.currentTarget.checked
          event.currentTarget.checked = calendar.connected !== false
          syncConnection(calendar.account, connected, calendar.id)
        }} />
    {/if}
    {#if !server}
    <button type="button" class="button icon calendar-remove"
      disabled={busy || authorizing} aria-label={words.calendarRemoveCalendar + ' · ' + name}
      title={words.calendarRemoveCalendar + ' · ' + name}
      onclick={() => askRemove({ account: calendar.account, name, calendar: calendar.id })}>
      <Trash2 />
      {#if !canSync}<span>{words.calendarRemoveAction}</span>{/if}
    </button>
    {/if}
  </div>
{/snippet}

{#snippet calendarOptions(calendars: WorkCalendar[], canSync: boolean)}
  {#if canSync}
    <div class="calendar-list-label sync-columns muted"><span>{words.calendars}</span><span>{words.calendarSync}</span></div>
  {/if}
  {#each calendars as calendar (calendar.id)}
    {@render optionCalendar(calendar, canSync)}
  {/each}
{/snippet}

{#snippet accountRow(account: Account, plugin?: CalendarConnector)}
  {@const state = accountState(account, plugin)}
  {@const name = snapshot.settings.account_labels?.[account.id] || account.name || account.email}
  {@const calendars = snapshot.calendars.filter((item) => item.account === account.id)}
  {@const syncing = calendars.filter((item) => item.connected !== false).length}
  {@const status = {
    active: calendars.length && !syncing ? words.calendarAllPaused : words.calendarSyncActive,
    paused: words.calendarDisconnected, missing: words.calendarPluginUnavailable,
    signIn: words.calendarSignInRequired, error: words.calendarSyncIssues,
  }[state]}
  <details class="account">
    <summary class="account-summary">
      <ChevronRight />
      <span class="account-name">
        <strong>{name}</strong>
        {#if name !== account.email}<small class="muted">{account.email}</small>{/if}
      </span>
      <small class="account-status" class:attention={state === 'signIn' || state === 'error'}>
        {status}{#if state === 'active' && syncing && syncing < calendars.length} · {syncing}/{calendars.length}{/if}
      </small>
    </summary>
    <div class="account-body stack">
      {#if state === 'missing'}
        <small class="muted">{words.calendarPluginMissing}</small>
      {:else if state !== 'paused'}
        <label class="field">{words.localName}
          <input disabled={busy} maxlength="120" placeholder={name} value={snapshot.settings.account_labels?.[account.id] ?? ''}
            onchange={(event) => editCalendar('account_labels', account.id, event.currentTarget.value)} />
        </label>
      {/if}
      {#if calendars.length}
        <div class="calendar-list">
          {@render calendarOptions(calendars, state !== 'paused' && state !== 'missing')}
        </div>
        {#if state === 'active' && syncing && calendars.filter((item) => item.connected !== false)
          .every((item) => item.sync_event_count === 0 && !item.sync_error)}
          <small class="muted" role="status">{words.calendarNoSyncedEvents}</small>
        {/if}
      {/if}
      <div class="row wrap spread account-controls">
        {#if plugin || server}
          <div class="row wrap connection-actions">
            {#if state === 'signIn' && plugin}
              <button type="button" class="text-link" disabled={busy || authorizing}
                onclick={() => signIn(plugin, account)}>{words.googleSignInAgain}</button>
            {/if}
            <button type="button" class="text-link" class:quiet-action={state === 'signIn'}
              disabled={busy} onclick={() => syncConnection(account.id, state === 'paused')}>
              {state === 'paused' ? words.calendarResume : words.calendarPause}
            </button>
            {#if state !== 'signIn' && plugin && plugin.auth !== 'none'}
              <button type="button" class="text-link quiet-action" disabled={busy || authorizing}
                onclick={() => signIn(plugin, account)}>{words.googleSignInAgain}</button>
            {/if}
            {#if state !== 'paused' && plugin && plugin.auth === 'google' && plugin.write && !account.calendar_write}
              <button type="button" class="text-link quiet-action" disabled={busy || authorizing}
                onclick={() => signIn(plugin, account, true)}>{words.enableCalendarEditing}</button>
            {/if}
          </div>
        {/if}
        {#if !server}
        <button type="button" class="text-link row quiet-action remove-account" disabled={busy || authorizing}
          onclick={() => askRemove({ account: account.id, name })}><Trash2 />{words.calendarRemoveAccountAction}</button>
        {/if}
      </div>
    </div>
  </details>
{/snippet}

<div class="connections" data-ui>
  {#if !plugins.length && !orphaned.length}<p class="muted">{words.noCalendarPlugins}</p>{/if}
  {#if authorizing}
    <div class="flow row wrap spread">
      <span role="status">{words.googleWaiting}</span>
      <Button disabled={busy} onclick={() => void perform(async () => {
        await api.call('cancelAuthorize')
        await refresh()
      })}>{words.googleCancelSignIn}</Button>
    </div>
  {/if}
  {#each plugins as plugin (plugin.id)}
    <div class="provider">
      <div class="provider-title row wrap spread">
        <div><h3>{plugin.name}</h3> <small class="muted">{plugin.version}</small></div>
        <div class="row wrap connection-actions">
          {#if plugin.auth === 'google' && !snapshot.google_oauth_path
            && !accounts.some((account) => account.calendar_plugin === plugin.id)}
            <button type="button" class="text-link" disabled={busy || authorizing}
              onclick={chooseClient}>{words.chooseGoogleClient}</button>
          {:else}
            <button type="button" class="text-link row" disabled={busy || authorizing}
              aria-label={words.calendarAddAccount + ' · ' + plugin.name}
              onclick={() => signIn(plugin, undefined, false)}><Plus />{words.calendarAddAccount}</button>
          {/if}
        </div>
      </div>
      {#each accounts.filter((account) => account.calendar_plugin === plugin.id) as account (account.id)}
        {@render accountRow(account, plugin)}
      {/each}
      {#if flow?.kind === 'credentials' && flow.plugin.id === plugin.id}
        {@const form = flow}
        {@const host = signInHost(form)}
        {@const formHelp = snapshot.settings.locale === 'ru' ? form.method?.help_ru || form.method?.help : form.method?.help}
        <form class="flow stack" onsubmit={(event) => { event.preventDefault(); connect(form) }}>
          {#if form.account}<strong>{words.googleSignInAgain} · {form.account.email}</strong>{/if}
          {#if form.method && !form.account && (plugin.connections?.length ?? 0) > 1}
            <label class="field">{words.calendarConnectionMethod}
              <select aria-label={words.calendarConnectionMethod} value={form.method.id} disabled={busy}
                onchange={(event) => chooseMethod(form, event.currentTarget.value)}>
                {#each plugin.connections ?? [] as method (method.id)}
                  <option value={method.id}>{snapshot.settings.locale === 'ru' ? method.label_ru || method.label : method.label}</option>
                {/each}
              </select>
            </label>
          {/if}
          {#if formHelp}<small class="muted">{formHelp}</small>{/if}
          {#if form.browser}
            <small class="muted">{words.calendarPasteToken}</small>
          {:else if form.auth === 'webhook' && !formHelp}
            <small class="muted">{words.calendarWebhookHelp}</small>
          {:else if !form.method || form.method.kind === 'basic'}
            {#if form.method?.kind === 'basic'}
              <label class="field">{words.calendarPortal}<input bind:value={form.portal} required /></label>
            {/if}
            <label class="field">{words.calendarAccountName}<input bind:value={form.login} required autocomplete="username" readonly={Boolean(form.account)} /></label>
          {/if}
          {#if form.auth !== 'none'}
            <label class="field">{form.method?.kind === 'ical' ? words.calendarIcalLink
              : form.auth === 'webhook' ? words.calendarWebhookUrl :
              form.auth === 'password' ? words.calendarAppPassword : words.calendarAccessToken}
              <input type="password" bind:value={form.credential} required autocomplete="new-password" />
            </label>
          {/if}
          {#if host}<small class="muted">{words.pluginNetwork} · {host}</small>{/if}
          {#if form.attempt}<small class="muted" role="status">{words.googleWaiting}</small>{/if}
          <div class="row wrap">
            <Button disabled={busy} onclick={() => { flow = undefined }}>{words.cancel}</Button>
            {#if form.browser && plugin.oauth_url}
              <Button disabled={busy} onclick={() => openSignIn(plugin.oauth_url!)}>{words.calendarBrowserSignIn}</Button>
            {/if}
            <Button type="submit" tone="primary" disabled={busy || Boolean(form.attempt)}>
              {form.method?.kind === 'browser' ? words.calendarBrowserSignIn : words.connect}
            </Button>
          </div>
        </form>
      {/if}
    </div>
  {/each}
  {#if orphaned.length}
    <div class="provider">
      <h3 class="provider-title">{server ? words.archive : words.calendarPluginUnavailable}</h3>
      {#each orphaned as account (account.id)}
        {@render accountRow(account)}
      {/each}
    </div>
  {/if}
  {#if server && !accounts.some(account => account.id === 'web')}
    <div class="provider"><div class="provider-title row wrap spread">
      <h3>Google Calendar</h3><small class="muted">{words.archiveOffline}</small>
    </div></div>
  {/if}
  {#if issue && flow?.kind !== 'remove'}<p class="issue" role="alert">{issue}</p>{/if}
</div>

{#if flow?.kind === 'remove'}
  {@const removal = flow}
  {@const title = removal.calendar ? words.calendarRemoveCalendar : words.calendarRemoveAccount}
  <Modal {title} label={words.close} close={() => { if (!busy) flow = undefined }}>
    <div class="stack removal">
      <strong>{removal.name}</strong>
      <p>{removal.calendar ? words.calendarRemoveCalendarDetail : words.calendarRemoveAccountDetail}</p>
      {#if issue}<p class="issue" role="alert">{issue}</p>{/if}
      <div class="modal-footer">
        <Button disabled={busy} onclick={() => { flow = undefined }}>{words.cancel}</Button>
        <Button tone="record" disabled={busy} onclick={() => remove(removal)}>{title}</Button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .connections, .account-name, .calendar-row details { min-width: 0; }
  .connections { container-type: inline-size; }
  .provider { border-top: 1px solid var(--line); padding: 12px 0 7px; }
  .provider-title { margin: 0 0 4px; }
  .provider-title h3 { display: inline; margin: 0; }
  h3 { font-size: 14px; font-weight: 650; }
  .account + .account { border-top: 1px solid var(--line); }
  summary { cursor: pointer; list-style: none; }
  summary::-webkit-details-marker { display: none; }
  summary :global(svg) { width: 15px; height: 15px; flex: none; color: var(--muted); }
  details[open] > summary :global(svg) { transform: rotate(90deg); }
  .account-summary { display: flex; align-items: center; gap: 8px; min-height: 40px; padding-block: 6px; }
  summary:hover { background: var(--hover); }
  .account-name { display: grid; gap: 2px; overflow-wrap: anywhere; }
  .account-status { margin-left: auto; max-width: 45%; overflow-wrap: anywhere; color: var(--muted); text-align: right; }
  .attention, .issue { color: var(--danger); }
  .account-body { margin: 0 0 14px 23px; gap: 6px; }
  .account-controls { gap: 4px; }
  .connection-actions { gap: 4px 11px; }
  .text-link { font-size: 13px; gap: 6px; }
  .quiet-action { color: var(--muted); }
  .remove-account { margin-inline-start: auto; }
  .calendar-list { border-bottom: 1px solid var(--line); }
  .calendar-list-label, .calendar-row { display: grid; column-gap: 4px; padding-inline: 4px; }
  .calendar-row { grid-template-columns: minmax(0, 1fr) auto; border-top: 1px solid var(--line); }
  .sync-columns { grid-template-columns: minmax(0, 1fr) auto 36px; }
  .calendar-list-label { padding: 3px 0; font-size: 12px; }
  .calendar-row:not(:has(> details[open])):is(:hover, :focus-within) { background: var(--hover); }
  .calendar-summary { display: flex; align-items: center; gap: 6px; overflow-wrap: anywhere; min-height: 36px; }
  .calendar-fields { padding-bottom: 10px; }
  .calendar-fields .form-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .sync-checkbox { justify-self: center; margin: 11px 5px 0; }
  .calendar-remove { align-self: start; color: var(--muted); font-size: 13px; font-weight: 400; }
  .calendar-remove span { display: none; }
  .calendar-row:is(:hover, :focus-within) .calendar-remove:has(span) { width: auto; padding-inline: 4px; }
  .calendar-row:is(:hover, :focus-within) .calendar-remove span { display: inline; }
  .calendar-color { align-self: end; }
  .calendar-color input { width: 38px; height: 30px; padding: 2px 4px; }
  .flow { padding: 12px; margin: 4px 0 10px; background: var(--soft); border-radius: 6px; }
  .issue { margin: 10px 0 0; overflow-wrap: anywhere; }
  .removal { overflow-wrap: anywhere; }
  @container (max-width: 520px) {
    .account-body { margin-left: 0; }
    .calendar-fields .form-grid { grid-template-columns: minmax(0, 1fr); }
  }
</style>
