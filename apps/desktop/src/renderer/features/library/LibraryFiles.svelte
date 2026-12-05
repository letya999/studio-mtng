<script lang="ts">
  import { FolderOpen, HardDrive } from '@lucide/svelte'
  import type { Destination, MediaKind, Transcript } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import FileLocationRow from './FileLocationRow.svelte'

  type Location = 'source' | 'result' | 'summary'
  let { content, destinations, words, reveal, openExport, openLink, exportFiles }: {
    content: Transcript; destinations: Destination[]; words: Words
    reveal: (kind: Location) => void; openExport: (destination: string) => void
    openLink: (url: string) => void; exportFiles: () => void
  } = $props()
  const job = $derived(content.job)
  const labels = $derived({ video: words.meetingAudio, transcript: words.transcript, summary: words.summaryTask })
  const originals = $derived([
    { kind: 'video' as const, location: 'source' as const, path: job.video_path ?? (content.source_available ? job.source : undefined) },
    { kind: 'transcript' as const, location: 'result' as const, path: job.transcript_path ?? job.result },
    { kind: 'summary' as const, location: 'summary' as const, path: job.summary_path },
  ])
  const local = $derived(content.exports.filter((item) => item.path && !originals.some((file) => file.path === item.path)))
  const cloud = $derived.by(() => {
    const copies = content.exports.filter((item) => item.url)
    if (job.video_url && !copies.some((item) => item.url === job.video_url)) {
      return [...copies, { kind: 'video' as const, url: job.video_url, destination: '' }]
    }
    return copies
  })

  function basename(path: string) { return path.split(/[\\/]/).at(-1) || path }
  function label(kind: MediaKind, name?: string) { return name ? labels[kind] + ' · ' + name : labels[kind] }
</script>

<section class="locations" aria-label={words.onThisComputer}>
  <header class="row spread wrap">
    <h3 class="row"><HardDrive />{words.onThisComputer}</h3>
    <Button onclick={exportFiles}><FolderOpen />{words.exportFiles}</Button>
  </header>
  {#each originals as file (file.kind)}
    {#if file.path}
      <FileLocationRow kind={file.kind} label={label(file.kind, basename(file.path))} detail={file.path}
        {words} open={() => reveal(file.location)} />
    {/if}
  {/each}
  {#each local as file (file.destination)}
    {#if file.path}
      <FileLocationRow kind={file.kind} label={label(file.kind, basename(file.path))} detail={file.path}
        {words} open={() => openExport(file.destination)} />
    {/if}
  {/each}
  {#if !originals.some((file) => file.path) && !local.length}<p class="muted">{words.noLocalFiles}</p>{/if}
</section>
<section class="locations" aria-label={words.drive}>
  <header><h3>{words.drive}</h3></header>
  {#each cloud as file (file.destination || file.url)}
    <FileLocationRow kind={file.kind} label={label(file.kind, 'name' in file ? file.name : undefined)}
      detail={destinations.find((folder) => folder.id === file.destination)?.label}
      {words} cloud open={() => { if (file.url) openLink(file.url) }} />
  {:else}
    <p class="muted">{words.noDriveCopies}</p>
  {/each}
</section>

<style>
  .locations + .locations { margin-top: 20px; }
  header { min-height: 36px; padding-bottom: 4px; border-bottom: 1px solid var(--line); }
  h3 { font-size: 15px; }
  p { padding-block: 9px; }
</style>
