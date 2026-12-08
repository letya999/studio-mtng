<script lang="ts">
  import type { Snippet } from 'svelte'
  let {
    children, onclick, disabled = false, label, expanded, tone = 'plain', type = 'button',
  }: {
    children: Snippet; onclick?: () => void; disabled?: boolean; label?: string
    expanded?: boolean
    tone?: 'plain' | 'primary' | 'record' | 'icon'; type?: 'button' | 'submit'
  } = $props()
</script>

<button {type} class={`button ${tone}`} {onclick} {disabled} aria-label={label} aria-expanded={expanded} title={label}>
  {@render children()}
</button>
