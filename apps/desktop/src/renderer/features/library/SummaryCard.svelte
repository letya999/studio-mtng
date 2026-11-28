<script lang="ts">
  import { ExternalLink, FileText } from '@lucide/svelte'
  import type { MeetingSummary } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  let { summary, words, open }: { summary?: MeetingSummary; words: Words; open: () => void } = $props()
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
  {#if summary?.available}<p class="small muted overflow">{summary.path}</p>{/if}
</section>
<style>
  .card { gap: 7px; border: 1px solid var(--line); border-radius: 7px; padding: 10px 12px; }
  h3 { font-size: 13px; }
</style>
