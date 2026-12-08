<script lang="ts">
  import { untrack } from 'svelte'
  import { Bold, CheckSquare, Heading, Link2, Table2 } from '@lucide/svelte'
  import type { Words } from '../../../shared/i18n'
  import { documentMarkdown, renderMarkdown } from '../markdown'
  import Button from './Button.svelte'

  let { text, label, words, changed, openLink }: {
    text: string; label: string; words: Words; changed: (text: string) => void; openLink: (url: string) => void
  } = $props()
  let editor = $state<HTMLDivElement>()
  let source = $state(false)
  let linking = $state(false)
  let url = $state('')
  let selection: Range | undefined

  function enableTasks() {
    for (const box of editor?.querySelectorAll<HTMLInputElement>('input[type=checkbox]') ?? []) {
      box.disabled = false
      const item = box.closest('li')
      if (item) {
        item.classList.add('task')
        box.setAttribute('aria-label', item.textContent?.trim() || words.agendaItem)
      }
    }
  }

  $effect(() => {
    if (!editor || source) return
    editor.innerHTML = renderMarkdown(untrack(() => text))
    enableTasks()
  })

  function update() {
    if (editor) {
      enableTasks()
      changed(documentMarkdown(editor))
    }
  }

  function paste(event: ClipboardEvent) {
    event.preventDefault()
    document.execCommand('insertText', false, event.clipboardData?.getData('text/plain') ?? '')
  }

  function format(action: 'bold' | 'heading' | 'table' | 'task') {
    const current = document.getSelection()
    const inside = current?.anchorNode && editor?.contains(current.anchorNode)
    editor?.focus()
    if (editor && !inside) {
      current?.selectAllChildren(editor)
      current?.collapseToEnd()
    }
    if (action === 'bold') document.execCommand('bold')
    else if (action === 'heading') {
      const heading = current?.anchorNode?.parentElement?.closest('h1,h2,h3')?.tagName
      document.execCommand('formatBlock', false, ({ H1: 'h2', H2: 'h3', H3: 'p' } as Record<string, string>)[heading ?? ''] ?? 'h1')
    } else if (action === 'table') {
      const cell = current?.anchorNode?.parentElement?.closest('td,th')
      const table = cell?.closest('table')
      if (table instanceof HTMLTableElement && table.tBodies[0]) {
        const row = table.tBodies[0].insertRow()
        for (let i = 0; i < table.rows[0].cells.length; i++) row.insertCell().append(document.createElement('br'))
        current?.selectAllChildren(row.cells[0])
        current?.collapseToStart()
      } else {
        document.execCommand('insertHTML', false, '<table><thead><tr><th><br></th><th><br></th></tr></thead><tbody><tr><td><br></td><td><br></td></tr></tbody></table><p><br></p>')
      }
    } else {
      document.execCommand('insertHTML', false, '<ul><li><input type="checkbox"> <br></li></ul><p><br></p>')
    }
    update()
  }

  function startLink() {
    const current = document.getSelection()
    const range = current?.rangeCount ? current.getRangeAt(0) : undefined
    if (range && editor?.contains(range.commonAncestorContainer)) selection = range.cloneRange()
    else if (editor) {
      selection = document.createRange()
      selection.selectNodeContents(editor)
      selection.collapse(false)
    }
    url = ''
    linking = true
  }

  function insertLink() {
    if (!editor || !selection || !/^https?:\/\/[^\s]+$/i.test(url)) return
    editor.focus()
    const current = document.getSelection()
    current?.removeAllRanges()
    current?.addRange(selection)
    if (selection.collapsed) {
      const anchor = document.createElement('a')
      anchor.textContent = url
      anchor.href = url
      document.execCommand('insertHTML', false, anchor.outerHTML)
    } else document.execCommand('createLink', false, url)
    linking = false
    update()
  }
</script>

