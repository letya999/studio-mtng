<script lang="ts">
  import { BrowserJournal } from '../../shared/browserJournal.svelte'
  import { getContext, onMount } from 'svelte'
  import type { Desktop, WorkspaceApi, Preferences } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import { playAudioTest } from '../../shared/audioOutput'
  import PcmProbe from './PcmProbe.svelte'

  let { api, words, settings, disabled = false, save, dictation = false }: {
    api: Desktop | WorkspaceApi; words: Words; settings: Preferences; disabled?: boolean; dictation?: boolean
    save: (values: Partial<Preferences>) => Promise<void>
  } = $props()
  const journal = getContext<BrowserJournal | undefined>(BrowserJournal)
  let devices = $state.raw<MediaDeviceInfo[]>([])
  let busy = $state(false)
  let problem = $state('')
  let outputStatus = $state('')
  let testing = $state(false)
  let probing = $state(false)
  const output = $derived(devices.find(device => device.kind === 'audiooutput'
    && device.deviceId === (settings.audio_output || 'default'))?.label)
  const input = $derived(devices.find(device => device.kind === 'audioinput'
    && device.deviceId === (settings.audio_input || 'default'))?.label)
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

  function testOutput() {
    void act(async () => {
      testing = true
      outputStatus = words.audioPlaying
      try {
        await playAudioTest(settings.audio_output ?? '', undefined, true)
        journal?.write('audio.test')
        outputStatus = words.audioPlayed
      } catch {
        outputStatus = ''
        journal?.write('audio.test', { reason: 'playback' }, true)
        throw new Error(words.audioOutputFailed)
      } finally { testing = false }
    })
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
      {@const current = key === 'audio_input' ? input : output}
      <label class="field">{words[label]}
        <select value={settings[key] ?? ''} disabled={busy || probing || disabled} onchange={(event) => {
          outputStatus = ''
          const selected = event.currentTarget.value
          void act(() => save({ [key]: selected }))
        }}>
          <option value="">{words.audioSystem}{!settings[key] && current ? ' · ' + current : ''}</option>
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
  <div class="row wrap">
    <Button disabled={busy || probing || disabled} onclick={testOutput}>{words.audioTestOutput}</Button>
    {#if outputStatus}<span class="small" role="status">{outputStatus}{output ? ' · ' + output : ''}</span>{/if}
  </div>
  {#if problem}<p role="alert">{problem}</p>{/if}
  {#key settings.audio_input}
    <PcmProbe {api} {words} dictionary={settings.dictation_dictionary} disabled={disabled || testing} bind:probing
      input={settings.audio_input ?? ''} output={settings.audio_output ?? ''} onDevices={() => void enumerate()}
      shortcut={dictation ? settings.dictation_hotkey : undefined} hold={settings.dictation_hold}
      autoCopy={dictation && settings.dictation_copy} signal={dictation && settings.dictation_signal} />
  {/key}
</div>

<style>
  .devices { min-width: 0; }
  .devices select { width: 100%; }
</style>
