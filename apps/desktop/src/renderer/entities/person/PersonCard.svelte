<script lang="ts">
  import { ArrowUpRight, AudioLines, FileAudio } from '@lucide/svelte'
  import type { PersonDetails } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import PersonAvatar from './PersonAvatar.svelte'

  let { person, words, email, open }: {
    person: PersonDetails; words: Words; email?: string; open: () => void
  } = $props()
  const address = $derived(email ?? person.emails?.[0])
  const additional = $derived(Math.max(0, (person.emails?.length ?? 0) - 1))
  const exampleCount = $derived(person.recordings.reduce((total, recording) =>
    total + recording.examples.filter((clip) => !clip.excluded).length, 0))
</script>

<button type="button" class="person-card" aria-label={person.name} onclick={open}>
  <span class="heading">
    <PersonAvatar name={person.name} />
    <span class="identity">
      <strong>{person.name}</strong>
      {#if person.is_self}<small class="self">{words.ownProfile}</small>{/if}
    </span>
    <ArrowUpRight />
  </span>
  {#if address}
    <span class="email" title={address}><span>{address}</span>{#if additional}<small>+{additional}</small>{/if}</span>
  {/if}
  <span class="card-footer">
    <span><FileAudio />{words.personMeetings} <strong>{person.recordings.length}</strong></span>
    <span><AudioLines />{words.voiceExamples} <strong>{exampleCount}</strong></span>
  </span>
</button>

<style>
  .person-card {
    display: flex; flex-direction: column; min-width: 0; min-height: 130px; gap: 10px;
    padding: 13px 14px 11px; border: 1px solid var(--line); border-radius: 8px;
    background: var(--surface); color: var(--ink); text-align: left;
  }
  .person-card:hover, .person-card:focus-visible { background: var(--hover); border-color: var(--line-strong); }
  .heading { display: grid; width: 100%; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 9px; }
  .identity { display: grid; align-items: start; justify-items: start; row-gap: 3px; }
  .identity strong { overflow-wrap: anywhere; font-size: 14px; font-weight: 660; }
  .heading > :global(svg) { color: var(--muted); width: 15px; height: 15px; align-self: start; }
  .self { color: var(--accent); font-size: 11px; }
  .email { display: flex; align-items: center; gap: 6px; width: 100%; font-size: 12px; color: var(--muted); min-width: 0; }
  .email span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .email small { font-size: 11px; color: var(--accent); }
  .card-footer { display: flex; flex-wrap: wrap; gap: 6px 12px; width: 100%; margin-top: auto; padding-top: 8px;
    border-top: 1px solid var(--line); font-size: 11px; color: var(--muted); }
  .card-footer span { display: inline-flex; align-items: center; gap: 4px; }
  .card-footer strong { color: var(--ink); font-variant-numeric: tabular-nums; }
  .card-footer :global(svg) { width: 13px; height: 13px; }
</style>