<div class="editor">
  <div class="row tools" role="group" aria-label={words.agendaFormat}
    onpointerdown={(event) => { if ((event.target as Element).closest('button')) event.preventDefault() }}>
    {#if !source}
      <Button tone="icon" label={words.insertHeading} onclick={() => format('heading')}><Heading /></Button>
      <Button tone="icon" label={words.insertBold} onclick={() => format('bold')}><Bold /></Button>
      <Button tone="icon" label={words.insertAgendaLink} onclick={startLink}><Link2 /></Button>
      <Button tone="icon" label={words.insertTable} onclick={() => format('table')}><Table2 /></Button>
      <Button tone="icon" label={words.insertAgendaTask} onclick={() => format('task')}><CheckSquare /></Button>
    {/if}
    <button type="button" class="text-link source" aria-pressed={source} onclick={() => { linking = false; source = !source }}>
      {source ? words.agendaRich : 'Markdown'}
    </button>
  </div>
  {#if linking}
    <form class="row link" onsubmit={(event) => { event.preventDefault(); insertLink() }}>
      <input type="url" bind:value={url} aria-label={words.insertAgendaLink} placeholder="https://" required />
      <Button type="submit">{words.insertAgendaLink}</Button>
      <Button onclick={() => { linking = false }}>{words.cancel}</Button>
    </form>
  {/if}
  {#if source}
    <textarea spellcheck="false" aria-label={label} maxlength="64000" value={text}
      oninput={(event) => changed(event.currentTarget.value)}></textarea>
  {:else}
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions (contenteditable is a keyboard-operated textbox) -->
    <div class="rich" bind:this={editor} role="textbox" aria-multiline="true" aria-label={label}
      contenteditable="true" tabindex="0" oninput={update} onchange={update} onpaste={paste}
      onkeydown={(event) => {
        const target = event.target as HTMLElement
        if (event.key === 'Enter' && target instanceof HTMLAnchorElement) { event.preventDefault(); openLink(target.href) }
      }}
      onclick={(event) => {
        const link = (event.target as Element).closest('a[href]')
        if (!(link instanceof HTMLAnchorElement)) return
        event.preventDefault()
        if (event.ctrlKey || event.metaKey) openLink(link.href)
      }}></div>
  {/if}
</div>

<style>
  .editor { display: flex; flex-direction: column; min-height: 0; height: 100%; }
  .tools { gap: 3px; padding: 2px; margin: 0 16px; border-block: 1px solid var(--line); }
  .tools :global(.icon) { width: 28px; min-height: 29px; padding: 4px; }
  .source { margin-inline-start: auto; font-size: 12px; }
  .link { padding: 4px 16px; flex-wrap: wrap; }
  .link input { flex: 1; min-width: 105px; }
  textarea, .rich { flex: 1; min-height: 0; overflow: auto; padding: 12px 16px; scrollbar-width: thin; }
  textarea { resize: none; margin: 7px 16px; width: calc(100% - 32px); font-family: Consolas, monospace; }
  .rich { font-size: 13px; line-height: 1.55; overflow-wrap: anywhere; }
  .rich:focus { outline-offset: -2px; }
  .rich :global(> * + *) { margin-block-start: 9px; }
  .rich :global(h1) { font-size: 20px; }
  .rich :global(h2) { font-size: 17px; }
  .rich :global(h3) { font-size: 14px; }
  .rich :global(table) { width: 100%; border-collapse: collapse; }
  .rich :global(:is(td, th)) { border: 1px solid var(--line-strong); padding: 5px 8px; text-align: start; min-width: 32px; }
  .rich :global(th) { background: var(--soft); }
  .rich :global(td:has(:focus)), .rich :global(td::selection) { background: var(--accent-soft); }
  .rich :global(a[href]) { color: var(--accent); text-underline-offset: 2px; }
  .rich :global(ul), .rich :global(ol) { padding-inline-start: 18px; }
  .rich :global(li) { margin-block: 3px; }
  .rich :global(li.task) { list-style: none; margin-inline-start: -18px; }
  .rich :global(input[type=checkbox]) { margin: 0 5px 0 0; vertical-align: -2px; }
  .rich :global(li:has(> input:checked)) { color: var(--muted); }
</style>
