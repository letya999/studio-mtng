<script lang="ts">
  import { ChevronDown, Plus, Search, X } from '@lucide/svelte'
  import { tick } from 'svelte'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import type { SpeakerChoice, SpeakerOption } from './speakerChoices'

  let { words, label, scope, options, choose, description, pill = false, canCreate = true }: {
    words: Words; label: string; scope: string; options: SpeakerOption[]
    choose: (choice: SpeakerChoice) => Promise<void>; description?: string; pill?: boolean
    canCreate?: boolean
  } = $props()
  const id = $props.id()
  let menu = $state<HTMLDivElement>()
  let trigger = $state<HTMLButtonElement>()
  let search = $state<HTMLInputElement>()
  let newInput = $state<HTMLInputElement>()
  let query = $state('')
  let name = $state('')
  let adding = $state(false)
  let busy = $state(false)
  let error = $state('')
  const sections = $derived(
    (['suggested', 'meeting', 'people', 'voices'] as const).map((group) => ({
      group,
      rows: options.filter((option) => option.group === group && [option.name, ...option.emails]
        .some((value) => value.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))),
    })),
  )
  const labels = $derived({
    suggested: words.speakerSuggestion, meeting: words.currentMeetingPeople,
    people: words.otherPeople, voices: words.voiceLabels,
  })

  async function submit(choice: SpeakerChoice) {
    if (busy) return
    busy = true
    error = ''
    try {
      await choose(choice)
      menu?.hidePopover()
      trigger?.focus()
    } catch (reason) { error = reason instanceof Error ? reason.message : String(reason) }
    finally { busy = false }
  }

  async function toggle(open: boolean) {
    if (!open) return
    adding = false
    query = ''
    error = ''
    await tick()
    search?.focus()
  }

  async function create() {
    adding = true
    name = query.trim().includes('@') ? '' : query.trim()
    await tick()
    newInput?.focus()
  }

  function navigate(event: KeyboardEvent) {
    if (!['ArrowDown', 'ArrowUp'].includes(event.key) || adding) return
    const choices = [search, ...(menu?.querySelectorAll<HTMLButtonElement>('.choice:not(:disabled)') ?? [])]
    const current = choices.findIndex((choice) => choice === document.activeElement)
    if (current < 0) return
    event.preventDefault()
    choices[(current + (event.key === 'ArrowDown' ? 1 : choices.length - 1)) % choices.length]?.focus()
  }
</script>

<button bind:this={trigger} class="trigger" class:pill type="button" popovertarget={id} aria-haspopup="dialog">
  <span>{label}</span><ChevronDown />
</button>
<div bind:this={menu} {id} class="picker" popover="auto" role="dialog" aria-label={scope}
  tabindex="-1" ontoggle={(event) => void toggle(event.newState === 'open')} onkeydown={navigate}>
  <header>
    <strong>{adding ? words.addPerson : scope}</strong>
    <Button tone="icon" label={words.close} onclick={() => { menu?.hidePopover(); trigger?.focus() }}><X /></Button>
  </header>
  {#if description}<p class="muted small">{description}</p>{/if}
  {#if adding}
    <form class="stack" onsubmit={(event) => { event.preventDefault(); if (name.trim()) void submit({ create_name: name.trim() }) }}>
      <label class="field">{words.personName}<input bind:this={newInput} bind:value={name} maxlength="160" required /></label>
      <div class="row">
        <Button type="submit" tone="primary" disabled={busy || !name.trim()}>{words.save}</Button>
        <Button disabled={busy} onclick={() => { adding = false; void tick().then(() => search?.focus()) }}>{words.cancel}</Button>
      </div>
    </form>
  {:else}
    <label class="search"><Search /><input bind:this={search} bind:value={query} type="search"
      placeholder={words.personSearch} aria-label={words.personSearch}
      onkeydown={(event) => {
        const matches = sections.flatMap((section) => section.rows)
        if (event.key === 'Enter' && matches.length === 1) { event.preventDefault(); void submit(matches[0].choice) }
      }} /></label>
    <div class="results">
      {#each sections as { group, rows } (group)}
        {#if rows.length}
          <p class="muted small">{labels[group]}</p>
          {#each rows as option (option.key)}
            <button type="button" class="choice" disabled={busy} onclick={() => void submit(option.choice)}>
              {option.name}
              {#if option.emails[0]}<small class="muted">{option.emails[0]}</small>{/if}
            </button>
          {/each}
        {/if}
      {/each}
      {#if sections.every((section) => !section.rows.length)}<p class="muted small">{words.noPeopleMatches}</p>{/if}
    </div>
    {#if canCreate}<button type="button" class="choice create" disabled={busy} onclick={() => void create()}><Plus />{words.addPerson}</button>{/if}
  {/if}
  {#if error}<p class="small" role="alert">{error}</p>{/if}
</div>

<style>
  .trigger { display: inline-flex; align-items: center; text-align: left; max-width: 100%; padding: 4px 7px; gap: 4px; min-height: 27px;
    border: 1px solid var(--line-strong); border-radius: 5px; background: transparent; color: var(--ink); }
  .trigger span { min-width: 0; overflow-wrap: anywhere; }
  .trigger :global(svg) { width: 12px; height: 12px; flex: none; }
  .trigger.pill { border: 1px solid var(--line); border-radius: 5px; background: var(--soft); font-size: 12px; }
  .trigger:hover, .trigger:popover-open { background: var(--hover); }
  .picker { position: fixed; position-area: bottom span-right; position-try-fallbacks: flip-inline, flip-block, flip-block flip-inline;
    inset: auto; margin: 4px 0; width: min(310px, 90vw); max-height: 80vh; padding: 10px;
    border: 1px solid var(--line-strong); border-radius: 8px; background: var(--surface); color: var(--ink);
    box-shadow: 0 10px 24px #0004; overflow: auto; }
  .picker:popover-open { display: grid; gap: 7px; }
  header { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  header :global(.button) { min-height: 26px; width: 26px; }
  .search { position: relative; }
  .search :global(svg) { position: absolute; width: 14px; left: 9px; top: 50%; transform: translateY(-50%); pointer-events: none; }
  .search input { width: 100%; padding-left: 29px; }
  .results { max-height: min(250px, 40vh); overflow: auto; }
  .results p { padding: 5px 7px 2px; }
  .choice { display: grid; gap: 2px; width: 100%; border: 0; padding: 6px 8px; border-radius: 5px;
    background: transparent; text-align: left; overflow-wrap: anywhere; }
  .choice:hover, .choice:focus-visible { background: var(--accent-soft); }
  .create { display: flex; gap: 6px; align-items: center; border-top: 1px solid var(--line); border-radius: 0; }
  .create :global(svg) { width: 14px; }
</style>
