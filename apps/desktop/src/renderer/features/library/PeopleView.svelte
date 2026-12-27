<script lang="ts">
  import { onMount, tick } from 'svelte'
  import { Plus, Search, Users, X } from '@lucide/svelte'
  import type { Account, Desktop, Locale, Person, PersonDetails } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import PersonCard from '../../entities/person/PersonCard.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import PeopleProfile from './PeopleProfile.svelte'

  let { api, words, locale, accounts = [], web = false, openRecording }: {
    web?: boolean; api: Pick<Desktop, 'call'>; words: Words; locale: Locale; accounts?: Account[]; openRecording: (id: string) => void
  } = $props()
  let people = $state<PersonDetails[]>([])
  let selected = $state('')
  let name = $state('')
  let adding = $state(false)
  let query = $state('')
  let searchField = $state<HTMLInputElement>()
  let edit = $state(false)
  let editName = $state('')
  let editEmails = $state<string[]>([])
  let emailDraft = $state('')
  let emailInput = $state<HTMLInputElement>()
  let editSelf = $state(false)
  let transfers = $state<Record<string, string>>({})
  let problem = $state('')
  let pending = $state(true)
  const person = $derived(people.find((item) => item.id === selected))
  const normalize = (value: string) => value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
  const terms = $derived(normalize(query).trim().split(/\s+/).filter(Boolean))
  const shown = $derived(people.filter((item) => {
    const searchable = normalize([item.name, ...(item.emails ?? [])].join(' '))
    return terms.every((term) => searchable.includes(term))
  }).sort((a, b) => Number(!!b.is_self) - Number(!!a.is_self) || a.name.localeCompare(b.name, locale)))
  const accountEmails = $derived([...new Set(accounts.map((account) => account.email.trim().toLowerCase()))]
    .filter((email) => email && !editEmails.includes(email)))
  const owners = $derived(Object.fromEntries(people.filter((profile) => profile.id !== selected)
    .flatMap((profile) => (profile.emails ?? []).map((email) => [email, profile] as const))))

  async function load() {
    people = await api.call<PersonDetails[]>('people', web && selected ? { examplesFor: selected } : undefined)
  }

  function matchingEmail(item: Person) {
    return item.emails?.find((email) => terms.some((term) => normalize(email).includes(term)))
  }

  async function back() {
    problem = ''
    selected = ''
    await tick()
    searchField?.focus()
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
      adding = false
    } catch (error) { report(error) }
    finally { pending = false }
  }

  function startEdit(profile: Person) {
    editName = profile.name
    editEmails = [...(profile.emails ?? [])]
    editSelf = !!profile.is_self
    emailDraft = ''
    transfers = {}
    problem = ''
    edit = true
  }

  async function save() {
    if (!editName.trim() || pending || !person) return
    if (emailDraft.trim() && !addAddress(emailDraft)) return
    if (editEmails.some((email) => owners[email] && transfers[email] !== owners[email].id)) return
    pending = true
    problem = ''
    try {
      await api.call('updatePerson', {
        id: person.id, ...(person.version ? { version: person.version } : {}), name: editName, emails: [...editEmails], is_self: editSelf,
        transfers: Object.fromEntries(editEmails.filter((email) => owners[email])
          .map((email) => [email, transfers[email]])),
      })
      await load()
      edit = false
    } catch (error) { report(error) }
    finally { pending = false }
  }

  function addAddress(input: string) {
    const value = input.trim().toLowerCase()
    if (!/^[^\s@]+@[^\s@]+$/.test(value)) {
      if (emailInput) { emailInput.value = input; emailInput.reportValidity() }
      return false
    }
    if (!editEmails.includes(value)) editEmails = [...editEmails, value]
    emailDraft = ''
    return true
  }

  async function exclude(id: string, clip: { start: number; end: number }) {
    if (pending || !person) return
    pending = true
    problem = ''
    try {
      await api.call('excludeVoiceExample', { id, person_id: person.id, start: clip.start, end: clip.end })
      await load()
    } catch (error) { report(error) }
    finally { pending = false }
  }
</script>

