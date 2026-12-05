<script lang="ts">
  import { Pencil } from '@lucide/svelte'
  import type { TagColor } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import TagChip from './TagChip.svelte'

  let { tags, allTags, colors = {}, words, saveTags, renameTag, setColor }: {
    tags: string[]; allTags: string[]; colors?: Record<string, TagColor>; words: Words
    saveTags?: (tags: string[]) => Promise<void>; renameTag?: (oldTag: string, newTag: string) => Promise<void>
    setColor?: (tag: string, color: TagColor) => Promise<void>
  } = $props()
  const id = $props.id()
  const palette: [TagColor, keyof Words, string][] = [
    ['gray', 'tagGray', '#929aa9'], ['pink', 'tagPink', '#cc8ca6'], ['lilac', 'tagLilac', '#a68acc'],
    ['blue', 'tagBlue', '#78a6df'], ['sage', 'tagSage', '#82b29a'], ['sand', 'tagSand', '#c6ab77'],
  ]
  let editing = $state(false)
  let tagText = $state('')
  let renameFrom = $state('')
  let renameTo = $state('')
  let busy = $state(false)
  let error = $state('')

  function editTags() {
    tagText = tags.join(', ')
    renameFrom = allTags[0] ?? ''
    renameTo = ''
    error = ''
    editing = !editing
  }

  async function perform(task: () => Promise<void>) {
    if (busy) return false
    busy = true
    error = ''
    try { await task(); return true }
    catch (cause) { error = String((cause as Error).message ?? cause); return false }
    finally { busy = false }
  }
</script>

{#if tags.length || saveTags}
  <div class="recording-tags">
    <div class="row wrap tag-line">
      {#if tags.length}<span class="small muted">{words.recordingTags}</span>{/if}
      {#each tags as tag, index (tag)}
        {@const target = setColor ? 'tag-palette-' + id + '-' + index : undefined}
        <TagChip {tag} color={colors[tag]} palette={target} />
        {#if target && setColor}
          <div id={target} popover="auto" role="dialog" aria-label={words.tagColor + ' · ' + tag} class="palette">
            <span class="small">{words.tagColor}</span>
            <div class="row">
              {#each palette as [color, label, tint] (color)}
                <button type="button" class="swatch" style:--tint={tint} aria-label={words[label]} title={words[label]}
                  aria-pressed={(colors[tag] ?? 'gray') === color} disabled={busy}
                  onclick={(event) => {
                    const menu = event.currentTarget.closest('[popover]') as HTMLElement | null
                    void perform(() => setColor(tag, color)).then((saved) => { if (saved) menu?.hidePopover() })
                  }}></button>
              {/each}
            </div>
          </div>
        {/if}
      {/each}
      {#if saveTags}<button type="button" class="text-link small row" onclick={editTags}><Pencil />{words.editRecordingTags}</button>{/if}
    </div>
    {#if editing && saveTags}
      <form class="tag-edit" onsubmit={(event) => {
        event.preventDefault()
        void perform(() => saveTags(tagText.split(',').map((tag) => tag.trim()).filter(Boolean)))
          .then((saved) => { if (saved) editing = false })
      }}>
        <label class="field">{words.recordingTags}<input bind:value={tagText} placeholder={words.meetingTagsHint} maxlength="400" /></label>
        <div class="row wrap">
          <Button type="submit" tone="primary" disabled={busy}>{words.save}</Button>
          <Button disabled={busy} onclick={() => { editing = false }}>{words.cancel}</Button>
        </div>
      </form>
      {#if renameTag && allTags.length}
        <form class="tag-edit" onsubmit={(event) => {
          event.preventDefault()
          if (renameFrom && renameTo.trim()) void perform(() => renameTag(renameFrom, renameTo.trim()))
            .then((saved) => { if (saved) { renameTo = ''; tagText = tags.join(', ') } })
        }}>
          <span class="small muted">{words.renameTagEverywhere}</span>
          <div class="row wrap">
            <select bind:value={renameFrom} aria-label={words.renameTagEverywhere}>
              {#each allTags as tag}<option value={tag}>{tag}</option>{/each}
            </select>
            <input bind:value={renameTo} placeholder={words.newTagName} aria-label={words.newTagName} maxlength="50" />
            <Button type="submit" disabled={busy || !renameFrom || !renameTo.trim()}>{words.renameTag}</Button>
          </div>
        </form>
      {/if}
    {/if}
    {#if error}<p class="small" role="alert">{error}</p>{/if}
  </div>
{/if}

<style>
  .recording-tags { display: grid; gap: 7px; }
  .tag-line { gap: 7px; }
  .text-link { min-height: 26px; gap: 4px; }
  .text-link :global(svg) { width: 13px; height: 13px; }
  .tag-edit { display: grid; gap: 7px; padding: 9px; border: 1px solid var(--line); border-radius: 7px; }
  .palette { position: fixed; position-area: bottom span-right; position-try-fallbacks: flip-inline, flip-block;
    inset: auto; margin: 4px 0; padding: 9px 10px; border: 1px solid var(--line-strong); border-radius: 8px;
    background: var(--surface); color: var(--ink); }
  .palette:popover-open { display: grid; gap: 7px; }
  .palette .row { gap: 7px; }
  .swatch { width: 19px; height: 19px; border-radius: 50%; padding: 0; border: 1px solid var(--line); background: var(--tint); }
  .swatch[aria-pressed='true'] { outline: 1px solid var(--ink); outline-offset: 2px; }
</style>
