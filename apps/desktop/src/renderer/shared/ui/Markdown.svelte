<script lang="ts">
  import { onMount } from 'svelte'
  import { renderMarkdown } from '../markdown'

  let { text, openLink }: { text: string; openLink?: (url: string) => void } = $props()
  let content = $state<HTMLDivElement>()
  const html = $derived(renderMarkdown(text))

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
