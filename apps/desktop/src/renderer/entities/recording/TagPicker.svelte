<script lang="ts">
  import { ArrowLeft, ChevronDown, Pencil, Plus, Search, Tags, X } from '@lucide/svelte'
  import { onMount, tick } from 'svelte'
  import type { TagColor } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import TagChip from './TagChip.svelte'
  import { distinctTags, tagKey, tagName } from './tagSelection'

  let { options, value, words, label, colors = {}, change, save, rename, dismiss }: {
    options: string[]; value: string[]; words: Words; label: string; colors?: Record<string, TagColor>
    change?: (tags: string[]) => void; save?: (tags: string[]) => Promise<void>
    rename?: (old: string, next: string) => Promise<void>; dismiss?: () => void
  } = $props()
  const id = $props.id()
  let popover = $state<HTMLDivElement>()
  let trigger = $state<HTMLButtonElement>()
  let search = $state<HTMLInputElement>()
  let renameInput = $state<HTMLInputElement>()
  let query = $state('')
  let draft = $state<string[]>([])
  let editing = $state<string>()
  let nextName = $state('')
  let busy = $state(false)
  let error = $state('')
  const selection = $derived(save ? draft : value)
  const checked = $derived(new Set(selection.map(tagKey)))
  const names = $derived(distinctTags([...options, ...selection]))
  const matches = $derived(names.filter((tag) => tagKey(tag).includes(tagKey(query)))
    .sort((a, b) => a.localeCompare(b)))
  const newName = $derived(tagName(query))
  const canCreate = $derived(!!save && !!newName && newName.length <= 50
    && !names.some((tag) => tagKey(tag) === tagKey(newName)) && selection.length < 20)
  const nameExists = $derived(!!editing && names.some((tag) =>
    tagKey(tag) === tagKey(nextName) && tagKey(tag) !== tagKey(editing ?? '')))

  onMount(() => { if (dismiss) void onToggle(true) })

  function set(next: string[]) {
    if (save) draft = next
    else change?.(next)
  }

  function toggle(tag: string) {
    if (checked.has(tagKey(tag))) set(selection.filter((entry) => tagKey(entry) !== tagKey(tag)))
    else if (!save || selection.length < 20) set([...selection, tag])
  }

  async function onToggle(open: boolean) {
    if (!open) return
    draft = [...value]
    query = ''
    editing = undefined
    error = ''
    await tick()
    search?.focus()
  }

  function close() {
    if (dismiss) { dismiss(); return }
    if (popover?.matches(':popover-open')) popover.hidePopover()
    trigger?.focus()
  }

  function create() {
    if (!canCreate || busy) return
    set([...selection, newName])
    query = ''
    search?.focus()
  }

  async function startRename(tag: string) {
    editing = tag
    nextName = tag
    error = ''
    await tick()
    renameInput?.select()
  }

  async function returnToList() {
    editing = undefined
    error = ''
    await tick()
    search?.focus()
  }

  async function commit() {
    if (!save || busy) return
    busy = true
    error = ''
    try { await save([...draft]); close() }
    catch (cause) { error = cause instanceof Error ? cause.message : String(cause) }
    finally { busy = false }
  }

  async function renameSelected() {
    const old = editing
    const next = tagName(nextName)
    if (!rename || !old || !next || next === old || busy || nameExists) return
    busy = true
    error = ''
    try {
      await rename(old, next)
      draft = distinctTags(draft.map((tag) => tagKey(tag) === tagKey(old) ? next : tag))
      await returnToList()
    } catch (cause) { error = cause instanceof Error ? cause.message : String(cause) }
    finally { busy = false }
  }

  function navigate(event: KeyboardEvent) {
    if (!['ArrowDown', 'ArrowUp'].includes(event.key) || editing) return
    const choices = [search, ...(popover?.querySelectorAll<HTMLInputElement>('.choice input:not(:disabled)') ?? [])]
    const index = choices.findIndex((choice) => choice === document.activeElement)
    if (index === -1) return
    event.preventDefault()
    choices[(index + (event.key === 'ArrowDown' ? 1 : choices.length - 1)) % choices.length]?.focus()
  }
</script>

