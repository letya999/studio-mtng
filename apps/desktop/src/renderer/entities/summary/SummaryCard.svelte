<script lang="ts">
  import { Copy, Download, ExternalLink, FileText } from '@lucide/svelte'
  import type { MeetingSummary } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Markdown from '../../shared/ui/Markdown.svelte'
  let { summary, driveUrl, words, open, load, openLink, create, copy, download }: {
    summary?: MeetingSummary; driveUrl?: string | null; words: Words; open: () => void
    load: (id: string) => Promise<string>; openLink: (url: string) => void
    create?: () => void; copy?: (text: string) => void; download?: () => void
  } = $props()
  const documentView = $derived(Boolean(download))
  const id = $derived(summary?.available ? summary.id : '')
  const revision = $derived(summary?.available ? summary.updated_at : '')
  let text = $state('')
  let error = $state('')
  let loading = $state(false)

  $effect(() => {
    if (!id || !revision) { text = ''; loading = false; error = ''; return }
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
<section class="stack card" class:document={documentView}>
  <div class="row spread wrap"><h3 class="row">{#if !documentView}<FileText />{/if}{words.summaryHeading}</h3>
    <div class="row wrap">
      {#if summary?.available && documentView}
        {#if copy}<Button disabled={!text} onclick={() => copy(text)}><Copy />{words.copyDocument}</Button>{/if}
        <Button onclick={download}><Download />{words.download}</Button>
      {:else if summary?.available}<Button onclick={open}><ExternalLink />{words.openSummary}</Button>
      {:else if driveUrl}<Button onclick={() => openLink(driveUrl!)}><ExternalLink />{words.openInDrive}</Button>
      {:else if create && summary?.status !== 'running'}
        <Button tone="primary" onclick={create}>{summary?.status === 'failed' ? words.retry : words.sendSummary}</Button>
      {/if}
    </div>
  </div>
  {#if summary?.status === 'running'}
    <p class="small muted" role="status">{words.summaryRunning}</p>
  {:else if summary?.status === 'failed'}
    <p class="small overflow" role="status">{words.summaryFailed} · {summary.error}</p>
  {:else if !summary && !driveUrl}
    <p class="small muted">{words.summaryMissing}</p>
  {:else if !summary?.available && !driveUrl}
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
  .document { gap: 9px; border: 0; padding: 0; }
  .document h3 { font-size: 17px; }
  .document .body { border: 0; padding: 0; }
  .document .body :global(.markdown) { font-size: 14px; }
  .document .body :global(.markdown table) { display: table; width: 100%; table-layout: fixed; }
  .document .body :global(.markdown :is(th, td)) { border-width: 0 0 1px; background: transparent; }
</style>
