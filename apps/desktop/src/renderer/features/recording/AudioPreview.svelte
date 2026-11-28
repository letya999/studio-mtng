<script lang="ts">
  import { Play } from '@lucide/svelte'
  import type { Desktop } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'

  let { api, id, track, words }: {
    api: Desktop; id: string; track?: number; words: Words
  } = $props()
  let busy = $state(false)
  let preview = $state<{ url: string; audible: boolean }>()
  let error = $state('')

  async function prepare() {
    preview = undefined
    error = ''
    busy = true
    try {
      const result = await api.call<{ audible: boolean }>('preview', { id, track })
      preview = { url: `studio-media://${id}/preview?v=${Date.now()}`, audible: result.audible }
    } catch (cause) {
      error = (cause as Error).message
    } finally {
      busy = false
    }
  }
</script>

<div class="stack">
  {#if !preview || error}
    <div><Button disabled={busy} onclick={() => void prepare()}><Play />
      {busy ? words.previewBusy : words.previewAudio}</Button></div>
  {/if}
  {#if preview && !error}
    <AudioPlayer src={preview.url} {words} onError={() => { error = words.playerError }} />
    {#if !preview.audible}<p role="status">{words.silentPreview}</p>{/if}
  {/if}
  {#if error}<p class="overflow" role="alert">{error}</p>{/if}
</div>
