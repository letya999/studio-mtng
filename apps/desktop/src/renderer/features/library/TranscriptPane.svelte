<script lang="ts">
  import { ChevronRight, Copy, Download, ExternalLink, Play, Search, SlidersHorizontal } from '@lucide/svelte'
  import { tick } from 'svelte'
  import type { AttendeeContact, Person, Segment, SpeakerProfileMatch } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import TranscriptSegment from './TranscriptSegment.svelte'
  import SpeakerPicker from './SpeakerPicker.svelte'
  import { speakerChoices, type SpeakerChoice, type SpeakerOption } from './speakerChoices'

  let { segments, words, speakers, people, contacts = [], suggestions = {}, canPlay, editable,
    activeIndex, playing = false, review, speakerName, play, saveText, assign, assignGroup, download, openDrive,
    separationSettings, copy, recognize, recognizing = false, examples = {}, profiles = {}, pause }: {
    segments: Segment[]; words: Words; speakers: { id: string; name: string }[]; people: Person[]
    contacts?: AttendeeContact[]; suggestions?: Record<string, string>
    canPlay: boolean; editable: boolean; activeIndex?: number; playing?: boolean; review?: number
    speakerName: (line: Segment) => string
    play: (line: Segment, index: number) => void; saveText: (line: Segment, index: number, text: string) => Promise<void>
    assign: (line: Segment, index: number, choice: SpeakerChoice) => Promise<void>
    assignGroup: (rows: { line: Segment; index: number }[], choice: SpeakerChoice) => Promise<void>
    download?: () => void; openDrive?: () => void; separationSettings?: () => void
    copy?: (withSpeakers: boolean) => void; recognize?: () => void; recognizing?: boolean
    examples?: Record<string, { start: number; end: number }>
    profiles?: Record<string, SpeakerProfileMatch>; pause?: () => void
  } = $props()
  let query = $state('')
  let withSpeakers = $state(false)
  let grouped = $state(false)
  let filter = $state<'all' | 'review' | 'unnamed'>('all')
  let expanded = $state<Record<string, boolean>>({})
  let preview = $state<NonNullable<SpeakerProfileMatch['reference']>>()
  let previewGroup = $state('')
  let profilePlayer = $state<HTMLAudioElement>()
  let previewError = $state('')
  $effect(() => {
    if (review) { withSpeakers = true; grouped = true }
  })
  const needle = $derived(query.trim().toLocaleLowerCase())
  const rows = $derived(segments.map((line, index) => {
    const voice = line.assigned_speaker_id ?? line.speaker_id ?? line.speaker
    return { line, index, label: speakerName(line), voice, unnamed: !line.person_id && line.speaker === voice,
      key: line.person_id ? 'person:' + line.person_id : line.speaker_unnamed ? 'unnamed:' + voice
        : line.speaker === voice ? 'voice:' + voice : 'name:' + line.speaker }
  }).filter((row) => row.line.text.trim()))
  const groups = $derived.by(() => {
    const map = new Map<string, typeof rows>()
    for (const row of rows) {
      const group = map.get(row.key)
      if (group) group.push(row)
      else map.set(row.key, [row])
    }
    return [...map.values()]
  })
  function proposed(row: (typeof rows)[number]) {
    return row.unnamed && !row.line.speaker_unnamed ? profiles[row.voice] : undefined
  }
  const unnamed = $derived(groups.filter(([first]) => needsName(first)).length)
  const toReview = $derived(groups.filter(([first]) => proposed(first)).length)
  const detected = $derived(new Set(rows.map((row) => row.line.speaker_id ?? row.voice)
    .filter((voice) => voice !== 'UNKNOWN')).size)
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

  function needsName(row: (typeof rows)[number]) {
    return row.voice !== 'UNKNOWN' && row.unnamed && !proposed(row)
  }

  function matches(row: (typeof rows)[number]) {
    const matchesFilter = filter === 'all' || (filter === 'review' ? proposed(row) : needsName(row))
    return (!withSpeakers || matchesFilter)
      && (!needle || row.line.text.toLocaleLowerCase().includes(needle)
        || withSpeakers && row.label.toLocaleLowerCase().includes(needle))
  }

  async function resolveGroup(group: typeof rows, choice: SpeakerChoice) {
    await assignGroup(group, choice)
    filter = 'all'
  }

  function options(voice: string, includeVoices = false) {
    const profiles = optionsBySuggestion.get(suggestions[voice]) ?? optionsBySuggestion.get(undefined) ?? []
    return includeVoices ? [...profiles, ...voiceOptions] : profiles
  }

  function sample(group: typeof rows) {
    profilePlayer?.pause()
    for (const row of group) {
      const preferred = examples[row.voice]
      if (preferred && preferred.start >= row.line.start && preferred.end <= row.line.end) {
        play({ ...row.line, ...preferred }, row.index)
        return
      }
    }
    const row = group.reduce((a, b) => b.line.end - b.line.start > a.line.end - a.line.start ? b : a)
    play({ ...row.line, end: Math.min(row.line.end, row.line.start + 8) }, row.index)
  }

  async function listenProfile(clip: NonNullable<SpeakerProfileMatch['reference']>, group: string) {
    pause?.()
    profilePlayer?.pause()
    previewGroup = group
    preview = { ...clip }
    previewError = ''
    await tick()
    if (profilePlayer) {
      profilePlayer.currentTime = clip.start
      void profilePlayer.play().catch(() => { previewError = words.playerError })
    }
  }
</script>

