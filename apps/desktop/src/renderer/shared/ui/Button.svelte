<script lang="ts">
  import type { Snippet } from 'svelte'
  let {
    children, onclick, disabled = false, label, tone = 'plain', type = 'button',
  }: {
    children: Snippet; onclick?: () => void; disabled?: boolean; label?: string
    tone?: 'plain' | 'primary' | 'record' | 'icon'; type?: 'button' | 'submit'
  } = $props()
</script>

<button {type} class={`button ${tone}`} {onclick} {disabled} aria-label={label} title={label}>
  {@render children()}
</button>
