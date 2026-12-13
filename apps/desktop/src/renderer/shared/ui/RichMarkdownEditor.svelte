<script lang="ts">
  import { untrack } from 'svelte'
  import { Bold, CheckSquare, Columns2, Heading, Link2, List, ListOrdered, Rows2, Table2 } from '@lucide/svelte'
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
  let inTable = $state(false)
  let selection: Range | undefined

  function enableTasks() {
    for (const box of editor?.querySelectorAll<HTMLInputElement>('input[type=checkbox]') ?? []) {
      box.disabled = false
      const item = box.closest('li')
      if (item) {
        item.classList.add('task')
        box.contentEditable = 'false'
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

  function selectedElement(current = document.getSelection()) {
    const node = current?.anchorNode
    if (!node || !editor?.contains(node)) return
    return node instanceof Element ? node : node.parentElement
  }

  function placeCaret(element: Element, atStart = true) {
    const current = document.getSelection()
    const range = document.createRange()
    range.selectNodeContents(element)
    range.collapse(atStart)
    current?.removeAllRanges()
    current?.addRange(range)
  }

  function format(action: 'bold' | 'heading' | 'table' | 'row' | 'column' | 'task' | 'bullets' | 'numbered') {
    const current = document.getSelection()
    const inside = current?.anchorNode && editor?.contains(current.anchorNode)
    editor?.focus()
    if (editor && !inside) {
      current?.selectAllChildren(editor)
      current?.collapseToEnd()
    }
    if (action === 'bold') document.execCommand('bold')
    else if (action === 'bullets' || action === 'numbered') {
      document.execCommand(action === 'bullets' ? 'insertUnorderedList' : 'insertOrderedList')
    }
    else if (action === 'heading') {
      const heading = selectedElement(current)?.closest('h1,h2,h3')?.tagName
      document.execCommand('formatBlock', false, ({ H1: 'h2', H2: 'h3', H3: 'p' } as Record<string, string>)[heading ?? ''] ?? 'h1')
    } else if (action === 'table') {
      document.execCommand('insertHTML', false, '<table><thead><tr><th><br></th><th><br></th></tr></thead><tbody><tr><td><br></td><td><br></td></tr></tbody></table><p><br></p>')
    } else if (action === 'row' || action === 'column') {
      const cell = selectedElement(current)?.closest('td,th')
      if (!(cell instanceof HTMLTableCellElement)) return
      const row = cell.parentElement as HTMLTableRowElement
      const table = cell.closest('table')!
      if (action === 'row') {
        const body = table.tBodies[0] ?? table.createTBody()
        const next = body.insertRow(row.parentElement === body ? row.sectionRowIndex + 1 : 0)
        for (let index = 0; index < table.rows[0].cells.length; index++) next.insertCell().append(document.createElement('br'))
        placeCaret(next.cells[cell.cellIndex])
      } else {
        const column = cell.cellIndex
        for (const entry of table.rows) {
          const previous = entry.cells[column]
          const next = document.createElement(previous?.tagName === 'TH' ? 'th' : 'td')
          next.append(document.createElement('br'))
          if (previous) previous.after(next)
          else entry.append(next)
          if (entry === row) placeCaret(next)
        }
      }
    } else {
      document.execCommand('insertHTML', false, '<ul><li><input data-new-task type="checkbox"> <br></li></ul><p><br></p>')
      const box = editor?.querySelector('[data-new-task]')
      if (box) {
        box.removeAttribute('data-new-task')
        const caret = document.createRange()
        caret.setStartAfter(box.nextSibling?.nodeType === Node.TEXT_NODE ? box.nextSibling : box)
        caret.collapse(true)
        current?.removeAllRanges()
        current?.addRange(caret)
      }
    }
    update()
  }

  function enter(event: KeyboardEvent) {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
    const target = event.target
    if (target instanceof HTMLAnchorElement) { event.preventDefault(); openLink(target.href); return }
    const current = document.getSelection()
    const item = selectedElement(current)?.closest('li')
    const range = current?.rangeCount ? current.getRangeAt(0) : undefined
    if (!item?.classList.contains('task') || !range || !item.contains(range.endContainer)) return
    const list = item.parentElement!
    event.preventDefault()
    if (!(item.textContent?.trim()) && !item.querySelector('ul,ol')) {
      const paragraph = document.createElement('p')
      paragraph.append(document.createElement('br'))
      if (item.nextElementSibling) {
        const tail = list.cloneNode(false)
        while (item.nextElementSibling) tail.appendChild(item.nextElementSibling)
        list.after(paragraph, tail)
      } else list.after(paragraph)
      item.remove()
      if (!list.childElementCount) list.remove()
      placeCaret(paragraph)
    } else {
      range.deleteContents()
      range.setEnd(item, item.childNodes.length)
      const tail = range.extractContents()
      const previousBox = tail.querySelector('input[type=checkbox]')
      if (previousBox && previousBox.closest('li') === null) {
        item.prepend(previousBox)
      }
      const next = document.createElement('li')
      const box = document.createElement('input')
      box.type = 'checkbox'
      const spacing = document.createTextNode(' ')
      next.append(box, spacing, tail)
      if (!next.textContent?.trim()) next.append(document.createElement('br'))
      item.after(next)
      const caret = document.createRange()
      caret.setStartAfter(spacing)
      caret.collapse(true)
      current?.removeAllRanges()
      current?.addRange(caret)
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

<svelte:document onselectionchange={() => { inTable = !!selectedElement()?.closest('td,th') }} />

<div class="editor">
  <div class="row tools" role="group" aria-label={words.agendaFormat}
    onpointerdown={(event) => { if ((event.target as Element).closest('button')) event.preventDefault() }}>
    {#if !source}
      <Button tone="icon" label={words.insertHeading} onclick={() => format('heading')}><Heading /></Button>
      <Button tone="icon" label={words.insertBold} onclick={() => format('bold')}><Bold /></Button>
      <Button tone="icon" label={words.insertAgendaLink} onclick={startLink}><Link2 /></Button>
      <Button tone="icon" label={words.insertBulletedList} onclick={() => format('bullets')}><List /></Button>
      <Button tone="icon" label={words.insertNumberedList} onclick={() => format('numbered')}><ListOrdered /></Button>
      <Button tone="icon" label={words.insertTable} onclick={() => format('table')}><Table2 /></Button>
      {#if inTable}
        <Button tone="icon" label={words.addTableRow} onclick={() => format('row')}><Rows2 /></Button>
        <Button tone="icon" label={words.addTableColumn} onclick={() => format('column')}><Columns2 /></Button>
      {/if}
      <Button tone="icon" label={words.insertAgendaTask} onclick={() => format('task')}><CheckSquare /></Button>
    {/if}
    <button type="button" class="text-link source" aria-pressed={source} onclick={() => { linking = false; source = !source }}>
      {source ? words.agendaRich : 'Markdown'}
    </button>
  </div>
  {#if linking}
    <div class="row link">
      <input type="url" bind:value={url} aria-label={words.insertAgendaLink} placeholder="https://"
        onkeydown={(event) => {
          if (event.key !== 'Enter') return
          event.preventDefault()
          insertLink()
        }} />
      <Button onclick={insertLink}>{words.insertAgendaLink}</Button>
      <Button onclick={() => { linking = false }}>{words.cancel}</Button>
    </div>
  {/if}
  {#if source}
    <textarea spellcheck="false" aria-label={label} maxlength="64000" value={text}
      oninput={(event) => changed(event.currentTarget.value)}></textarea>
  {:else}
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions (contenteditable is a keyboard-operated textbox) -->
    <div class="rich" bind:this={editor} role="textbox" aria-multiline="true" aria-label={label}
      contenteditable="true" tabindex="0" oninput={update} onchange={update} onpaste={paste}
      onkeydown={enter}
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
  .tools { flex-wrap: wrap; gap: 3px; padding: 2px; margin: 0 16px; border-block: 1px solid var(--line); }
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
