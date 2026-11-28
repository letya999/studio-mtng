<script lang="ts">
  import Button from './Button.svelte'
  let { label, tone, disabled = false }:
    { label: string; tone: 'primary' | 'record' | 'plain'; disabled?: boolean } = $props()
</script>
<Button {tone} {disabled}>{label}</Button>
