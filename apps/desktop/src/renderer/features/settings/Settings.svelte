<script lang="ts">
  import { CalendarPlus, Copy, FolderPlus, HardDrive, Link2, MonitorPlay, RefreshCw } from '@lucide/svelte'
  import type { Desktop, MediaKind, Snapshot, Theme } from '../../../shared/contracts'
  import { callClients } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import PcmProbe from './PcmProbe.svelte'
  import DictationSettings from './DictationSettings.svelte'
  import Diagnostics from './Diagnostics.svelte'
  import CalendarDriveSettings from './CalendarDriveSettings.svelte'
  import type { SettingsSection } from './sections'
  let { snapshot, words, api, notice, refresh, signInAgain, section }: {
    snapshot: Snapshot; words: Words; api: Desktop; notice: (text: string, error?: boolean) => void
    refresh: () => Promise<void>
    signInAgain: (account: string) => void
    section: SettingsSection
  } = $props()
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

  function connect() {
    void action(async () => {
      const url = await api.call<string>('authorize', { full_drive: fullDrive })
      try { await api.openLink(url) }
      catch (error) { await api.call('cancelAuthorize'); throw error }
    })
  }

  function chooseClient() {
    void action(async () => {
      const path = await api.choose('oauth')
      if (path) await api.call('setOAuthClient', { path })
    })
  }

  function preferences(values: Record<string, unknown>) {
    void action(() => api.call('preferences', { values }))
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

  function editCalendar(field: 'calendar_zones' | 'calendar_colors' | 'account_labels' | 'calendar_labels' | 'calendar_detectors', key: string, value: string) {
    const entries: Record<string, string> = { ...snapshot.settings[field] }
    if (value.trim()) entries[key] = value.trim()
    else delete entries[key]
    preferences({ [field]: entries })
  }

  function addLocal() {
    void action(async () => {
      const path = await api.choose('directory')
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

<div class="settings-rows">
  {#if section === 'appearance'}
  <section>
    <div><h2>{words.appearance}</h2></div>
    <div class="form form-grid">
      <label class="field">{words.language}
        <select value={snapshot.settings.locale ?? 'en'}
          onchange={(event) => preferences({ locale: event.currentTarget.value })}>
          <option value="en">English</option><option value="ru">Русский</option>
        </select>
      </label>
      <label class="field">{words.theme}
        <select value={snapshot.settings.theme ?? 'system'}
          onchange={(event) => preferences({ theme: event.currentTarget.value as Theme })}>
          <option value="system">{words.system}</option><option value="light">{words.light}</option>
          <option value="dark">{words.dark}</option>
        </select>
      </label>
      <label class="check"><input type="checkbox" checked={snapshot.settings.dictation_widget ?? false}
        onchange={(event) => preferences({ dictation_widget: event.currentTarget.checked })} />
        {words.dictationButton}
      </label>
    </div>
  </section>
  {/if}
  {#if section === 'dictationSetup'}
    <section><div><h2>{words.dictationSetup}</h2></div><DictationSettings {api} {words} {snapshot} {refresh} /></section>
  {/if}
  {#if section === 'recordingMode'}
  <section>
    <div><h2>{words.recordingMode}</h2><p>{words.captureHint}</p></div>
    <div class="form form-grid">
      <label class="field">{words.source}
        <select value={snapshot.settings.capture_backend ?? 'native'} disabled={snapshot.recording?.active}
          onchange={(event) => preferences({ capture_backend: event.currentTarget.value })}>
          <option value="native">{words.nativeSource}</option>
          <option value="obs">OBS Studio</option>
        </select>
      </label>
      {#if snapshot.settings.capture_backend !== 'obs'}
        <label class="field">{words.recordingMode}
          <select value={snapshot.settings.capture_mode ?? 'screen'} disabled={snapshot.recording?.active}
            onchange={(event) => preferences({ capture_mode: event.currentTarget.value })}>
            <option value="screen">{words.captureScreen}</option>
            <option value="microphone">{words.captureMicrophone}</option>
          </select>
        </label>
      {/if}
    </div>
  </section>
  <PcmProbe {api} {words} disabled={snapshot.recording?.active} input={snapshot.settings.audio_input ?? ''}
    output={snapshot.settings.audio_output ?? ''} />
  <section>
    <div><h2>{words.obsSetup}</h2><p>{words.obsHint}</p></div>
    <div class="form">
      <div class="row path-select">
        <label class="field">{words.obsPath}<input bind:value={obsPath} placeholder="OBS Studio" /></label>
        <Button disabled={busy} onclick={() => void action(async () => {
          obsPath = await api.choose('obs') ?? obsPath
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
          obsFiles = await api.choose('directory') ?? obsFiles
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
  {/if}
  {#if section === 'calendars'}
  <section>
    <div><h2>{words.timeZones}</h2><p>{words.calendarZoneHint}</p></div>
    <div class="form">
      <label class="field">{words.calendarZone}
        <input list="iana-zones" placeholder={words.systemZone}
          value={snapshot.settings.calendar_zone === 'local' ? '' : snapshot.settings.calendar_zone ?? ''}
          onchange={(event) => preferences({ calendar_zone: event.currentTarget.value.trim() || 'local' })} />
      </label>
      <datalist id="iana-zones">
        <option value="UTC"></option>
        {#each Intl.supportedValuesOf('timeZone') as zone}<option value={zone}></option>{/each}
      </datalist>
      <label class="check"><input type="checkbox" checked={snapshot.settings.calendar_poll ?? true}
        onchange={(event) => preferences({ calendar_poll: event.currentTarget.checked })} />{words.calendarPoll}</label>
    </div>
  </section>
  <section>
    <div><h2>{words.accountCalendars}</h2></div>
    <div class="form">
      {#each snapshot.accounts as provider (provider.id)}
        <details class="account-settings" open>
          <summary>{snapshot.settings.account_labels?.[provider.id] || provider.name}
            <small class="muted">{provider.email}</small></summary>
          <div class="form account-fields">
            <label class="field">{words.localName}
              <input disabled={busy} maxlength="120" placeholder={provider.name} value={snapshot.settings.account_labels?.[provider.id] ?? ''}
                onchange={(event) => editCalendar('account_labels', provider.id, event.currentTarget.value)} />
            </label>
            {#each snapshot.calendars.filter((item) => item.account === provider.id) as calendar (calendar.id)}
              {@const key = calendar.account + '/' + calendar.id}
              <div class="calendar-fields">
                <strong>{calendar.name}</strong>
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
                  <label class="field">{words.calendarDetector}
                    <select disabled={busy} value={snapshot.settings.calendar_detectors?.[key] ?? ''}
                      onchange={(event) => editCalendar('calendar_detectors', key, event.currentTarget.value)}>
                      <option value="">{words.clientDefault}</option>
                      <option value="off">{words.off}</option><option value="observe">{words.observe}</option>
                      <option value="auto">{words.auto}</option>
                    </select>
                  </label>
                </div>
                <div class="row wrap calendar-color">
                  <label class="row small muted">{words.calendarColor}
                    <input type="color" disabled={busy}
                      value={snapshot.settings.calendar_colors?.[key] ?? calendar.color}
                      onchange={(event) => editCalendar('calendar_colors', key, event.currentTarget.value)} />
                  </label>
                  {#if snapshot.settings.calendar_colors?.[key]}
                    <Button disabled={busy} onclick={() => editCalendar('calendar_colors', key, '')}>{words.resetCalendarColor}</Button>
                  {/if}
                </div>
                <CalendarDriveSettings value={snapshot.settings.calendar_drive?.[key]} destinations={snapshot.destinations}
                  accounts={snapshot.accounts} {words} {busy} save={(destination, kinds) => void action(() =>
                    api.call('calendarDrive', { calendar: key, destination, kinds }))} />
              </div>
            {/each}
          </div>
        </details>
      {:else}<p>{words.emptyCalendars}</p>{/each}
    </div>
  </section>
  {/if}
  {#if section === 'googleIntegration'}
  <section>
    <div><h2>{words.googleIntegration}</h2><p>{words.googleHint}</p></div>
    <div class="form">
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
      {#each snapshot.accounts as item (item.id)}
        <div class="row spread account-row">
          <div class="stack tight"><strong>{snapshot.settings.account_labels?.[item.id] || item.name}</strong><small class="muted">{item.email}</small>
            {#if item.needs_sign_in}<small>{words.googleSignInRequired}</small>{/if}
          </div>
          <div class="row wrap">
            {#if item.needs_sign_in}
              <Button disabled={busy || snapshot.google_authorizing}
                onclick={() => signInAgain(item.id)}>{words.googleSignInAgain}</Button>
            {/if}
            <Button disabled={busy} onclick={() => void action(() => api.call('disconnect', { account: item.id }))}>
              {words.disconnect}
            </Button>
          </div>
        </div>
      {/each}
      <label class="check"><input type="checkbox" bind:checked={fullDrive} />{words.fullDrive}</label>
      <div class="row wrap">
        <Button tone="primary" disabled={busy || snapshot.google_authorizing}
          onclick={connect}><CalendarPlus />{words.addGoogleAccount}</Button>
        {#if snapshot.accounts.length}
          <Button disabled={busy || snapshot.syncing} onclick={() => void action(() => api.call('sync'))}>
            <RefreshCw />{snapshot.syncing ? words.syncing : words.sync}
          </Button>
        {/if}
      </div>
      {#if snapshot.google_authorizing}
        <div class="row wrap"><small role="status">{words.googleWaiting}</small>
          <Button disabled={busy} onclick={() => void action(() => api.call('cancelAuthorize'))}>{words.googleCancelSignIn}</Button>
        </div>
      {/if}
    </div>
  </section>
  {/if}
  {#if section === 'destinations'}
  <section>
    <div><h2>{words.destinations}</h2></div>
    <div class="form">
      {#each snapshot.destinations as item (item.id)}
        <div class="row spread account-row">
          <div class="stack tight"><strong>{item.label}</strong><small class="muted overflow">
            {snapshot.accounts.find((entry) => entry.id === item.account)?.email ?? item.folder}
          </small></div>
          <span class="pill">{item.kind === 'video' ? words.video : item.kind === 'summary' ? words.summaryTask : words.textFile}</span>
        </div>
      {/each}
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
        <Button disabled={busy} onclick={addLocal}><FolderPlus />{words.localFolder}</Button>
        {#if snapshot.accounts.length}
          <Button disabled={busy} onclick={() => void action(async () => {
            available = await api.call('folders', { account })
          })}><HardDrive />{words.listFolders}</Button>
          <Button disabled={busy || !folder.trim()} onclick={addDrive}><Link2 />{words.driveFolder}</Button>
        {/if}
      </div>
    </div>
  </section>
  {/if}
  {#if section === 'advancedSettings'}
  <section>
    <div><h2>{words.detector}</h2><p>{words.detectorHint}</p></div>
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
      <label class="check"><input type="checkbox" checked={snapshot.settings.call_diarize ?? true} disabled={busy}
        onchange={(event) => preferences({ call_diarize: event.currentTarget.checked })} />{words.callDiarize}</label>
    </div>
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
        <Button disabled={busy} onclick={() => void action(() => api.extension('open'))}>
          <FolderPlus />{words.extension}
        </Button>
        <Button disabled={busy} onclick={() => void action(() => api.extension('folder'), words.copied)}>
          {words.copyExtensionPath}
        </Button>
        <Button tone="primary" disabled={busy} onclick={() => void action(() => api.extension('setup'), words.copied)}>
          <Copy />{words.copyKey}
        </Button>
      </div>
    </div>
  </section>
  {/if}
  {#if section === 'paths'}
  <section>
    <div><h2>{words.paths}</h2></div>
    <div class="form overflow">
      <small class="muted">{words.recordingsPath} · {snapshot.paths.recordings}</small>
      <small class="muted">{words.outputsPath} · {snapshot.paths.outputs}</small>
      <small class="muted">{words.models} · {snapshot.paths.models}</small>
      <div class="form">
        <strong>{words.meetingFilesFolder}</strong>
        <small class="muted">{snapshot.settings.meeting_files_dir || words.meetingFilesHint}</small>
        <div class="row wrap">
          <Button disabled={busy} onclick={() => void action(async () => {
            const directory = await api.choose('directory')
            if (directory) await api.call('preferences', { values: { meeting_files_dir: directory } })
          })}><FolderPlus />{words.chooseMeetingFilesFolder}</Button>
          {#if snapshot.settings.meeting_files_dir}
            <Button disabled={busy} onclick={() => preferences({ meeting_files_dir: '' })}>{words.clearMeetingFilesFolder}</Button>
          {/if}
        </div>
      </div>
      <div><Button disabled={busy} onclick={() => void action(async () => {
        const directory = await api.choose('directory')
        if (directory) {
          const count = await api.call<number>('importHistory', { directory })
          notice(words.historyImported + ' · ' + count)
        }
      })}><FolderPlus />{words.importHistory}</Button></div>
    </div>
  </section>
  {/if}
  {#if section === 'advancedSettings'}
  <section>
    <div><h2>{words.mcp}</h2><p>{words.mcpHint}</p></div>
    <div><Button disabled={busy} onclick={() => void action(async () => {
      await navigator.clipboard.writeText(await api.mcp())
    }, words.copied)}><Copy />{words.copyConfig}</Button></div>
  </section>
  <section><Diagnostics {api} {words} {notice} /></section>
  <section>
    <label class="check"><input type="checkbox" checked={snapshot.dictation_trace ?? false} disabled={busy}
      onchange={(event) => void action(() => api.call('dictationTrace', { enabled: event.currentTarget.checked }))} />
      {words.dictationTrace}
    </label>
  </section>
  {/if}
</div>

<style>
  .chrome-status { gap: 8px; margin: 0; align-items: center; }
  .connection-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }
  .connected .connection-dot { background: var(--success, #49a272); }
  .extension-path { overflow-wrap: anywhere; color: var(--muted); }
  .obs-test-error { color: var(--danger); overflow-wrap: anywhere; }
  .settings-rows { max-width: 1050px; padding: 0 26px 30px; }
  section, :global(.settings-pcm-probe) { display: grid; grid-template-columns: minmax(175px, .8fr) minmax(330px, 1.3fr); gap: 27px; align-items: start; padding: 23px 0; border-bottom: 1px solid var(--line); }
  section p { color: var(--muted); line-height: 1.55; margin-top: 6px; max-width: 285px; font-size: 13px; }
  section h2 { font-size: 16px; }
  .account-row { padding: 8px 0; border-bottom: 1px solid var(--line); }
  .tight { gap: 3px; }
  .account-settings { border: 1px solid var(--line); border-radius: 7px; }
  .account-settings summary { padding: 9px 12px; cursor: pointer; font-weight: 620; overflow-wrap: anywhere; }
  .account-settings summary small { font-weight: 400; margin-left: 8px; }
  .account-fields { padding: 0 12px 12px; }
  .calendar-fields { border-top: 1px solid var(--line); padding-top: 8px; }
  .calendar-fields strong { display: block; margin-bottom: 6px; overflow-wrap: anywhere; }
  .calendar-color { margin-top: 8px; }
  .calendar-color input { width: 38px; height: 30px; padding: 2px 4px; }
  .path-select { align-items: end; }
  .path-select label { flex: 1; }
  @media (max-width: 820px) { section, :global(.settings-pcm-probe) { grid-template-columns: minmax(0, 1fr); gap: 12px; } }
</style>
