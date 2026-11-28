<script lang="ts">
  import { ChevronLeft, ChevronRight } from '@lucide/svelte'
  import type { Locale } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import { dateLabel, dayKey } from '../../shared/dates'
  let { date, locale, words, select }: {
    date: Date; locale: Locale; words: Words; select: (date: Date) => void
  } = $props()
  const today = dayKey()
  let selected = $derived(dayKey(date))
  let month = $state(new Date())
  $effect(() => {
    month = new Date(date.getFullYear(), date.getMonth(), 1)
  })
  const titles = $derived(Array.from({ length: 7 }, (_, index) =>
    dateLabel(new Date(2026, 0, 5 + index), locale, { weekday: 'short' }).replace('.', ''),
  ))
  const days = $derived.by(() => {
    const first = 1 - ((month.getDay() + 6) % 7)
    return Array.from({ length: 42 }, (_, index) =>
      new Date(month.getFullYear(), month.getMonth(), first + index),
    )
  })
  function move(by: number) { month = new Date(month.getFullYear(), month.getMonth() + by, 1) }
</script>

<div class="mini">
  <div class="row spread mini-title">
    <strong>{dateLabel(month, locale, { month: 'long', year: 'numeric' })}</strong>
    <div class="row">
      <Button tone="icon" label={words.previous} onclick={() => move(-1)}><ChevronLeft /></Button>
      <Button tone="icon" label={words.next} onclick={() => move(1)}><ChevronRight /></Button>
    </div>
  </div>
  <div class="month-grid">
    {#each titles as title}<span>{title}</span>{/each}
    {#each days as day (dayKey(day))}
      <button type="button" class:outside={day.getMonth() !== month.getMonth()}
        class:current={dayKey(day) === today} class:selected={dayKey(day) === selected}
        aria-label={dateLabel(day, locale, { day: 'numeric', month: 'long', year: 'numeric' })}
        aria-pressed={dayKey(day) === selected} onclick={() => select(day)}>
        {day.getDate()}
      </button>
    {/each}
  </div>
</div>

<style>
  .mini-title { min-height: 35px; padding-left: 2px; font-size: 12px; }
  .mini-title strong { text-transform: capitalize; font-weight: 640; }
  .mini-title :global(.row) { gap: 0; }
  .mini-title :global(.button.icon) { width: 25px; min-height: 28px; }
  .mini-title :global(svg) { width: 14px; height: 14px; }
  .month-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; }
  .month-grid span { text-align: center; color: var(--subtle); font-size: 11px; padding: 4px 0; }
  .month-grid button { padding: 0; height: 26px; border: 0; border-radius: 6px; background: none; font-size: 12px; }
  .month-grid button:hover { background: var(--hover); }
  .month-grid .outside { color: var(--subtle); opacity: .7; }
  .month-grid .current { font-weight: 700; color: var(--accent); }
  .month-grid .selected { background: var(--accent-soft); color: var(--accent); font-weight: 670; }
</style>
