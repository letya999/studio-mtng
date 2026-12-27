<script lang="ts">
  import { BrowserJournal } from '../../shared/browserJournal.svelte'
  import { getContext, type Snippet } from 'svelte'
  import { CalendarPlus, Copy, FolderPlus, HardDrive, Link2, MonitorPlay } from '@lucide/svelte'
  import type { Desktop, MediaKind, Snapshot, Theme, WorkspaceApi } from '../../../shared/contracts'
  import { callClients } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import ProcessingSettings from './ProcessingSettings.svelte'
  import AudioDevices from './AudioDevices.svelte'
  import DictationSettings from './DictationSettings.svelte'
  import Diagnostics from './Diagnostics.svelte'
  import CalendarPluginsSettings from './CalendarPluginsSettings.svelte'
  import PluginsSettings from './PluginsSettings.svelte'
  import type { SettingsSection } from './sections'
  let { snapshot, words, api, notice, refresh, signInAgain, section, openHarness, server, sources, processing, openSection }: {
    snapshot: Snapshot; words: Words; api: Desktop | WorkspaceApi; notice: (text: string, error?: boolean) => void
    refresh: () => Promise<void>
    signInAgain?: (account: string) => void
    server?: { folder?: string; free: number; count: number; web: boolean; models: string[]; captureLocked?: boolean; openTrash?: () => void }
    sources?: Snippet
    processing?: Snippet
    openSection?: (item: SettingsSection) => void
    section: SettingsSection
    openHarness?: (id: string) => void
  } = $props()
  const journal = getContext<BrowserJournal | undefined>(BrowserJournal)
  const model = $derived(snapshot.settings.model ?? snapshot.default_model)
  const speechModels = $derived(snapshot.models.filter(item => server
    ? server.models.includes(item.id)
    : item.role !== 'dictation' && (item.quantization || item.id === model)))
  const desktop = $derived('choose' in api ? api : undefined)
  let obsPath = $state('')
  let obsHost = $state('127.0.0.1')
  let obsFiles = $state('')
  let obsResult = $state('')
  let obsProblem = $state('')
  let obsPort = $state(4455)
  let obsPassword = $state('')
  let fullDrive = $state(false)
  let account = $state('')
  let kind = $state<MediaKind>('video')
  let folder = $state('')
  let available = $state<{id: string; name: string}[]>([])
  let busy = $state(false)
  let initialized = false
  $effect(() => {
    if (!initialized && snapshot.version) {
      initialized = true
      obsPath = snapshot.settings.obs_path ?? snapshot.obs.binary
      obsHost = snapshot.settings.obs_host ?? '127.0.0.1'
      obsFiles = snapshot.settings.obs_recordings ?? ''
      obsPort = snapshot.settings.obs_port ?? 4455
    }
    if (!account && snapshot.accounts.length) account = snapshot.accounts[0].id
  })

  async function action(fn: () => Promise<unknown>, label?: string) {
    busy = true
    try { await fn(); await refresh(); if (label) notice(label) }
    catch (error) { notice(String((error as Error).message ?? error), true) }
    finally { busy = false }
  }

  function connect(account?: string) {
    void action(async () => {
      const url = await api.call<string>('authorize', account ? { account } : { full_drive: fullDrive })
      try { await api.openLink(url) }
      catch (error) { await api.call('cancelAuthorize'); throw error }
    })
  }

  function chooseClient() {
    void action(async () => {
      const path = await desktop?.choose('oauth')
      if (path || !desktop) await api.call('setOAuthClient', { path })
    })
  }

  function preferences(values: Record<string, unknown>) {
    return action(() => api.call('preferences', { values }))
  }

  function saveObs() {
    void action(async () => {
      await api.call('preferences', {
        values: { obs_path: obsPath, obs_host: obsHost, obs_port: Number(obsPort), obs_recordings: obsFiles },
        ...(obsPassword ? { obs_password: obsPassword } : {}),
      })
      obsPassword = ''
    }, words.save)
  }

  function testObs() {
    obsResult = ''
    obsProblem = ''
    void action(async () => {
      try {
        const version = await api.call<{ obsVersion: string; obsWebSocketVersion: string }>('obsTest', {
          host: obsHost, port: Number(obsPort), ...(obsPassword ? { password: obsPassword } : {}),
        })
        obsResult = `${words.obsTestPassed} · OBS ${version.obsVersion} · WebSocket ${version.obsWebSocketVersion}`
      } catch (error) { obsProblem = String((error as Error).message ?? error) }
    })
  }

  function addLocal() {
    void action(async () => {
      const path = await desktop?.choose('directory')
      if (path) await api.call('localFolder', { path, kind })
    })
  }

  function addDrive() {
    void action(async () => {
      await api.call('driveFolder', { account, folder, kind })
      folder = ''
    })
  }
