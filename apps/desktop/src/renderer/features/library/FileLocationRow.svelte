<script lang="ts">
  import { ExternalLink, FileAudio, FileText, FolderOpen } from '@lucide/svelte'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  let { label, detail, kind, words, cloud = false, open }: {
    label: string; detail?: string; kind: 'video' | 'transcript' | 'summary'; words: Words; cloud?: boolean; open?: () => void
  } = $props()
</script>

<div class="file">
  {#if kind === 'video'}<FileAudio />{:else}<FileText />{/if}
  <div class="file-text">
    <strong>{label}</strong>
    {#if detail}<small class="muted">{detail}</small>{/if}
  </div>
  {#if open}
    <Button onclick={open}>
      {#if cloud}{words.openInDrive}<ExternalLink />{:else}<FolderOpen />{words.showFileFolder}{/if}
    </Button>
  {/if}
</div>

<style>
  .file { display: grid; grid-template-columns: 20px minmax(0, 1fr) auto; align-items: center; gap: 10px;
    min-height: 49px; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .file > :global(svg) { color: var(--muted); }
  .file-text { display: grid; gap: 3px; min-width: 0; overflow-wrap: anywhere; }
  .file strong { font-size: 13px; font-weight: 570; }
</style>