<div class="people-view">
  {#if problem && !edit && !adding}<p class="problem" role="alert">{problem}</p>{/if}
  {#if person}
    {#key person.id}
      <PeopleProfile {person} {web} {words} {locale} {pending} {openRecording} {report}
        back={() => void back()} edit={() => startEdit(person)} exclude={(id, clip) => void exclude(id, clip)} />
    {/key}
  {:else}
    <section class="directory" aria-label={words.peopleDirectory} aria-busy={pending}>
      <div class="toolbar row spread wrap">
        <div class="search">
          <Search />
          <input type="search" bind:value={query} bind:this={searchField}
            aria-label={words.personSearch} placeholder={words.personSearch} />
          {#if query}
            <Button tone="icon" label={words.clearPeopleSearch} onclick={() => { query = ''; searchField?.focus() }}><X /></Button>
          {/if}
        </div>
        <Button tone="primary" disabled={pending} onclick={() => { name = ''; problem = ''; adding = true }}>
          <Plus />{words.addPerson}
        </Button>
      </div>
      {#if shown.length}
        <div class="people-grid">
          {#each shown as item (item.id)}
            <PersonCard person={item} {words} email={matchingEmail(item)} open={() => {
              selected = item.id
              problem = ''
              if (web && item.recordings.length) void load().catch(report)
            }} />
          {/each}
        </div>
      {:else if !pending}
        <div class="empty" role="status">
          <Users />
          <p>{terms.length ? words.noPeopleMatches : words.addPeopleEmpty}</p>
        </div>
      {/if}
    </section>
  {/if}
</div>

{#if adding}
  <Modal title={words.addPerson} label={words.close} close={() => { if (!pending) adding = false }}>
    <form class="stack" onsubmit={(event) => { event.preventDefault(); void add() }}>
      <label class="field">{words.personName}<input maxlength="160" bind:value={name} required /></label>
      {#if problem}<p role="alert">{problem}</p>{/if}
      <div class="modal-footer">
        <Button disabled={pending} onclick={() => { adding = false }}>{words.cancel}</Button>
        <Button type="submit" tone="primary" disabled={pending || !name.trim()}>{words.addPerson}</Button>
      </div>
    </form>
  </Modal>
{/if}

{#if edit}
  <Modal title={words.editPerson} label={words.close} close={() => { if (!pending) edit = false }}>
    <form class="stack" onsubmit={(event) => { event.preventDefault(); void save() }}>
      <label class="field">{words.personName}<input maxlength="160" bind:value={editName} required /></label>
      <label class="check"><input type="checkbox" bind:checked={editSelf} />{words.ownProfile}</label>
      <fieldset class="stack">
        <legend>{words.personEmails}</legend>
        {#each editEmails as email (email)}
          <div class="row spread wrap address">
            <span>{email}</span>
            <Button tone="icon" label={words.removeEmail + ' · ' + email}
              onclick={() => { editEmails = editEmails.filter((entry) => entry !== email); delete transfers[email] }}><X /></Button>
          </div>
          {#if owners[email] && !transfers[email]}
            <div class="row wrap small">
              <span>{words.addressBelongsTo} {owners[email].name}</span>
              <Button onclick={() => { transfers[email] = owners[email].id }}>{words.transferEmail}</Button>
            </div>
          {/if}
        {/each}
        <div class="row address-entry">
          <input type="email" aria-label={words.addEmail} placeholder="name@example.com"
            bind:this={emailInput} bind:value={emailDraft} maxlength="254"
            onkeydown={(event) => { if (event.key === 'Enter') { event.preventDefault(); addAddress(emailDraft) } }} />
          <Button onclick={() => addAddress(emailDraft)} disabled={!emailDraft.trim()}><Plus />{words.addEmail}</Button>
        </div>
        {#if editSelf && accountEmails.length}
          <p class="small muted">{words.calendarEmails}</p>
          <div class="row wrap">
            {#each accountEmails as address (address)}
              <Button onclick={() => addAddress(address)}><Plus />{address}</Button>
            {/each}
          </div>
        {/if}
      </fieldset>
      {#if problem}<p role="alert">{problem}</p>{/if}
      <div class="modal-footer">
        <Button disabled={pending} onclick={() => { edit = false }}>{words.cancel}</Button>
        <Button type="submit" tone="primary" disabled={pending || !editName.trim() ||
          editEmails.some((email) => owners[email] && transfers[email] !== owners[email].id)}>{words.save}</Button>
      </div>
    </form>
  </Modal>
{/if}

<style>
  .people-view { container-type: inline-size; padding: clamp(14px, 2vw, 26px); }
  .directory { max-width: 1240px; }
  .toolbar { gap: 10px; margin-bottom: 18px; }
  .search { position: relative; width: min(100%, 380px); }
  .search input { width: 100%; padding-inline: 34px; }
  .search input::-webkit-search-cancel-button { display: none; }
  .search > :global(svg) { position: absolute; width: 15px; left: 10px; top: 50%;
    transform: translateY(-50%); color: var(--muted); pointer-events: none; }
  .search > :global(.button) { position: absolute; top: 50%; right: 4px; transform: translateY(-50%);
    width: 26px; min-height: 26px; }
  .people-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 245px), 1fr)); gap: 12px; }
  .empty { display: grid; justify-items: center; gap: 8px; padding: 32px 12px; text-align: center;
    border: 1px dashed var(--line-strong); border-radius: 8px; color: var(--muted); }
  .empty :global(svg) { width: 21px; }
  .problem { margin-bottom: 12px; }
  fieldset { min-width: 0; border: 0; padding: 0; }
  legend { padding: 0 0 5px; }
  .address { gap: 4px; padding-left: 8px; border: 1px solid var(--line); border-radius: 6px; overflow-wrap: anywhere; }
  .address span { min-width: 0; }
  .address-entry input { flex: 1; min-width: 0; }
</style>
