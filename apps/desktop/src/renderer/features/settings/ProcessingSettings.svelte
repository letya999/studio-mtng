<script lang="ts">
  import type { Desktop, Snapshot } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'

  let { snapshot, words, api, notice, refresh }: {
    snapshot: Snapshot; words: Words; api: Desktop; notice: (message: string, error?: boolean) => void
    refresh: () => Promise<void>
  } = $props()

  let mode = $state<'local' | 'text' | 'server'>('local')
  const enabled = $derived(mode !== 'local')
  let url = $state('')
  let username = $state('')
  let password = $state('')
  const saved = $derived(Boolean(username.trim()) && username.trim() === snapshot.settings.processing?.username
    && url.trim() === snapshot.settings.processing?.url)
  const missingLogin = $derived(!url.trim() || !username.trim() || (!password && !saved)
    || (password.length > 0 && [...password].length < 15))
  let video = $state(false)
  let days = $state(0)
  let live = $state(false)
  let archive = $state(false)
  let busy = $state(false)
  let initialized = false
  $effect(() => {
    if (initialized || !snapshot.version) return
    initialized = true
    const target = snapshot.settings.processing
    mode = target?.text_only ? 'text' : target?.url ? 'server' : 'local'
    url = target?.url ?? ''
    username = target?.username ?? ''
    video = target?.video ?? false
    days = target?.days ?? 0
    live = target?.live ?? false
    archive = target?.archive ?? false
  })

  async function save() {
    busy = true
    try {
      const account = { url: url.trim(), username: username.trim(), password }
      await api.call('configureProcessing', mode === 'text'
        ? { ...account, text_only: true, archive: true }
        : enabled ? { ...account, video, days: video ? days : 0, live, archive } : {})
      password = ''
      await refresh()
      notice(words.processingSaved)
    } catch (error) {
      const message = (error as Error).message
      notice(message.includes('server username and password') ? words.processingLoginError
        : message.includes('server certificate') ? words.processingCertError : message, true)
    }
    finally { busy = false }
  }
</script>

<section>
  <p class="muted small">{words.processingHint}</p>
  <fieldset class="form" disabled={busy || snapshot.recording?.active}>
    <label class="field">{words.processingMode}
      <select bind:value={mode}>
        <option value="local">{words.processHere}</option>
        <option value="text">{words.processLocalSync}</option>
        <option value="server">{words.processOnServer}</option>
      </select>
    </label>
    {#if enabled}
      <label class="field">{words.processingAddress}
        <input type="url" bind:value={url} placeholder="https://studio.example.org" oninput={() => password = ''} />
      </label>
      <div class="form-grid">
        <label class="field">{words.processingUsername}
          <input autocomplete="username" bind:value={username} maxlength="80" oninput={() => password = ''} />
        </label>
        <label class="field">{words.processingPassword}
          <input type="password" autocomplete="current-password" bind:value={password} maxlength="256"
            placeholder={saved ? words.processingSavedPassword : words.processingNewPassword} />
        </label>
      </div>
      {#if mode === 'server'}
      <label class="check"><input type="checkbox" bind:checked={archive} />{words.archiveEnable}</label>
      <label class="field">{words.processingFiles}
        <select bind:value={video}>
          <option value={false}>{words.processingAudio}</option>
          <option value={true}>{words.processingVideo}</option>
        </select>
      </label>
      {#if video}
        <label class="field">{words.processingDays}
          <input type="number" min="0" max="365" step="1" bind:value={days} />
        </label>
        <small class="muted">{words.processingCleanup}</small>
      {/if}
      {#if snapshot.settings.capture_backend !== 'obs' && snapshot.settings.meeting_live !== false}
        <label class="check"><input type="checkbox" bind:checked={live} />{words.processingLive}</label>
      {/if}
      {:else}
        <p class="muted">{words.textSyncHint}</p>
      {/if}
    {/if}
    <div class="row">
      <Button disabled={busy || (enabled && (missingLogin || (mode === 'server' && video && (!Number.isInteger(days) || days < 0 || days > 365))))}
        onclick={save}>{enabled ? (saved ? words.processingVerify : words.processingSignIn) : words.save}</Button>
    </div>
  </fieldset>
</section>

<style>
  section { display: grid; gap: 16px; padding-top: 18px; }
  fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
</style>
