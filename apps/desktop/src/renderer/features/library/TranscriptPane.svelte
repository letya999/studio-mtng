<script lang="ts">
  import { ChevronRight, Download, Play, Search, SlidersHorizontal } from '@lucide/svelte'
  import type { AttendeeContact, Person, Segment } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import TranscriptSegment from './TranscriptSegment.svelte'
  import SpeakerPicker from './SpeakerPicker.svelte'
  import { speakerChoices, type SpeakerChoice, type SpeakerOption } from './speakerChoices'

  let { segments, words, speakers, people, contacts = [], suggestions = {}, canPlay, editable,
    activeIndex, playing = false, review, speakerName, play, saveText, assign, assignGroup, download,
    separationSettings }: {
    segments: Segment[]; words: Words; speakers: { id: string; name: string }[]; people: Person[]
    contacts?: AttendeeContact[]; suggestions?: Record<string, string>
    canPlay: boolean; editable: boolean; activeIndex?: number; playing?: boolean; review?: number
    speakerName: (line: Segment) => string
    play: (line: Segment, index: number) => void; saveText: (line: Segment, index: number, text: string) => Promise<void>
    assign: (line: Segment, index: number, choice: SpeakerChoice) => Promise<void>
    assignGroup: (rows: { line: Segment; index: number }[], choice: SpeakerChoice) => Promise<void>
    download: () => void; separationSettings?: () => void
  } = $props()
  let query = $state('')
  let withSpeakers = $state(false)
  let grouped = $state(false)
  let onlyUnnamed = $state(false)
  let expanded = $state<Record<string, boolean>>({})
  $effect(() => {
    if (review) { withSpeakers = true; grouped = true }
  })
  const needle = $derived(query.trim().toLocaleLowerCase())
  const rows = $derived(segments.map((line, index) => {
    const voice = line.assigned_speaker_id ?? line.speaker_id ?? line.speaker
    return { line, index, label: speakerName(line), voice, unnamed: !line.person_id && line.speaker === voice,
      key: line.person_id ? 'person:' + line.person_id : line.speaker === voice ? 'voice:' + voice : 'name:' + line.speaker }
  }))
  const groups = $derived.by(() => {
    const map = new Map<string, typeof rows>()
    for (const row of rows) {
      const group = map.get(row.key)
      if (group) group.push(row)
      else map.set(row.key, [row])
    }
    return [...map.values()]
  })
  const unnamed = $derived(groups.filter(([first]) => first.unnamed).length)
  const detected = $derived(new Set(segments.map((line) => line.speaker_id ?? line.speaker)).size)
  const visible = $derived(rows.filter(matches))
  const optionsBySuggestion = $derived.by(() => {
    const byName = new Map<string | undefined, SpeakerOption[]>()
    for (const name of [undefined, ...new Set(Object.values(suggestions))]) {
      byName.set(name, speakerChoices(people, contacts, name))
    }
    return byName
  })
  const voiceOptions = $derived(speakers.map((speaker): SpeakerOption => ({
    key: 'voice:' + speaker.id, name: speaker.name, emails: [], group: 'voices', choice: { speaker_id: speaker.id },
  })))

  function matches(row: (typeof rows)[number]) {
    return (!withSpeakers || !onlyUnnamed || row.unnamed)
      && (!needle || row.line.text.toLocaleLowerCase().includes(needle)
        || withSpeakers && row.label.toLocaleLowerCase().includes(needle))
  }

  function options(voice: string, includeVoices = false) {
    const profiles = optionsBySuggestion.get(suggestions[voice]) ?? optionsBySuggestion.get(undefined) ?? []
    return includeVoices ? [...profiles, ...voiceOptions] : profiles
  }
</script>

