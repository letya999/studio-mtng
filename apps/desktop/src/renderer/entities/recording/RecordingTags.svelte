<script lang="ts">
  import type { TagColor } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import TagChip from './TagChip.svelte'
  import TagPicker from './TagPicker.svelte'
  import { tagKey } from './tagSelection'

  let { tags, allTags, colors = {}, words, saveTags, renameTag, setColor, label }: {
    tags: string[]; allTags: string[]; colors?: Record<string, TagColor>; words: Words
    saveTags?: (tags: string[]) => Promise<void>; renameTag?: (oldTag: string, newTag: string) => Promise<void>
    setColor?: (tag: string, color: TagColor) => Promise<void>; label?: string
  } = $props()
  const id = $props.id()
  const palette: [TagColor, keyof Words, string][] = [
    ['gray', 'tagGray', '#929aa9'], ['pink', 'tagPink', '#cc8ca6'], ['lilac', 'tagLilac', '#a68acc'],
    ['blue', 'tagBlue', '#78a6df'], ['sage', 'tagSage', '#82b29a'], ['sand', 'tagSand', '#c6ab77'],
  ]
  let busy = $state(false)
  let error = $state('')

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
      {#each tags as tag, index (tagKey(tag))}
        {@const target = setColor ? 'tag-palette-' + id + '-' + index : undefined}
        <TagChip {tag} color={colors[tag]} palette={target} />
        {#if target && setColor}
          <div id={target} popover="auto" role="dialog" aria-label={words.tagColor + ' · ' + tag} tabindex="-1" class="palette">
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
      {#if saveTags}
        <TagPicker options={allTags} value={tags} {colors} {words} label={label ?? words.editRecordingTags}
          save={saveTags} rename={renameTag} />
      {/if}
    </div>
    {#if error}<p class="small" role="alert">{error}</p>{/if}
  </div>
{/if}

<style>
  .recording-tags { display: grid; gap: 7px; }
  .tag-line { gap: 7px; }
  .palette { position: fixed; position-area: bottom span-right; position-try-fallbacks: flip-inline, flip-block;
    inset: auto; margin: 4px 0; padding: 9px 10px; border: 1px solid var(--line-strong); border-radius: 8px;
    background: var(--surface); color: var(--ink); }
  .palette:popover-open { display: grid; gap: 7px; }
  .palette .row { gap: 7px; }
  .swatch { width: 19px; height: 19px; border-radius: 50%; padding: 0; border: 1px solid var(--line); background: var(--tint); }
  .swatch[aria-pressed='true'] { outline: 1px solid var(--ink); outline-offset: 2px; }
</style>
