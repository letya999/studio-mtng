<script lang="ts">
  import { ArrowLeft, ChevronRight, FileAudio, Mail, Pencil, Play, X } from '@lucide/svelte'
  import { tick } from 'svelte'
  import PersonAvatar from '../../entities/person/PersonAvatar.svelte'
  import type { Locale, PersonDetails, PersonRecording } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import { dateLabel } from '../../shared/dates'
  import { clockText } from '../../shared/duration'

  type Clip = PersonRecording['examples'][number]
  let { person, web = false, words, locale, pending = false, back, edit, openRecording, exclude, report }: {
    web?: boolean; person: PersonDetails; words: Words; locale: Locale; pending?: boolean
    back: () => void; edit: () => void; openRecording: (id: string) => void
    exclude: (id: string, clip: Clip) => void; report: (error: unknown) => void
  } = $props()
  let preview = $state<{ id: string; start: number; end: number }>()
  let player = $state<HTMLAudioElement>()
  const usable = $derived(person.recordings.flatMap((recording) => recording.examples)
    .filter((clip) => clip.prepared && !clip.excluded).length)

  async function listen(id: string, clip: Clip) {
    preview = { id, start: clip.start, end: clip.end }
    await tick()
    if (!player) return
    player.currentTime = clip.start
    await player.play().catch(report)
  }
</script>

<section class="profile" aria-label={person.name}>
  <div class="back"><Button onclick={back}><ArrowLeft />{words.backToPeople}</Button></div>
  <header>
    <PersonAvatar name={person.name} large />
    <div class="heading">
      <h2>{person.name}</h2>
      {#if person.is_self}<span class="self">{words.ownProfile}</span>{/if}
    </div>
    <Button onclick={edit} disabled={pending}><Pencil />{words.editPerson}</Button>
  </header>
  {#if person.emails?.length}
    <ul class="addresses" aria-label={words.personEmails}>
      {#each person.emails as email (email)}
        <li><Mail /><span>{email}</span></li>
      {/each}
    </ul>
  {/if}
  <div class="history">
    <h3>{words.personMeetings} <span>{person.recordings.length}</span></h3>
    {#if !person.version}<p class="muted small">{words.usableVoiceExamples} · {usable}</p>{/if}
    {#each person.recordings as recording (recording.id)}
      <div class="recording">
        <button type="button" class="recording-link" onclick={() => openRecording(recording.id)}>
          <FileAudio />
          <span><strong>{recording.title}</strong>
            {#if recording.meeting && recording.meeting !== recording.title}<small class="muted">{recording.meeting}</small>{/if}
          </span>
          <small class="date muted">{dateLabel(recording.started, locale, { dateStyle: 'medium' })}</small>
          <ChevronRight />
        </button>
        {#if recording.examples.length}
          <details ontoggle={(event) => {
            if (!event.currentTarget.open && preview?.id === recording.id) { player?.pause(); preview = undefined }
          }}>
            <summary>{words.voiceExamples} · {recording.examples.length}</summary>
            <div class="examples">
              {#each recording.examples as clip (`${clip.start}-${clip.end}`)}
                <div class="sample">
                  <Button onclick={() => void listen(recording.id, clip)}>
                    <Play />{words.listen} · {clockText(clip.start)}–{clockText(clip.end)}
                  </Button>
                  {#if clip.excluded}<span class="muted small">{words.excludedVoiceExample}</span>
                  {:else}
                    <Button tone="icon" label={words.excludeVoiceExample} disabled={pending}
                      onclick={() => exclude(recording.id, clip)}><X /></Button>
                  {/if}
                </div>
              {/each}
            </div>
            {#if preview?.id === recording.id}
              <AudioPlayer bind:player {words} src={web ? '/media/' + recording.id + '/audio' : 'studio-media://' + recording.id + '/audio'}
                onError={() => report(words.playerError)}
                onTime={() => { if (player && preview && player.currentTime >= preview.end) player.pause() }} />
            {/if}
          </details>
        {/if}
      </div>
    {:else}
      <p class="muted empty">{words.noPersonRecordings}</p>
    {/each}
  </div>
</section>

<style>
  .profile { max-width: 900px; }
  .back { margin-bottom: 20px; }
  header { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 13px; }
  h2 { font-size: 26px; line-height: 1.2; overflow-wrap: anywhere; }
  .self { display: inline-block; margin-top: 4px; color: var(--accent); font-size: 12px; }
  .addresses { display: flex; gap: 6px 14px; padding: 0; margin: 13px 0 20px; flex-wrap: wrap; list-style: none; }
  .addresses li { display: flex; gap: 5px; align-items: center; min-width: 0; color: var(--muted); overflow-wrap: anywhere; }
  .addresses :global(svg) { width: 14px; height: 14px; flex: none; }
  .history { margin-top: 23px; }
  h3 { font-size: 15px; margin-bottom: 8px; }
  h3 span { margin-left: 4px; color: var(--muted); font-size: 12px; font-weight: 500; }
  .recording { border-top: 1px solid var(--line); }
  .recording:last-child { border-bottom: 1px solid var(--line); }
  .recording-link { display: grid; width: 100%; align-items: center; grid-template-columns: 16px minmax(0, 1fr) auto 15px;
    gap: 9px; padding: 11px 4px; border: 0; border-radius: 5px; background: transparent; text-align: left; }
  .recording-link:hover { background: var(--hover); }
  .recording-link span { min-width: 0; display: grid; gap: 3px; overflow-wrap: anywhere; }
  .recording-link :global(svg) { width: 15px; height: 15px; color: var(--muted); }
  .date { white-space: nowrap; font-size: 11px; }
  details { padding: 0 2px 8px 25px; }
  summary { cursor: pointer; font-size: 12px; color: var(--accent); width: fit-content; padding-block: 2px; }
  .examples { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 7px; }
  .sample { display: flex; align-items: center; gap: 4px; }
  .empty { border-top: 1px solid var(--line); padding-block: 13px; }
  @container (max-width: 450px) {
    header { grid-template-columns: auto minmax(0, 1fr); }
    header > :global(.button) { grid-column: 2; justify-self: start; }
    .recording-link { grid-template-columns: 16px minmax(0, 1fr) 15px; }
    .date { grid-column: 2; grid-row: 2; }
    .recording-link > :global(svg:last-child) { grid-column: 3; grid-row: 1; }
  }
</style>
