<script lang="ts">
  import type { Snippet } from 'svelte'
  import { Captions, Inbox, Search } from '@lucide/svelte'
  import type { Job, Locale, Snapshot, Task } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import TagPicker from '../../entities/recording/TagPicker.svelte'
  import { tagKey } from '../../entities/recording/tagSelection'
  import { dayKey } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'

  let { section, entries, options, snapshot, locale, words, localLabel, localCalendarKey, zone,
    query = $bindable(''), from = $bindable(''), to = $bindable(''), filterCalendar = $bindable(''),
    selectedTags = $bindable([]), row, extras, children, detail = false, mobile = false }: {
    section: 'inbox' | 'library'; entries: { job: Job; task?: Task }[]; options: string[]
    snapshot: Snapshot; words: Words; locale: Locale; localLabel?: string; localCalendarKey: string; zone?: string
    query?: string; from?: string; to?: string; selectedTags?: string[]; filterCalendar?: string
    row: Snippet<[Job, Task | undefined, 'library' | 'inbox']>; extras?: Snippet; children: Snippet; detail?: boolean; mobile?: boolean
  } = $props()
  const selectedTagKeys = $derived(selectedTags.map(tagKey))
  const visible = $derived(entries.filter(({ job }) => {
    if (!job.title.toLocaleLowerCase(locale).includes(query.toLocaleLowerCase(locale))) return false
    if (section === 'inbox') return true
    const key = dayKey(new Date(job.started), zone)
    if (from && key < from || to && key > to) return false
    const event = snapshot.events.find((item) => item.id === job.event_key)
    const tags = new Set((snapshot.recording_tags?.[job.id] ?? []).map(tagKey))
    if (selectedTagKeys.some((key) => !tags.has(key))) return false
    const calendar = event ? event.account + '/' + event.calendar
      : job.origin === 'archive' || ['file', 'native'].includes(job.origin) && !job.event_key ? localCalendarKey : ''
    return !filterCalendar || calendar === filterCalendar
  }))
</script>

<div class="split" class:detail class:mobile>
  <div class="items">
    {#if section === 'library' || mobile}
      <div class="filters form">
        <label class="field search"><Search /><input bind:value={query} aria-label={words.searchTitle} placeholder={words.searchTitle} /></label>
        {#if section === 'library'}
        <TagPicker options={options} value={selectedTags} {words} label={words.filterByTags}
          colors={snapshot.tag_colors} change={(tags) => { selectedTags = tags }} />
        <label class="field">{words.calendar}<select bind:value={filterCalendar}>
          <option value="">{words.allCalendars}</option>
          {#if localLabel}<option value={localCalendarKey}>{localLabel}</option>{/if}
          {#each snapshot.calendars as item}
            {@const key = item.account + '/' + item.id}
            <option value={key}>{snapshot.settings.calendar_labels?.[key] || item.name}</option>
          {/each}
        </select></label>
        <div class="form-grid">
          <label class="field">{words.dateFrom}<input type="date" bind:value={from} /></label>
          <label class="field">{words.dateTo}<input type="date" bind:value={to} /></label>
        </div>
        {@render extras?.()}
        {/if}
      </div>
    {/if}
    {#each visible as entry (entry.task?.id ?? entry.job.id)}
      {@render row(entry.job, entry.task, section)}
    {:else}
      <div class="empty">
        {#if section === 'inbox'}<Inbox />{:else}<Captions />{/if}
        <h2>{section === 'inbox' ? words.noInbox : words.noArchive}</h2>
        <p>{section === 'inbox' ? words.noInboxDetail
          : selectedTags.length ? words.noRecordingTagMatches : words.noArchiveDetail}</p>
        {#if section === 'library' && selectedTags.length}
          <Button onclick={() => { selectedTags = [] }}>{words.eraseSelection}</Button>
        {/if}
      </div>
    {/each}
  </div>
  <div class="item-detail">{@render children()}</div>
</div>

<style>
  .split { flex: 1; min-height: 0; margin: 0 17px 15px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); overflow: auto; }
  .split { display: grid; grid-template-columns: minmax(235px, 300px) minmax(0, 1fr); overflow: hidden; }
  .items { border-right: 1px solid var(--line); overflow: auto; padding: 8px 0; }
  .item-detail { overflow: auto; }
  .filters { padding: 7px 11px 13px; border-bottom: 1px solid var(--line); }
  .search { position: relative; }
  .search :global(svg) { position: absolute; left: 8px; top: 8px; }
  .search input { padding-left: 29px; }
  @media(max-width: 935px) {
    .split.mobile { grid-template-columns: minmax(0,1fr); margin: 0 9px 10px; }
    .mobile.detail .items, .mobile:not(.detail) .item-detail { display: none; }
  }
</style>
