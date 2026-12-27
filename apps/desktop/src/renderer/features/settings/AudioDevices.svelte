<script lang="ts">
  import { onMount } from 'svelte'
  import type { Desktop, WorkspaceApi, Preferences } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import { playAudioTest } from '../../shared/audioOutput'
  import PcmProbe from './PcmProbe.svelte'

  let { api, words, settings, disabled = false, save }: {
    api: Desktop | WorkspaceApi; words: Words; settings: Preferences; disabled?: boolean
    save: (values: Partial<Preferences>) => Promise<void>
  } = $props()
  let devices = $state.raw<MediaDeviceInfo[]>([])
  let busy = $state(false)
  let problem = $state('')
  const groups = [['audio_input', 'audioinput', 'audioInput'], ['audio_output', 'audiooutput', 'audioOutput']] as const

  async function enumerate() {
    if (!navigator.mediaDevices) return
    try { devices = await navigator.mediaDevices.enumerateDevices() }
    catch { problem = words.audioUnavailable }
  }

  async function act(task: () => Promise<void>) {
    busy = true
    problem = ''
    try { await task() }
    catch (error) { problem = (error as Error).message }
    finally { busy = false }
  }

  onMount(() => {
    void enumerate()
    navigator.mediaDevices?.addEventListener('devicechange', enumerate)
    return () => navigator.mediaDevices?.removeEventListener('devicechange', enumerate)
  })
</script>

<div class="stack devices">
  <div class="form form-grid">
    {#each groups as [key, kind, label] (key)}
      {@const list = devices.filter((device) => device.kind === kind && device.deviceId &&
        device.deviceId !== 'default' && device.deviceId !== 'communications')}
      <label class="field">{words[label]}
        <select value={settings[key] ?? ''} disabled={busy || disabled} onchange={(event) => {
          const selected = event.currentTarget.value
          void act(() => save({ [key]: selected }))
        }}>
          <option value="">{words.audioSystem}</option>
          {#if settings[key] && !list.some((device) => device.deviceId === settings[key])}
            <option value={settings[key]}>{words.audioUnavailable}</option>
          {/if}
          {#each list as device, index (device.deviceId)}
            <option value={device.deviceId}>{device.label || words[label] + ' ' + (index + 1)}</option>
          {/each}
        </select>
      </label>
    {/each}
  </div>
  <div class="row"><Button disabled={busy} onclick={() => void act(() => playAudioTest(settings.audio_output ?? ''))}>{words.audioTestOutput}</Button></div>
  {#if problem}<p role="alert">{problem}</p>{/if}
  <PcmProbe {api} {words} dictionary={settings.dictation_dictionary} {disabled} input={settings.audio_input ?? ''} output={settings.audio_output ?? ''}
    onDevices={() => void enumerate()} />
</div>

<style>
  .devices { min-width: 0; }
  .devices select { width: 100%; }
</style>