{#if !dismiss}<div class="tag-picker" class:standalone={!save}>
  <button bind:this={trigger} type="button" class="trigger" aria-haspopup="dialog" popovertarget={id}>
    {#if save}<Pencil />{:else}<Tags />{/if}
    <span>{label}</span>
    {#if !save && value.length}<strong aria-hidden="true">{value.length}</strong>{/if}
    <ChevronDown />
  </button>
  {#if !save && value.length}
    <div class="row wrap selected">
      {#each value as tag (tagKey(tag))}
        <button type="button" class="filter-chip" aria-label={words.removeTagFilter + ' · ' + tag}
          onclick={() => set(value.filter((item) => tagKey(item) !== tagKey(tag)))}>
          <TagChip {tag} color={colors[tag]} /><X />
        </button>
      {/each}
    </div>
  {/if}
</div>{/if}

<div bind:this={popover} {id} class:picker={!dismiss} class:embedded={!!dismiss}
  role={dismiss ? 'group' : 'dialog'} aria-label={dismiss ? undefined : label} tabindex="-1"
  popover={dismiss ? undefined : 'auto'} ontoggle={(event) => void onToggle(event.newState === 'open')} onkeydown={navigate}>
  {#if !dismiss || editing}<header>
    {#if editing}<Button tone="icon" label={words.selectTags} disabled={busy} onclick={() => void returnToList()}><ArrowLeft /></Button>{/if}
    <strong>{editing ? words.editTag + ' · ' + editing : label}</strong>
    {#if !dismiss}<Button tone="icon" label={words.close} onclick={close}><X /></Button>{/if}
  </header>{/if}
  {#if editing}
    <form class="stack" onsubmit={(event) => { event.preventDefault(); void renameSelected() }}>
      <p class="small muted">{words.renameTagScope}</p>
      <label class="field">{words.newTagName}<input bind:this={renameInput} bind:value={nextName} maxlength="50" required /></label>
      {#if nameExists}<p class="small" role="alert">{words.duplicateTag}</p>{/if}
      <Button type="submit" tone="primary" disabled={busy || nameExists || !nextName.trim() || tagName(nextName) === editing}>{words.renameTag}</Button>
    </form>
  {:else}
    <label class="search">
      <Search /><input bind:this={search} bind:value={query} type="search" maxlength="70"
        placeholder={words.findTag} aria-label={words.findTag} onkeydown={(event) => {
          if (event.key === 'Enter' && !busy) {
            event.preventDefault()
            const exact = matches.find((tag) => tagKey(tag) === tagKey(query))
            if (exact) toggle(exact)
            else if (canCreate) create()
            else if (matches.length === 1) toggle(matches[0])
          }
        }} />
    </label>
    {#if !save}<p class="small muted">{words.requireAllTags}</p>{/if}
    <div class="choices">
      {#each matches as tag (tagKey(tag))}
        <div class="choice">
          <label>
            <input type="checkbox" checked={checked.has(tagKey(tag))} aria-label={tag}
              disabled={busy || !!save && selection.length >= 20 && !checked.has(tagKey(tag))}
              onchange={() => toggle(tag)} />
            <TagChip {tag} color={colors[tag]} />
          </label>
          {#if rename && options.some((entry) => tagKey(entry) === tagKey(tag))}
            <Button tone="icon" label={words.editTag + ' · ' + tag} disabled={busy} onclick={() => void startRename(tag)}><Pencil /></Button>
          {/if}
        </div>
      {:else}<p class="muted small empty">{words.noMatchingTags}</p>{/each}
    </div>
    {#if canCreate}
      <button type="button" class="create row" disabled={busy} onclick={create}><Plus />{words.createTag} «{newName}»</button>
    {/if}
    {#if save}
      {#if selection.length >= 20}<p class="small muted">{words.tagLimit}</p>{/if}
      <footer class="row">
        <Button disabled={busy} onclick={close}>{words.cancel}</Button>
        <Button tone="primary" disabled={busy} onclick={() => void commit()}>{words.save}</Button>
      </footer>
    {:else if value.length}
      <footer><Button onclick={() => set([])}>{words.eraseSelection}</Button></footer>
    {/if}
  {/if}
  {#if error}<p class="small" role="alert">{error}</p>{/if}
</div>

<style>
  .tag-picker { min-width: 0; }
  .trigger { display: inline-flex; min-width: 0; max-width: 100%; align-items: center; gap: 7px; min-height: 29px;
    padding: 4px 8px; border: 1px solid var(--line-strong); border-radius: 6px; background: var(--surface); text-align: left; }
  .trigger:hover, .filter-chip:hover, .create:hover { background: var(--hover); }
  .standalone .trigger { width: 100%; min-height: 36px; }
  .trigger span { flex: 1; }
  .trigger :global(svg), .filter-chip :global(svg), .create :global(svg) { width: 13px; height: 13px; flex: none; }
  .trigger strong { font-size: 11px; color: var(--accent); }
  .selected { gap: 5px; margin-top: 7px; }
  .filter-chip { display: inline-flex; min-width: 0; max-width: 100%; align-items: center; gap: 2px;
    padding: 1px 2px; border: 0; background: transparent; border-radius: 5px; }
  .filter-chip :global(svg) { color: var(--muted); }
  .picker { position: fixed; position-area: bottom span-right; position-try-fallbacks: flip-inline, flip-block, flip-block flip-inline;
    inset: auto; margin: 4px 0; width: min(328px, calc(100vw - 24px)); max-height: calc(100vh - 24px); overflow: auto;
    border: 1px solid var(--line-strong); border-radius: 8px; padding: 10px; color: var(--ink);
    background: var(--surface); box-shadow: 0 10px 24px #0004; }
  .picker:popover-open, .embedded { display: grid; gap: 7px; }
  header { display: flex; align-items: center; gap: 6px; }
  header strong { flex: 1; overflow-wrap: anywhere; }
  .search { position: relative; }
  .search :global(svg) { position: absolute; width: 13px; left: 8px; top: 50%; transform: translateY(-50%); pointer-events: none; }
  .search input { width: 100%; padding-left: 27px; }
  .choices { max-height: min(270px, 38vh); overflow: auto; }
  .choice { display: flex; align-items: center; gap: 4px; padding: 2px 3px; border-radius: 5px; }
  .choice:hover, .choice:focus-within { background: var(--hover); }
  .choice label { display: flex; flex: 1; align-items: center; gap: 7px; min-width: 0; min-height: 29px; padding: 2px 4px; cursor: pointer; }
  .choice input { flex: none; accent-color: var(--accent); }
  .picker :global(.button.icon) { min-height: 26px; width: 26px; }
  .empty { padding: 8px 4px; }
  .create { width: 100%; min-height: 30px; padding: 4px 7px; gap: 6px; border: 0; border-radius: 5px;
    background: transparent; text-align: left; overflow-wrap: anywhere; color: var(--accent); }
  footer { padding-top: 6px; border-top: 1px solid var(--line); justify-content: flex-end; }
</style>
