<script lang="ts">
  import type { Desktop, Snapshot } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'

  let { snapshot, words, api, notice, refresh }: {
    snapshot: Snapshot; words: Words; api: Desktop; notice: (message: string, error?: boolean) => void
    refresh: () => Promise<void>
  } = $props()

  let enabled = $state(false)
  let url = $state('')
  let token = $state('')
  let video = $state(false)
  let days = $state(0)
  let live = $state(false)
  let busy = $state(false)
  let initialized = false
  $effect(() => {
    if (initialized || !snapshot.version) return
    initialized = true
    const target = snapshot.settings.processing
    enabled = Boolean(target?.url)
    url = target?.url ?? ''
    video = target?.video ?? false
    days = target?.days ?? 0
    live = target?.live ?? false
  })

  async function save() {
    busy = true
    try {
      await api.call('configureProcessing', enabled
        ? { url: url.trim(), token, video, days: video ? days : 0, live } : {})
      token = ''
      await refresh()
      notice(words.processingSaved)
    } catch (error) { notice((error as Error).message, true) }
    finally { busy = false }
  }
</script>

<section>
  <div><h2>{words.processingPlace}</h2><p>{words.processingHint}</p></div>
  <fieldset class="form" disabled={busy || snapshot.recording?.active}>
    <label class="field">{words.processingMode}
      <select bind:value={enabled}>
        <option value={false}>{words.processHere}</option>
        <option value={true}>{words.processOnServer}</option>
      </select>
    </label>
    {#if enabled}
      <div class="form-grid">
        <label class="field">{words.processingAddress}
          <input type="url" bind:value={url} placeholder="https://studio.example.org" />
        </label>
        <label class="field">{words.processingKey}
          <input type="password" autocomplete="new-password" bind:value={token} maxlength="256" />
        </label>
      </div>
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
    {/if}
    <div class="row">
      <Button disabled={busy || (enabled && (!url.trim() || (video && (!Number.isInteger(days) || days < 0 || days > 365))))}
        onclick={save}>{enabled ? words.processingVerify : words.save}</Button>
    </div>
  </fieldset>
</section>

<style>
  fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
</style>