{#snippet segment(row: (typeof rows)[number], showSpeaker: boolean)}
  <TranscriptSegment line={row.line} {words} label={row.label} options={options(row.voice, true)}
    {canPlay} {editable} {showSpeaker} matching={!!needle}
    active={row.index === activeIndex} playing={playing && row.index === activeIndex}
    play={() => { profilePlayer?.pause(); play(row.line, row.index) }} saveText={(text) => saveText(row.line, row.index, text)}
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
  <div class="row toolbar-actions">
    {#if copy}
      <Button tone="icon" label={withSpeakers ? words.copyTimedUtterances : words.copyUtterances}
        onclick={() => copy(withSpeakers)} disabled={!segments.length}><Copy /></Button>
    {/if}
    {#if download}
      <Button onclick={download}><Download />{words.download}</Button>
    {:else if openDrive}
      <Button onclick={openDrive}><ExternalLink />{words.openInDrive}</Button>
    {/if}
  </div>
</div>
{#if withSpeakers}
  <div class="speaker-toolbar">
    <div class="mode" role="group" aria-label={words.speakers}>
      <button type="button" aria-pressed={!grouped} onclick={() => { grouped = false }}>{words.speakerChronology}</button>
      <button type="button" aria-pressed={grouped} onclick={() => { grouped = true }}>{words.speakerGroupsMode}</button>
    </div>
    <span class="small muted">{words.voiceCount} · {detected}</span>
    {#if toReview || filter === 'review'}
      <button type="button" aria-pressed={filter === 'review'} onclick={() => { filter = filter === 'review' ? 'all' : 'review' }}>
        {words.speakerNeedsReview} · {toReview}
      </button>
    {/if}
    {#if unnamed || filter === 'unnamed'}
      <button type="button" aria-pressed={filter === 'unnamed'} onclick={() => { filter = filter === 'unnamed' ? 'all' : 'unnamed' }}>
        {words.unnamedVoices} · {unnamed}
      </button>
    {/if}
    {#if recognize}
      <Button disabled={recognizing || !editable} onclick={recognize}>{words.recognizeSpeakers}</Button>
    {/if}
    {#if separationSettings}
      <div class="separation">
        <Button tone="icon" label={words.diarizationOptions} disabled={!editable}
          onclick={separationSettings}><SlidersHorizontal /></Button>
      </div>
    {/if}
  </div>
{/if}
{#if recognizing}<p class="small muted status" role="status">{words.recognizingSpeakers}</p>{/if}

{#if withSpeakers && grouped}
  {#each groups as group (group[0].key)}
    {@const shown = group.filter(matches)}
    {@const first = group[0]}
    {@const proposal = proposed(first)}
    {@const opened = expanded[first.key] ?? Boolean(needle || (proposal && (review || filter === 'review')))}
    {#if shown.length}
      <section class="voice-group">
        <header>
          <h3><button class="group-toggle" type="button" aria-expanded={opened}
            onclick={() => { expanded[first.key] = !opened }}>
            <ChevronRight /><strong>{first.label}</strong><small class="muted">{words.chunkCount} · {group.length}</small>
            {#if proposal && !opened}<small class="muted">· {words.speakerNeedsReview}</small>{/if}
          </button></h3>
          {#if opened}
            {#if canPlay && !proposal}
              <Button onclick={() => sample(group)}><Play />{words.listen}</Button>
            {/if}
            {#if editable && !proposal}
              <SpeakerPicker {words} label={words.assignGroup + ' · ' + group.length}
                scope={words.assignGroup + ' · ' + group.length} options={options(first.voice)}
                choose={(choice) => assignGroup(group, choice)} />
            {/if}
          {/if}
        </header>
        {#if opened && proposal}
          <div class="speaker-review">
            <div class="row wrap review-heading">
              <p><span class="muted">{words.speakerPossibleMatch}</span> <strong>{proposal.name}</strong></p>
              {#if editable}
                <Button tone="primary" onclick={() => void resolveGroup(group, { person_id: proposal.id })}>{words.confirmSpeakerGroup}</Button>
              {/if}
            </div>
            {#if canPlay || proposal.reference || editable}
              <details>
                <summary>{words.speakerReviewOptions}</summary>
                <div class="row wrap">
                  {#if canPlay}<Button onclick={() => sample(group)}><Play />{words.listenCurrentClip}</Button>{/if}
                  {#if proposal.reference}
                    <Button onclick={() => { if (proposal.reference) void listenProfile(proposal.reference, first.key) }}>
                      <Play />{words.listenProfileClip}
                    </Button>
                  {/if}
                </div>
                {#if preview && previewGroup === first.key}
                  <AudioPlayer bind:player={profilePlayer} {words} src={`studio-media://${preview.job_id}/audio`} compact
                    onError={() => { previewError = words.playerError }}
                    onTime={() => { if (profilePlayer && preview && profilePlayer.currentTime >= preview.end) profilePlayer.pause() }} />
                  {#if previewError}<p role="alert">{previewError}</p>{/if}
                {/if}
                {#if editable}
                  <div class="row wrap">
                    <SpeakerPicker {words} label={words.otherSpeaker} scope={words.otherSpeaker} options={options(first.voice)}
                      choose={(choice) => resolveGroup(group, choice)} />
                    <Button onclick={() => void resolveGroup(group, { unnamed: true })}>{words.leaveSpeakerUnnamed}</Button>
                  </div>
                {/if}
              </details>
            {/if}
          </div>
        {/if}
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
  .speaker-review { padding: 8px; border-bottom: 1px solid var(--line); }
  .review-heading { justify-content: space-between; }
  .speaker-review summary { cursor: pointer; width: fit-content; color: var(--accent); padding: 8px 0 4px; }
  .speaker-review details .row { margin-top: 6px; }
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
