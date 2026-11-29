<script lang="ts">
  import DOMPurify from 'dompurify'
  import { Marked } from 'marked'
  import { onMount } from 'svelte'

  let { text, openLink }: { text: string; openLink?: (url: string) => void } = $props()
  let content = $state<HTMLDivElement>()
  const parser = new Marked({ gfm: true, async: false })
  parser.use({ renderer: { html: () => '', image: () => '' } })
  const html = $derived(DOMPurify.sanitize(parser.parse(text, { async: false }), {
    ALLOWED_TAGS: [
      'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ol', 'ul', 'li', 'blockquote', 'pre', 'code',
      'b', 'strong', 'em', 'del', 'hr', 'br', 'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'input',
    ],
    ALLOWED_ATTR: ['href', 'title', 'start', 'align', 'type', 'checked', 'disabled'],
    ALLOWED_URI_REGEXP: /^https?:\/\//i,
    ALLOW_DATA_ATTR: false,
  }))

  function follow(event: MouseEvent) {
    const link = event.target instanceof Element ? event.target.closest('a') : null
    if (!link) return
    event.preventDefault()
    if (link.hasAttribute('href')) openLink?.(link.href)
  }

  onMount(() => {
    const container = content
    container?.addEventListener('click', follow)
    return () => container?.removeEventListener('click', follow)
  })
</script>

<div class="markdown" role="document" bind:this={content}>
  {@html html}
</div>

<style>
  .markdown { font-size: 13px; line-height: 1.65; overflow-wrap: anywhere; min-width: 0; }
  .markdown :global(> * + *) { margin-top: 12px; }
  .markdown :global(h1) { font-size: 22px; }
  .markdown :global(h2) { font-size: 18px; }
  .markdown :global(:is(h3, h4, h5, h6)) { font-size: 14px; }
  .markdown :global(a[href]) { color: var(--accent); }
  .markdown :global(pre) { white-space: pre-wrap; }
  .markdown :global(:is(pre, blockquote)) { padding: 8px 12px; margin-inline: 0; background: var(--soft); border-radius: 5px; }
  .markdown :global(code) { font-size: .95em; }
  .markdown :global(li) { margin-block: 3px; }
  .markdown :global(:is(ul, ol)) { padding-inline-start: 25px; }
  .markdown :global(table) { display: block; max-width: 100%; overflow-x: auto; border-collapse: collapse; }
  .markdown :global(:is(th, td)) { border: 1px solid var(--line-strong); padding: 5px 9px; }
  .markdown :global(th) { background: var(--soft); text-align: start; }
  .markdown :global(hr) { border: 0; border-top: 1px solid var(--line); }
</style>
