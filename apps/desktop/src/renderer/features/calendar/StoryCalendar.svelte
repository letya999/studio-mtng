<script lang="ts">
  import { messages } from '../../../shared/i18n'
  import type { Locale } from '../../../shared/contracts'
  import { demo } from '../../shared/fixture'
  import CalendarGrid from './CalendarGrid.svelte'
  let { locale, theme, empty }: { locale: Locale; theme: 'light' | 'dark'; empty: boolean } = $props()
  $effect(() => { document.documentElement.dataset.theme = theme })
</script>

<div style="height: 610px; background: var(--surface)">
  <CalendarGrid events={empty ? [] : demo.events} jobs={[]} {locale} words={messages}
    view="timeGridWeek" date={new Date(2026, 10, 25)} changed={() => {}} select={() => {}} />
</div>
