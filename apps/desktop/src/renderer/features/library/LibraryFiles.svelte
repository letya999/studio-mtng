<script lang="ts">
  import { FolderOpen, HardDrive } from '@lucide/svelte'
  import type { Snippet } from 'svelte'
  import type { Account, Destination, MediaKind, Transcript } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import FileLocationRow from './FileLocationRow.svelte'

  type Location = 'source' | 'result' | 'summary'
  let { content, destinations, accounts = [], progress = [], words, reveal, openExport, openLink,
    exportFiles, moveOriginal, updateDrive, calendarDrive }: {
    content: Transcript; destinations: Destination[]; words: Words
    accounts?: Account[]; progress?: { destination: string; progress: number }[]
    reveal: (kind: Location) => void; openExport: (destination: string) => void
    openLink: (url: string) => void; exportFiles: () => void; moveOriginal?: (kind: MediaKind) => void
    updateDrive?: (kind: MediaKind, destination: string) => void; calendarDrive?: Snippet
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
    const copies = content.exports.filter((item) => item.url || destinations.some((folder) =>
      folder.type === 'drive' && folder.id === item.destination))
    for (const upload of progress) {
      const folder = destinations.find((item) => item.type === 'drive' && item.id === upload.destination)
      if (folder && !copies.some((copy) => copy.destination === folder.id)) {
        copies.push({ kind: folder.kind, destination: folder.id })
      }
    }
    if (job.video_url && !copies.some((item) => item.url === job.video_url)) {
      copies.push({ kind: 'video', url: job.video_url, destination: '' })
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
        {words} open={() => reveal(file.location)} move={moveOriginal ? () => moveOriginal(file.kind) : undefined} />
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
  {@render calendarDrive?.()}
  {#each cloud as file (file.destination || file.url)}
    {@const folder = destinations.find((folder) => folder.id === file.destination)}
    {@const uploading = progress.find((item) => item.destination === file.destination)?.progress}
    {@const status = uploading === undefined ? [file.stale ? words.driveCopyStale : '',
      file.pending ? words.driveResume : '', file.error].filter(Boolean).join(' · ') : ''}
    <FileLocationRow kind={file.kind} label={label(file.kind, file.name)} {status} stale={file.stale} progress={uploading}
      detail={[folder?.label, accounts.find((account) => account.id === folder?.account)?.email].filter(Boolean).join(' · ')}
      {words} cloud open={file.url ? () => openLink(file.url!) : undefined}
      retry={folder && updateDrive && uploading === undefined && (file.stale || file.error || file.pending)
        ? () => updateDrive(file.kind, file.destination) : undefined} />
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