</script>

{#snippet googleClient()}
  <div class="form">
    {#if server}
      <small class="muted overflow">{words.webOAuthHint} {snapshot.oauthRedirect || words.archiveOffline}</small>
    {/if}
    {#if snapshot.google_oauth_path}
      <div class="stack tight"><strong>{words.googleClientPath}</strong>
        <small class="muted overflow" data-log="google.oauth-path">{snapshot.google_oauth_path}</small>
      </div>
    {/if}
    <div class="row wrap">
      <Button disabled={busy || snapshot.google_authorizing} onclick={chooseClient}>
        <FolderPlus />{snapshot.google_oauth_path ? words.replaceGoogleClient : words.chooseGoogleClient}
      </Button>
    </div>
  </div>
{/snippet}

<div class="settings-rows">
  {#if section === 'plugins'}
    <PluginsSettings server={!!server} readonly={!!server && !server.web} {api} {words} {snapshot} {refresh} {openHarness} />
  {:else if server && !server.web && ['dictationSetup', 'advancedSettings', 'recordingMode', 'diagnostics'].includes(section)}
    <section><p>{words.archiveLocalSettings}</p></section>
  {:else if section === 'appearance'}
    {#if !server || server.web}
      <label class="setting">{words.language}
        <select value={snapshot.settings.locale ?? 'en'}
          onchange={(event) => preferences({ locale: event.currentTarget.value })}>
          <option value="en">English</option><option value="ru">Русский</option>
        </select>
      </label>
      <label class="setting">{words.theme}
        <select value={snapshot.settings.theme ?? 'system'}
          onchange={(event) => preferences({ theme: event.currentTarget.value as Theme })}>
          <option value="system">{words.system}</option><option value="light">{words.light}</option>
          <option value="dark">{words.dark}</option>
        </select>
      </label>
    {:else}
      <p>{words.archiveLocalSettings}</p>
    {/if}
    <label class="setting">{words.calendarZone}
      <input list="iana-zones" placeholder={words.systemZone}
        value={snapshot.settings.calendar_zone === 'local' ? '' : snapshot.settings.calendar_zone ?? ''}
        onchange={(event) => preferences({ calendar_zone: event.currentTarget.value.trim() || 'local' })} />
    </label>
    <p>{words.calendarZoneHint}</p>
  {:else if section === 'recordingMode' && sources}
    <section>
      <div class="form">{@render sources()}</div>
      <p>{words.browserCaptureHint}</p>
    </section>
    <section>
      <h2>{words.audioDevices}</h2>
      <AudioDevices {api} {words} settings={snapshot.settings} save={preferences} disabled={server?.captureLocked} />
    </section>
    {#if processing}
      <details class="extra">
        <summary>{words.transcriptionDefaults}</summary>
        {@render processing()}
      </details>
    {/if}
  {:else if section === 'recordingMode' && desktop}
    <section>
      <div class="form form-grid">
        <label class="field">{words.source}
          <select value={snapshot.settings.capture_backend ?? 'native'} disabled={snapshot.recording?.active}
            onchange={(event) => preferences({ capture_backend: event.currentTarget.value })}>
            <option value="native">{words.nativeSource}</option>
            <option value="obs">OBS Studio</option>
          </select>
        </label>
        {#if snapshot.settings.capture_backend !== 'obs'}
          <label class="field">{words.captureModeLabel}
            <select value={snapshot.settings.capture_mode ?? 'screen'} disabled={snapshot.recording?.active}
              onchange={(event) => preferences({ capture_mode: event.currentTarget.value })}>
              <option value="screen">{words.captureScreen}</option>
              <option value="microphone">{words.captureMicrophone}</option>
            </select>
          </label>
        {/if}
      </div>
      {#if snapshot.settings.capture_backend !== 'obs'}<p>{words.captureHint}</p>{/if}
    </section>
    {#if snapshot.settings.capture_backend === 'obs'}
      <section>
        <div><h2>{words.obsSetup}</h2><p>{words.obsHint}</p></div>
        <div class="form">
          <div class="row path-select">
            <label class="field">{words.obsPath}<input bind:value={obsPath} placeholder="OBS Studio" /></label>
            <Button disabled={busy} onclick={() => void action(async () => {
              obsPath = await desktop?.choose('obs') ?? obsPath
            })}>{words.browse}</Button>
          </div>
          <div class="form-grid">
            <label class="field">{words.obsHost}<input bind:value={obsHost} placeholder="127.0.0.1" /></label>
            <label class="field">{words.port}<input type="number" min="1" max="65535" bind:value={obsPort} /></label>
            <label class="field">{words.password}
              <input type="password" bind:value={obsPassword} autocomplete="off" />
            </label>
          </div>
          <div class="row path-select">
            <label class="field">{words.obsFiles}<input bind:value={obsFiles} placeholder={words.obsFilesHint} /></label>
            <Button disabled={busy} onclick={() => void action(async () => {
              obsFiles = await desktop?.choose('directory') ?? obsFiles
            })}>{words.browse}</Button>
          </div>
          <div class="row wrap">
            <Button tone="primary" disabled={busy} onclick={saveObs}>{words.save}</Button>
            <Button disabled={busy} onclick={testObs}>
              <MonitorPlay />{words.testObs}
            </Button>
            <span class:ok={snapshot.obs.connected} class="pill">
              {snapshot.obs.connected ? words.obsReady : words.obsWaiting}
            </span>
          </div>
          {#if obsResult}<small role="status" class="muted">{obsResult}</small>{/if}
          {#if obsProblem}<small role="status" class="obs-test-error">{obsProblem}</small>{/if}
        </div>
      </section>
    {:else}
      <section>
        <h2>{words.audioDevices}</h2>
        <AudioDevices api={desktop} {words} settings={snapshot.settings} save={preferences} disabled={snapshot.recording?.active} />
      </section>
    {/if}
    <section>
      <h2>{words.duringMeeting}</h2>
      <label class="check"><input type="checkbox" checked={snapshot.settings.meeting_panel_auto ?? true}
        onchange={(event) => preferences({ meeting_panel_auto: event.currentTarget.checked })} />
        {words.autoMeetingPanel}
      </label>
      {#if snapshot.settings.capture_backend !== 'obs'}
        <label class="check"><input type="checkbox" checked={snapshot.settings.meeting_live ?? true}
          disabled={snapshot.recording?.active}
          onchange={(event) => preferences({ meeting_live: event.currentTarget.checked })} />
          {words.enableMeetingLive}
        </label>
      {/if}
      <label class="check"><input type="checkbox" checked={snapshot.settings.meeting_panel_protected ?? false}
        onchange={(event) => preferences({ meeting_panel_protected: event.currentTarget.checked })} />
        {words.hideMeetingPanelFromShare}
      </label>
    </section>
    <details class="extra">
      <summary>{words.detector}</summary>
      <p>{words.detectorHint}</p>
      <div class="form">
        {#each callClients as item}
          <div class="row spread">
            <label for={'detector-' + item}>{item}</label>
            <select id={'detector-' + item} disabled={busy} value={snapshot.settings.detectors?.[item] ?? 'off'}
              onchange={(event) => preferences({
                detectors: { ...snapshot.settings.detectors, [item]: event.currentTarget.value },
              })}>
              <option value="off">{words.off}</option><option value="observe">{words.observe}</option>
              <option value="auto">{words.auto}</option>
            </select>
          </div>
        {/each}
      </div>
    </details>
  {:else if section === 'transcriptSettings'}
    <section>
    <label class="setting">{words.model}
      <select value={model} disabled={busy} onchange={event => preferences({ model: event.currentTarget.value })}>
        {#each speechModels as item}
          <option value={item.id}>{item.label ?? item.id}</option>
        {/each}
      </select>
    </label>
      {#if desktop}
        <label class="check"><input type="checkbox" checked={snapshot.settings.call_diarize ?? true} disabled={busy}
          onchange={(event) => preferences({ call_diarize: event.currentTarget.checked })} />{words.callDiarize}</label>
      {/if}
    </section>
  {:else if section === 'dictationSetup'}
    <section>
      <DictationSettings disabled={server?.captureLocked} {api} {words} {snapshot} {refresh} />
    </section>
  {:else if section === 'calendars'}
    <section>
      <div><h2>{words.calendarConnections}</h2><p>{words.calendarDisconnectHint}</p></div>
      <CalendarPluginsSettings server={!!server} {api} {words} {refresh} {snapshot} />
    </section>
    <section>
      <label class="check"><input type="checkbox" checked={snapshot.settings.calendar_poll ?? true}
        onchange={(event) => preferences({ calendar_poll: event.currentTarget.checked })} />{words.calendarPoll}</label>
      {#if !snapshot.calendar_plugins?.length && (!server || server.web)}
        <div><Button onclick={() => openSection?.('plugins')}>{words.installStudioPlugin}</Button></div>
      {/if}
    </section>
  {:else if section === 'googleIntegration'}
    <section>
      <div class="form">
        {#if !server || server.web}
          {#if server?.web}
            <p>{words.archiveDriveHint}</p>
            <details class="extra" open={!snapshot.google_oauth_path}>
              <summary>{words.googleClientSettings}</summary>
              {@render googleClient()}
            </details>
          {:else if !snapshot.google_oauth_path}
            <p>{words.googleHint}</p>
            {@render googleClient()}
          {:else}
            <div class="row wrap spread">
              <small class="muted overflow">{snapshot.google_oauth_path}</small>
              <button type="button" class="text-link" onclick={() => openSection?.('advancedSettings')}>{words.googleClientSettings}</button>
            </div>
          {/if}
          {#if snapshot.authFailed}<p role="alert">{words.webOAuthError}</p>{/if}
          {#each snapshot.accounts as item (item.id)}
            <div class="row spread account-row">
              <div class="stack tight"><strong>{snapshot.settings.account_labels?.[item.id] || item.name}</strong><small class="muted">{item.email}</small>
                {#if item.needs_sign_in}<small>{words.googleSignInRequired}</small>{/if}
              </div>
              <div class="row wrap">
                {#if item.needs_sign_in}
                  <Button disabled={busy || snapshot.google_authorizing}
                    onclick={() => signInAgain ? signInAgain(item.id) : connect(item.id)}>{words.googleSignInAgain}</Button>
                {/if}
                <Button disabled={busy} onclick={() => void action(() => api.call('disconnect', { account: item.id }))}>
                  {words.disconnect}
                </Button>
              </div>
            </div>
          {/each}
          <label class="check"><input type="checkbox" bind:checked={fullDrive} />{words.fullDrive}</label>
          <div class="row wrap">
            <Button tone="primary" disabled={busy || snapshot.google_authorizing || Boolean(server && !snapshot.google_oauth_path)}
              onclick={() => connect()}><CalendarPlus />{words.addGoogleAccount}</Button>
          </div>
          {#if snapshot.google_authorizing}
            <div class="row wrap"><small role="status">{words.googleWaiting}</small>
              <Button disabled={busy} onclick={() => void action(() => api.call('cancelAuthorize'))}>{words.googleCancelSignIn}</Button>
            </div>
          {/if}
        {/if}
        {#if server && (!server.web || server.folder)}
          <div class="row spread account-row"><strong>Google Drive</strong>
            <span class="overflow">{server.folder || words.archiveOffline}</span>
          </div>
        {/if}
      </div>
    </section>
  {:else if section === 'destinations'}
    <section>
      <div class="form">
        {#each snapshot.destinations as item (item.id)}
          <div class="row spread account-row">
            <div class="stack tight"><strong>{item.label}</strong><small class="muted overflow">
              {snapshot.accounts.find((entry) => entry.id === item.account)?.email ?? item.folder}
            </small></div>
            <span class="pill">{item.kind === 'video' ? words.video : item.kind === 'summary' ? words.summaryTask : words.textFile}</span>
          </div>
        {/each}
        {#if !server || server.web}
          <div class="form-grid">
            <label class="field">{words.fileType}
              <select bind:value={kind}><option value="video">{words.video}</option>
                <option value="transcript">{words.textFile}</option>
                <option value="summary">{words.summaryTask}</option></select>
            </label>
            {#if snapshot.accounts.length}
              <label class="field">{words.account}
                <select bind:value={account} onchange={() => { available = []; folder = '' }}>
                  {#each snapshot.accounts as item}<option value={item.id}>{item.email}</option>{/each}
                </select>
              </label>
            {/if}
          </div>
          {#if snapshot.accounts.length}
            <label class="field">{words.folderLink}
              <input bind:value={folder} list="drive-folders" /><datalist id="drive-folders">
                {#each available as item}<option value={item.id}>{item.name}</option>{/each}
              </datalist>
            </label>
            {#if available.length}<label class="field">{words.chooseFolder}
              <select bind:value={folder}><option value="">{words.chooseFolder}</option>
                {#each available as item}<option value={item.id}>{item.name}</option>{/each}
              </select>
            </label>{/if}
          {/if}
          <div class="row wrap">
            {#if desktop}
              <Button disabled={busy} onclick={addLocal}><FolderPlus />{words.localFolder}</Button>
            {:else if !snapshot.accounts.length}
              <p class="muted">{words.webDestinationHint}</p>
              <Button onclick={() => openSection?.('googleIntegration')}>{words.googleIntegration}</Button>
            {/if}
            {#if snapshot.accounts.length}
              <Button disabled={busy} onclick={() => void action(async () => {
                available = await api.call('folders', { account })
              })}><HardDrive />{words.listFolders}</Button>
              <Button disabled={busy || !folder.trim()} onclick={addDrive}><Link2 />{words.driveFolder}</Button>
            {/if}
          </div>
        {:else}
          <div class="row spread account-row"><strong>{words.archive}</strong><span>{words.library}</span></div>
        {/if}
      </div>
    </section>
  {:else if section === 'paths'}
    <section>
      <div class="form overflow">
        {#if !server}
          <small class="muted">{words.recordingsPath} · {snapshot.paths.recordings}</small>
          <small class="muted">{words.outputsPath} · {snapshot.paths.outputs}</small>
          <small class="muted">{words.models} · {snapshot.paths.models}</small>
          <div class="form">
            <strong>{words.meetingFilesFolder}</strong>
            <small class="muted">{snapshot.settings.meeting_files_dir || words.meetingFilesHint}</small>
            <div class="row wrap">
              <Button disabled={busy} onclick={() => void action(async () => {
                const directory = await desktop?.choose('directory')
                if (directory) await api.call('preferences', { values: { meeting_files_dir: directory } })
              })}><FolderPlus />{words.chooseMeetingFilesFolder}</Button>
              {#if snapshot.settings.meeting_files_dir}
                <Button disabled={busy} onclick={() => preferences({ meeting_files_dir: '' })}>{words.clearMeetingFilesFolder}</Button>
              {/if}
            </div>
          </div>
        {:else}
          <strong>{words.archive} · {server.count}</strong>
          {#if server.web}
            <div class="row wrap spread">
              <span>{words.processingAddress}</span><strong class="overflow">{location.origin}</strong>
            </div>
            <p>{words.serverSyncHint}</p>
          {/if}
          <small class="muted">{(server.free / 1024 ** 3).toFixed(1)} {words.archiveFree}</small>
          <div class="row wrap">
            {#if server.openTrash}<Button onclick={server.openTrash}>{words.archiveTrash}</Button>{/if}
            <small class="muted">{words.archiveTrashHint}</small>
          </div>
          {#if server.web}<small class="muted">{words.webHistoryHint}</small>{/if}
        {/if}
        {#if desktop || server?.web}
          <div><Button disabled={busy} onclick={() => void action(async () => {
            const directory = await desktop?.choose('directory')
            if (directory || server?.web) {
              const count = await api.call<number>('importHistory', { directory })
              if (count) notice(words.historyImported + ' · ' + count)
            }
          })}><FolderPlus />{words.importHistory}</Button></div>
        {/if}
      </div>
    </section>
  {:else if section === 'serverSync'}
    {#if desktop}
      <ProcessingSettings {snapshot} {words} api={desktop} {notice} {refresh} />
    {:else}
      <section><p>{words.archiveLocalSettings}</p></section>
    {/if}
  {:else if section === 'advancedSettings' && desktop}
    <section>
      <h2>{words.googleClientSettings}</h2>
      {@render googleClient()}
    </section>
    <section>
      <div><h2>{words.chromeExtension}</h2><p>{words.browserCallSetup}</p></div>
      <div class="form">
        <p role="status" class="row chrome-status" class:connected={snapshot.chrome_connected}>
          <span class="connection-dot" aria-hidden="true"></span>
          {snapshot.chrome_connected ? words.chromeConnected : words.chromeWaiting}
        </p>
        {#if snapshot.extension_path}
          <div class="extension-path"><code>{snapshot.extension_path}</code></div>
        {/if}
        <div class="row wrap">
          <Button disabled={busy} onclick={() => void action(() => desktop!.extension('open'))}>
            <FolderPlus />{words.extension}
          </Button>
          <Button disabled={busy} onclick={() => void action(() => desktop!.extension('folder'), words.copied)}>
            {words.copyExtensionPath}
          </Button>
          <Button tone="primary" disabled={busy} onclick={() => void action(() => desktop!.extension('setup'), words.copied)}>
            <Copy />{words.copyKey}
          </Button>
        </div>
      </div>
    </section>
    <section>
      <div><h2>{words.mcp}</h2><p>{words.mcpHint}</p></div>
      <div><Button disabled={busy} onclick={() => void action(async () => {
        await navigator.clipboard.writeText(await desktop!.mcp())
      }, words.copied)}><Copy />{words.copyConfig}</Button></div>
    </section>
  {:else if section === 'diagnostics'}
    {#if desktop}
      <section><Diagnostics api={desktop} {words} {notice} /></section>
      <section>
        <label class="check"><input type="checkbox" checked={snapshot.dictation_trace ?? false} disabled={busy}
          onchange={(event) => void action(() => api.call('dictationTrace', { enabled: event.currentTarget.checked }))} />
          {words.dictationTrace}
        </label>
      </section>
    {:else if server?.web}
      <section><Diagnostics api={{ logs: () => api.call('diagnostics') }} {words} {notice} detail={words.serverDiagnostics} /></section>
      {#if journal}
        <section>
          <label class="check"><input type="checkbox" checked={journal.trace}
            onchange={event => journal.setTrace(event.currentTarget.checked)} />{words.dictationTrace}</label>
          <p>{words.tracePrivacy}</p>
          {#if journal.trace && journal.phrases.length}
            <textarea readonly rows="6" aria-label={words.dictationTrace} value={journal.phrases.join('\n')}></textarea>
          {/if}
        </section>
      {/if}
    {/if}
  {/if}
  {#if section === 'appearance' || section === 'calendars'}
    <datalist id="iana-zones">
      <option value="UTC"></option>
      {#each Intl.supportedValuesOf('timeZone') as zone}<option value={zone}></option>{/each}
    </datalist>
  {/if}
</div>

<style>
  .chrome-status { gap: 8px; margin: 0; align-items: center; }
  .connection-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }
  .connected .connection-dot { background: var(--success, #49a272); }
  .extension-path { overflow-wrap: anywhere; color: var(--muted); }
  .obs-test-error { color: var(--danger); overflow-wrap: anywhere; }
  .settings-rows { max-width: 860px; padding: 6px 24px 28px; }
  section, .extra { display: grid; gap: 13px; padding: 18px 0; min-width: 0; }
  section + section, .extra { border-top: 1px solid var(--line); }
  .extra summary { cursor: pointer; font-weight: 600; }
  .extra[open] summary { margin-bottom: 10px; }
  .extra p { margin-bottom: 12px; }
  .settings-rows p, .settings-rows :global(section > div > p) { color: var(--muted); line-height: 1.5; font-size: 13px; }
  .settings-rows :global(h2) { font-size: 16px; }
  .setting { display: grid; grid-template-columns: minmax(140px, 1fr) minmax(0, 1.25fr); align-items: center; gap: 16px; padding: 12px 0; }
  .setting + .setting { border-top: 1px solid var(--line); }
  .settings-rows :global(.check input) { flex-shrink: 0; }
  .account-row { padding: 8px 0; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
  .tight { gap: 3px; }
  .path-select { align-items: end; }
  .path-select label { flex: 1; }
  .overflow { overflow-wrap: anywhere; }
  @media (max-width: 820px) {
    .settings-rows { padding-inline: 14px; }
    .setting, .settings-rows :global(.form-grid) { grid-template-columns: minmax(0, 1fr); gap: 8px; }
    .settings-rows :global(.button) { max-width: 100%; white-space: normal; }
  }
</style>
