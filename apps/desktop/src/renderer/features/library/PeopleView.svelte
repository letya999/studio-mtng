<script lang="ts">
  import { onMount, tick } from 'svelte'
  import type { Desktop, Locale, Person, PersonDetails } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import { dateLabel } from '../../shared/dates'
  import { clockText } from '../../shared/duration'

  let { api, words, locale, openRecording }: {
    api: Desktop; words: Words; locale: Locale; openRecording: (id: string) => void
  } = $props()
  let people = $state<PersonDetails[]>([])
  let selected = $state('')
  let name = $state('')
  let query = $state('')
  let edit = $state(false)
  let editName = $state('')
  let editEmails = $state('')
  let problem = $state('')
  let pending = $state(true)
  let preview = $state<{ id: string; start: number; end: number }>()
  let player = $state<HTMLAudioElement>()
  const person = $derived(people.find((item) => item.id === selected))
  const shown = $derived(people.filter((item) => [item.name, ...(item.emails ?? [])]
    .some((value) => value.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))))

  async function load() {
    people = await api.call<PersonDetails[]>('people')
    if (!person) selected = people[0]?.id ?? ''
  }

  onMount(() => { void load().catch(report).finally(() => { pending = false }) })

  function report(error: unknown) { problem = error instanceof Error ? error.message : String(error) }

  async function add() {
    if (!name.trim() || pending) return
    pending = true
    problem = ''
    try {
      const created = await api.call<Person>('addPerson', { name })
      name = ''
      await load()
      selected = created.id
      preview = undefined
    } catch (error) { report(error) }
    finally { pending = false }
  }

  async function listen(id: string, clip: { start: number; end: number }) {
    preview = { id, ...clip }
    await tick()
    if (!player) return
    player.currentTime = clip.start
    await player.play().catch(report)
  }

  function startEdit(profile: Person) {
    editName = profile.name
    editEmails = (profile.emails ?? []).join('\n')
    problem = ''
    edit = true
  }

  async function save() {
    if (!editName.trim() || pending || !person) return
    pending = true
    problem = ''
    try {
      await api.call('updatePerson', {
        id: person.id, name: editName, emails: editEmails.split(/\r?\n/).map((email) => email.trim()).filter(Boolean),
      })
      await load()
      edit = false
    } catch (error) { report(error) }
    finally { pending = false }
  }
</script>

<div class="people-view">
  <form class="row wrap add-person" onsubmit={(event) => { event.preventDefault(); void add() }}>
    <label class="field">{words.personName}<input maxlength="160" bind:value={name} /></label>
    <Button type="submit" disabled={pending || !name.trim()}>{words.addPerson}</Button>
  </form>
  {#if problem && !edit}<p role="alert">{problem}</p>{/if}
  {#if people.length}
    <div class="people-grid">
      <div class="stack">
        <input type="search" bind:value={query} aria-label={words.personSearch} placeholder={words.personSearch} />
        {#each shown as item (item.id)}
          <Button tone={item.id === selected ? 'primary' : 'plain'}
            onclick={() => { selected = item.id; preview = undefined }}>{item.name}</Button>
        {:else}<p class="muted small">{words.noPeopleMatches}</p>
        {/each}
      </div>
      {#if person}
        <section aria-label={person.name}>
          <div class="row spread wrap">
            <h2>{person.name}</h2>
            <Button onclick={() => startEdit(person)}>{words.editPerson}</Button>
          </div>
          {#each person.emails ?? [] as email (email)}<p class="muted email">{email}</p>{/each}
          {#if person.recordings.length}
            {#each person.recordings as recording (recording.id)}
              <div class="person-recording stack">
                <Button onclick={() => openRecording(recording.id)}>{recording.title}</Button>
                {#if recording.meeting && recording.meeting !== recording.title}<span>{recording.meeting}</span>{/if}
                <small class="muted">{dateLabel(recording.started, locale, { dateStyle: 'medium' })}</small>
                {#if recording.examples.length}
                  <div class="row wrap" aria-label={words.voiceExamples}>
                    {#each recording.examples as clip}
                      <Button onclick={() => void listen(recording.id, clip)}>
                        {words.listen} · {clockText(clip.start)}
                      </Button>
                    {/each}
                  </div>
                {/if}
                {#if preview?.id === recording.id}
                  <AudioPlayer bind:player {words} src={`studio-media://${recording.id}/audio`}
                    onError={() => { problem = words.playerError }}
                    onTime={() => { if (player && preview && player.currentTime >= preview.end) player.pause() }} />
                {/if}
              </div>
            {/each}
          {:else}<p class="muted">{words.noPersonRecordings}</p>{/if}
        </section>
      {/if}
    </div>
  {:else if !pending}
    <p class="muted">{words.noPeople}</p>
  {/if}
</div>

{#if edit}
  <Modal title={words.editPerson} label={words.close} close={() => { if (!pending) edit = false }}>
    <form class="stack" onsubmit={(event) => { event.preventDefault(); void save() }}>
      <label class="field">{words.personName}<input maxlength="160" bind:value={editName} required /></label>
      <label class="field">{words.personEmails}
        <textarea rows="3" placeholder={words.emailHint} bind:value={editEmails}></textarea>
      </label>
      {#if problem}<p role="alert">{problem}</p>{/if}
      <div class="modal-footer">
        <Button disabled={pending} onclick={() => { edit = false }}>{words.cancel}</Button>
        <Button type="submit" tone="primary" disabled={pending || !editName.trim()}>{words.save}</Button>
      </div>
    </form>
  </Modal>
{/if}

<style>
  .people-view { padding: 20px 24px; }
  .add-person { align-items: end; margin-bottom: 20px; }
  .people-grid { display: grid; grid-template-columns: minmax(130px, 210px) 1fr; gap: 24px; }
  .person-recording { border-top: 1px solid var(--line); padding: 12px 0; align-items: start; }
  .email { overflow-wrap: anywhere; margin-bottom: 8px; }
</style>
