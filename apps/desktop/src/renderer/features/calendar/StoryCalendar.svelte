<script lang="ts">
  import { wordsFor } from '../../../shared/i18n'
  import type { Locale } from '../../../shared/contracts'
  import { demo } from '../../shared/fixture'
  import CalendarGrid from '../../entities/calendar/CalendarGrid.svelte'
  let { locale, empty }: { locale: Locale; empty: boolean } = $props()
  const sourceLabels = { [demo.events[0].id]: 'Product · Google Calendar' }
</script>

<div style="height: 610px; background: var(--surface)">
  <CalendarGrid events={empty ? [] : demo.events} jobs={[]} {sourceLabels} {locale} words={wordsFor(locale)}
    view="timeGridWeek" date={new Date(2026, 10, 25)} changed={() => {}} select={() => {}} />
</div>
