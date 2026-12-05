<script lang="ts">
  import type { Snippet } from 'svelte'
  import type { AttendeeContact } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'

  let { description, attendees, words, columns = false, organizer, contacts = [], attendeeAction }: {
    description: string; attendees: string[]; words: Words; columns?: boolean; organizer?: string
    contacts?: AttendeeContact[]; attendeeAction?: Snippet<[AttendeeContact]>
  } = $props()
  let descriptionOpen = $state(false)
  let attendeesOpen = $state(false)
  let clipped = $state(false)
  let preview = $state<HTMLParagraphElement>()
  const snippet = $derived(description.trim())
  const people = $derived([
    ...contacts,
    ...attendees.filter((name) => name.trim() && !contacts.some((row) => row.name === name || row.email === name))
      .map((name) => ({ name, email: '' })),
  ])
  const initials = (name: string) => name.trim().split(/\s+/).slice(0, 2)
    .map((part) => Array.from(part)[0] ?? '').join('').toLocaleUpperCase()

  $effect(() => {
    const node = preview
    if (!node || !snippet) return
    const measure = () => { clipped = node.scrollHeight > node.clientHeight + 1 }
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    measure()
    return () => observer.disconnect()
  })
</script>

<div class="about" class:columns>
  {#if snippet}
    <section>
      <h3>{words.description}</h3>
      <!-- The hidden preview still determines whether the description fits after resizing. -->
      <div class="description">
        <p bind:this={preview} class="preview" class:measuring={descriptionOpen} aria-hidden={descriptionOpen}>{snippet}</p>
        {#if descriptionOpen}<p>{snippet}</p>{/if}
      </div>
      {#if clipped || descriptionOpen}
        <button class="text-link" type="button" aria-expanded={descriptionOpen}
          onclick={() => { descriptionOpen = !descriptionOpen }}>
          {descriptionOpen ? words.collapseDescription : words.showFullDescription}
        </button>
      {/if}
    </section>
  {/if}
  {#if people.length}
    <section>
      <h3>{words.attendees} <span class="muted">{people.length}</span></h3>
      <ul>
        {#each (attendeesOpen ? people : people.slice(0, 3)) as contact}
          <li>
            <span class="avatar" aria-hidden="true">{initials(contact.name)}</span>
            <span class="attendee">{contact.name}
              {#if attendeeAction && contact.email && contact.name !== contact.email}<small class="muted">{contact.email}</small>{/if}
            </span>
            {#if contact.name === organizer}<small class="muted organizer">{words.organizer}</small>{/if}
            {#if attendeeAction && contact.email}<div class="attendee-action">{@render attendeeAction(contact)}</div>{/if}
          </li>
        {/each}
      </ul>
      {#if people.length > 3}
        <button class="text-link" type="button" aria-expanded={attendeesOpen}
          onclick={() => { attendeesOpen = !attendeesOpen }}>
          {attendeesOpen ? words.collapseAttendees : words.showAllAttendees}
        </button>
      {/if}
    </section>
  {/if}
</div>

<style>
  .about { min-width: 0; display: grid; align-content: start; gap: 15px; }
  .columns { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 0; }
  .columns > section { min-width: 0; padding: 0 17px; }
  .columns > section:first-child { padding-left: 0; }
  .columns > section + section { border-left: 1px solid var(--line); }
  .columns > section:only-child { grid-column: 1 / -1; }
  .organizer { margin-left: auto; }
  .attendee { min-width: 0; }
  .attendee small { display: block; }
  .attendee-action { margin-left: auto; max-width: 50%; }
  @container (max-width: 540px) {
    .columns { grid-template-columns: minmax(0, 1fr); gap: 15px; }
    .columns > section { padding: 0; }
    .columns > section + section { border-left: 0; }
  }
  h3 { font-size: 13px; }
  .columns h3, .columns p { font-size: 14px; }
  h3 span { margin-left: 4px; font-weight: 500; }
  .description { position: relative; }
  p { margin: 6px 0 0; color: var(--muted); line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; }
  .preview { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .preview.measuring { position: absolute; visibility: hidden; width: 100%; }
  ul { margin: 7px 0 0; padding: 0; list-style: none; display: grid; gap: 5px; }
  li { display: flex; align-items: center; gap: 8px; overflow-wrap: anywhere; }
  .avatar { flex: none; display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; color: var(--accent); background: var(--accent-soft); font-size: 10px; }
  .text-link { padding: 0; min-height: 27px; border: 0; background: transparent; color: var(--accent); text-align: left; font-size: 12px; }
</style>
