<script lang="ts">
  import { ExternalLink, FileText } from '@lucide/svelte'
  import type { MeetingSummary } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Markdown from '../../shared/ui/Markdown.svelte'
  let { summary, words, open, load, openLink }: {
    summary?: MeetingSummary; words: Words; open: () => void
    load: (id: string) => Promise<string>; openLink: (url: string) => void
  } = $props()
  const id = $derived(summary?.available ? summary.id : '')
  const revision = $derived(summary?.available ? summary.updated_at : '')
  let text = $state('')
  let error = $state('')
  let loading = $state(false)

  $effect(() => {
    if (!id || !revision) { text = ''; return }
    let active = true
    text = ''
    error = ''
    loading = true
    void load(id).then((markdown) => { if (active) text = markdown })
      .catch((reason: Error) => { if (active) error = reason.message })
      .finally(() => { if (active) loading = false })
    return () => { active = false }
  })
</script>
<section class="stack card">
  <div class="row spread wrap"><h3 class="row"><FileText />{words.summaryHeading}</h3>
    {#if summary?.available}<Button onclick={open}><ExternalLink />{words.openSummary}</Button>{/if}
  </div>
  {#if summary?.status === 'running'}
    <p class="small muted" role="status">{words.summaryRunning}</p>
  {:else if summary?.status === 'failed'}
    <p class="small overflow" role="status">{words.summaryFailed} · {summary.error}</p>
  {:else if !summary}
    <p class="small muted">{words.summaryMissing}</p>
  {:else if !summary.available}
    <p class="small muted">{words.summaryFileMissing}</p>
  {/if}
  {#if summary?.available}
    {#if loading}<p class="small muted" role="status">{words.markdownLoading}</p>
    {:else if error}<p class="small overflow" role="alert">{error}</p>
    {:else if text}<div class="body"><Markdown {text} {openLink} /></div>{/if}
  {/if}
</section>
<style>
  .card { gap: 7px; border: 1px solid var(--line); border-radius: 7px; padding: 10px 12px; }
  h3 { font-size: 13px; }
  .body { border-top: 1px solid var(--line); padding-block: 10px 4px; min-width: 0; }
</style>
