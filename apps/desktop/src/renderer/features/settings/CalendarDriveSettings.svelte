<script lang="ts">
  import type { Account, CalendarDrive, Destination, MediaKind } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'

  let { value, destinations, accounts, busy = false, words, save }: {
    value?: CalendarDrive; destinations: Destination[]; accounts: Account[]; busy?: boolean; words: Words
    save: (destination: string, kinds: MediaKind[]) => void
  } = $props()
  const folders = $derived(destinations.filter((item) => item.type === 'drive'))
  const unique = $derived(folders.filter((folder, index) => folders.findIndex((item) =>
    item.account === folder.account && item.folder === folder.folder) === index))
  const savedFolder = $derived(folders.find((item) => item.id === value?.folder))
  const savedId = $derived(unique.find((item) => item.account === savedFolder?.account
    && item.folder === savedFolder?.folder)?.id ?? '')
  const kinds = ['video', 'transcript', 'summary'] as const
  const labels = $derived({ video: words.meetingAudio, transcript: words.transcript, summary: words.summaryTask })
  let destination = $state('')
  let selected = $state<MediaKind[]>([])
  let lastSaved = ''
  $effect(() => {
    const materialKinds = kinds.filter((kind) => value?.destinations[kind])
    const checksum = [savedId, ...materialKinds].join('/')
    if (lastSaved === checksum) return
    lastSaved = checksum
    destination = savedId
    selected = materialKinds
  })
</script>

{#if unique.length}
  <form class="form" onsubmit={(event) => { event.preventDefault(); save(destination, selected) }}>
    <label class="field">{words.calendarDrive}
      <select bind:value={destination} disabled={busy}>
        <option value="">{words.noCalendarDrive}</option>
        {#each unique as folder (folder.id)}
          <option value={folder.id}>{folder.label} · {accounts.find((account) => account.id === folder.account)?.email ?? folder.account}</option>
        {/each}
      </select>
    </label>
    {#if destination}
      <div class="row wrap">
        {#each kinds as kind}
          <label class="check"><input type="checkbox" value={kind} bind:group={selected} disabled={busy} />{labels[kind]}</label>
        {/each}
      </div>
    {/if}
    {#if destination || savedId}
      <div><Button type="submit" disabled={busy || Boolean(destination && !selected.length)}>{words.save}</Button></div>
    {/if}
  </form>
{/if}
