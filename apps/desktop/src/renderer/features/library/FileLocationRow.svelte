<script lang="ts">
  import { ExternalLink, FileAudio, FileText, FolderOpen } from '@lucide/svelte'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  let { label, detail, kind, words, cloud = false, open, move, status, progress, retry, stale = false }: {
    label: string; detail?: string; kind: 'video' | 'transcript' | 'summary'; words: Words; cloud?: boolean
    open?: () => void; move?: () => void; status?: string; progress?: number; retry?: () => void; stale?: boolean
  } = $props()
</script>

<div class="file">
  {#if kind === 'video'}<FileAudio />{:else}<FileText />{/if}
  <div class="file-text">
    <strong>{label}</strong>
    {#if detail}<small class="muted">{detail}</small>{/if}
    {#if status}<small class="muted" role="status">{status}</small>{/if}
    {#if progress !== undefined}<progress value={progress} max="1" aria-label={words.exporting}></progress>{/if}
  </div>
  {#if open || move || retry}
    <div class="row wrap">
      {#if open}<Button onclick={open}>
        {#if cloud}{words.openInDrive}<ExternalLink />{:else}<FolderOpen />{words.showFileFolder}{/if}
      </Button>{/if}
      {#if move}<Button onclick={move}>{words.moveOriginal}</Button>{/if}
      {#if retry}<Button onclick={retry}>{stale ? words.driveUpdate : words.driveRetry}</Button>{/if}
    </div>
  {/if}
</div>

<style>
  .file { display: grid; grid-template-columns: 20px minmax(0, 1fr) auto; align-items: center; gap: 10px;
    min-height: 49px; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .file > :global(svg) { color: var(--muted); }
  .file-text { display: grid; gap: 3px; min-width: 0; overflow-wrap: anywhere; }
  .file strong { font-size: 13px; font-weight: 570; }
  @container (max-width: 490px) {
    .file > .row { grid-column: 2 / -1; }
  }
</style>