{#snippet segment(row: (typeof rows)[number], showSpeaker: boolean)}
  <TranscriptSegment line={row.line} {words} label={row.label} options={options(row.voice, true)}
    {canPlay} {editable} {showSpeaker} matching={!!needle}
    active={row.index === activeIndex} playing={playing && row.index === activeIndex}
    play={() => play(row.line, row.index)} saveText={(text) => saveText(row.line, row.index, text)}
    assign={(choice) => assign(row.line, row.index, choice)} />
{/snippet}

<div class="toolbar">
  <div class="mode" role="group" aria-label={words.transcript}>
    <button type="button" aria-pressed={!withSpeakers} onclick={() => { withSpeakers = false }}>{words.transcriptTextMode}</button>
    <button type="button" aria-pressed={withSpeakers} onclick={() => { withSpeakers = true }}>{words.transcriptBySpeaker}</button>
  </div>
  <label class="search">
    <Search /><input type="search" bind:value={query} aria-label={words.findTranscript}
      placeholder={words.findTranscript} oninput={() => { if (grouped) expanded = {} }} />
  </label>
  <Button onclick={download}><Download />{words.download}</Button>
</div>
{#if withSpeakers}
  <div class="speaker-toolbar">
    <div class="mode" role="group" aria-label={words.speakers}>
      <button type="button" aria-pressed={!grouped} onclick={() => { grouped = false }}>{words.speakerChronology}</button>
      <button type="button" aria-pressed={grouped} onclick={() => { grouped = true }}>{words.speakerGroupsMode}</button>
    </div>
    <span class="small muted">{words.voiceCount} · {detected}</span>
    {#if unnamed || onlyUnnamed}
      <button type="button" aria-pressed={onlyUnnamed} onclick={() => { onlyUnnamed = !onlyUnnamed }}>
        {words.unnamedVoices} · {unnamed}
      </button>
    {/if}
    {#if separationSettings}
      <div class="separation">
        <Button tone="icon" label={words.diarizationOptions} disabled={!editable}
          onclick={separationSettings}><SlidersHorizontal /></Button>
      </div>
    {/if}
  </div>
{/if}

{#if withSpeakers && grouped}
  {#each groups as group (group[0].key)}
    {@const shown = group.filter(matches)}
    {@const first = group[0]}
    {@const opened = expanded[first.key] ?? Boolean(needle)}
    {#if shown.length}
      <section class="voice-group">
        <header>
          <h3><button class="group-toggle" type="button" aria-expanded={opened}
            onclick={() => { expanded[first.key] = !opened }}>
            <ChevronRight /><strong>{first.label}</strong><small class="muted">{words.chunkCount} · {group.length}</small>
          </button></h3>
          {#if opened}
            {#if canPlay}
              {@const example = group.reduce((a, b) => b.line.end - b.line.start > a.line.end - a.line.start ? b : a)}
              <Button onclick={() => play(example.line, example.index)}><Play />{words.listen}</Button>
            {/if}
            {#if editable}
              <SpeakerPicker {words} label={words.assignGroup + ' · ' + group.length}
                scope={words.assignGroup + ' · ' + group.length} options={options(first.voice)}
                choose={(choice) => assignGroup(group, choice)} />
            {/if}
          {/if}
        </header>
        {#if opened}{#each shown as row (row.index)}{@render segment(row, true)}{/each}{/if}
      </section>
    {/if}
  {/each}
{:else}
  {#each visible as row (row.index)}{@render segment(row, withSpeakers)}{/each}
{/if}
{#if !visible.length}<p class="muted status">{segments.length ? words.noTranscriptMatches : words.noSpeech}</p>{/if}

<style>
  .toolbar { display: grid; grid-template-columns: auto minmax(110px, 1fr) auto; gap: 10px; align-items: center;
    padding-bottom: 9px; border-bottom: 1px solid var(--line); margin-bottom: 4px; }
  .mode { display: flex; padding: 2px; border: 1px solid var(--line-strong); border-radius: 6px; width: fit-content; }
  .mode button { min-height: 26px; border: 0; border-radius: 4px; padding: 3px 8px; background: transparent; white-space: nowrap; }
  button[aria-pressed='true'] { background: var(--accent-soft); color: var(--ink); }
  .search { position: relative; width: min(100%, 390px); justify-self: end; }
  .search :global(svg) { width: 13px; position: absolute; top: 50%; left: 8px; transform: translateY(-50%); color: var(--muted); pointer-events: none; }
  .search input { width: 100%; min-width: 0; padding-left: 27px; }
  .speaker-toolbar, header { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 6px 0; }
  .speaker-toolbar > button { min-height: 29px; border: 1px solid var(--line-strong); border-radius: 5px; background: transparent; color: var(--accent); }
  .speaker-toolbar > button[aria-pressed='true'] { background: var(--accent-soft); color: var(--ink); }
  .separation { margin-left: auto; }
  .voice-group { margin-top: 6px; border: 1px solid var(--line); border-radius: 6px; }
  header { margin: 0; padding: 3px 6px; background: var(--surface); }
  header h3 { flex: 1; font-size: 13px; }
  .group-toggle { display: flex; gap: 7px; align-items: center; text-align: left; border: 0; background: transparent; min-height: 29px; }
  .group-toggle :global(svg) { width: 14px; }
  .group-toggle[aria-expanded='true'] :global(svg) { transform: rotate(90deg); }
  .status { margin: 13px 0; }
  @container (max-width: 520px) {
    .toolbar { grid-template-columns: minmax(0, 1fr) auto; }
    .search { grid-column: 1 / -1; grid-row: 2; justify-self: start; }
    header h3 { flex-basis: 100%; }
  }
</style>
