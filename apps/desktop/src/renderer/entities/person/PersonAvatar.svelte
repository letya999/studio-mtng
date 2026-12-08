<script lang="ts">
  let { name, large = false }: { name: string; large?: boolean } = $props()
  const initials = $derived(name.trim().split(/\s+/u).slice(0, 2)
    .map((part) => Array.from(part)[0] ?? '').join('').toLocaleUpperCase())
  const color = $derived(Array.from(name).reduce((sum, char) => sum + (char.codePointAt(0) ?? 0), 0) % 4)
</script>

<span class="avatar" class:large data-tint={color} aria-hidden="true">{initials}</span>

<style>
  .avatar {
    --avatar-color: #7aa7e2;
    display: grid; place-items: center; flex: none; width: 43px; height: 43px; border-radius: 12px;
    border: 1px solid color-mix(in srgb, var(--avatar-color) 36%, var(--line));
    background: color-mix(in srgb, var(--avatar-color) 23%, var(--surface)); color: var(--ink);
    font-size: 14px; font-weight: 690;
  }
  .avatar[data-tint='1'] { --avatar-color: #8ab9a0; }
  .avatar[data-tint='2'] { --avatar-color: #b598cf; }
  .avatar[data-tint='3'] { --avatar-color: #d3ad79; }
  .avatar.large { width: 60px; height: 60px; border-radius: 15px; font-size: 20px; }
</style>
