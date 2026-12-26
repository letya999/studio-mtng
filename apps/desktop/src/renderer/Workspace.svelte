<script lang="ts">
  import type { Snippet } from 'svelte'
  import { Bot, CalendarDays, CalendarPlus, Captions, ChevronLeft, ChevronRight, Cloud, FileText,
    HardDrive, Inbox, PanelLeftClose, PanelLeftOpen, Settings2, Users } from '@lucide/svelte'
  import type { Locale } from '../shared/contracts'
  import type { Words } from '../shared/i18n'
  import Button from './shared/ui/Button.svelte'
  import MiniCalendar from './features/calendar/MiniCalendar.svelte'

  const sidebar = [
    { id: 'calendar', icon: CalendarDays }, { id: 'inbox', icon: Inbox },
    { id: 'library', icon: Captions }, { id: 'archive', icon: Cloud },
    { id: 'people', icon: Users }, { id: 'models', icon: HardDrive },
    { id: 'prompts', icon: FileText }, { id: 'aiAgents', icon: Bot },
    { id: 'settings', icon: Settings2 },
  ] as const
  const views = [
    { id: 'timeGridDay', label: 'day' }, { id: 'timeGridWeek', label: 'week' },
    { id: 'dayGridMonth', label: 'month' }, { id: 'listWeek', label: 'agenda' },
  ] as const

  type Section = typeof sidebar[number]['id']
  let { section, words, locale, date, view = $bindable(), active, sidebarClosed, go, toggle,
    goDate, createEvent, pageTitle, heading, tools, children, settingsNav, calendars, footer,
    server = false, locked = false }: {
    section: Section; words: Words; locale: Locale; date: Date; view: string
    active: number; sidebarClosed: boolean; toggle: () => void; go: (next: Section) => void
    goDate: (value: Date) => void; createEvent?: () => void; pageTitle: string; heading?: string
    tools?: Snippet; children: Snippet; settingsNav?: Snippet; calendars?: Snippet; footer?: Snippet
    server?: boolean; locked?: boolean
  } = $props()
  function move(by: number) {
    if (view === 'dayGridMonth') goDate(new Date(date.getFullYear(), date.getMonth() + by, 1))
    else goDate(new Date(date.getFullYear(), date.getMonth(),
                        date.getDate() + by * (view === 'timeGridDay' ? 1 : 7)))
  }
</script>

  <div class="workspace" class:sidebar-closed={sidebarClosed} class:server>
    {#if !sidebarClosed}
    {#if server}<button class="shade" aria-label={words.close} onclick={toggle}></button>{/if}
    <aside class="sidebar" id="workspace-sidebar">
      {#if section === 'settings' && settingsNav}
        {@render settingsNav()}
      {:else}
      <div class="identity">
        <div class="mark"><CalendarDays /></div>
        <div><strong>{words.appName}</strong><div class="small muted">{server ? words.archive : words.workspace}</div></div>
      </div>
      <nav aria-label={words.workspace}>
        {#each sidebar.filter(item => !server || item.id !== 'archive') as item}
          <button type="button" class:chosen={section === item.id} aria-current={section === item.id ? 'page' : undefined}
            data-log={'nav.' + item.id}
            disabled={locked} onclick={() => go(item.id)}>
            <item.icon /><span>{words[item.id]}</span>
            {#if item.id === 'inbox' && active}<small>{active}</small>{/if}
          </button>
        {/each}
      </nav>
      {#if section === 'calendar'}
      <hr class="separator" />
      <MiniCalendar {date} {locale} {words} select={goDate} />
      {@render calendars?.()}
      {/if}
      {@render footer?.()}
      {/if}
    </aside>
    {/if}

    <div class="work-area">
      <header class="topbar">
        <div class="row wrap">
          <Button tone="icon" label={sidebarClosed ? words.showSidebar : words.hideSidebar}
            onclick={() => { toggle() }}>
            {#if sidebarClosed}<PanelLeftOpen />{:else}<PanelLeftClose />{/if}
          </Button>
          {#if section === 'calendar'}
            <div class="row arrows">
              <Button tone="icon" label={words.previous} onclick={() => move(-1)}><ChevronLeft /></Button>
              <Button tone="icon" label={words.next} onclick={() => move(1)}><ChevronRight /></Button>
            </div>
            <Button onclick={() => goDate(new Date())}>{words.today}</Button>
          {/if}
          <h1>{section === 'calendar' ? pageTitle || words.calendar : heading || words[section]}</h1>
          {#if section === 'calendar'}
            <select class="calendar-view" aria-label={words.calendarView} bind:value={view}>
              {#each views as mode}<option value={mode.id}>{words[mode.label]}</option>{/each}
            </select>
            {#if createEvent}
              <Button onclick={createEvent}><CalendarPlus />{words.createCalendarEvent}</Button>
            {/if}
          {/if}
        </div>
        <div class="row top-actions wrap">
          {@render tools?.()}
        </div>
      </header>
      {@render children()}
    </div>
  </div>

<style>
  .workspace { height: 100%; min-height: 0; display: grid; grid-template-columns: 225px minmax(0, 1fr); }
  .workspace.sidebar-closed { grid-template-columns: minmax(0, 1fr); }
  .sidebar { display: flex; flex-direction: column; gap: 14px; overflow: auto; padding: 17px 16px 13px; background: var(--sidebar); border-right: 1px solid var(--line); }
  .identity { display: flex; gap: 11px; align-items: center; padding: 2px 3px 4px; }
  .identity strong { display: block; font-size: 17px; letter-spacing: -.035em; line-height: 1.3; }
  .mark { display: grid; place-items: center; width: 37px; height: 37px; background: var(--button); color: var(--button-ink); border-radius: 9px; }
  .mark :global(svg) { width: 21px; height: 21px; }
  nav { display: grid; gap: 3px; }
  nav button { border: 0; display: flex; background: transparent; align-items: center; text-align: left; }
  nav button { gap: 10px; min-height: 37px; border-radius: 7px; padding: 0 9px; color: var(--muted); width: 100%; }
  nav button span { flex: 1; }
  nav button:hover { background: var(--hover); }
  nav button.chosen { background: var(--accent-soft); color: var(--accent); font-weight: 650; }
  nav button small { background: var(--surface); color: var(--muted); padding: 2px 6px; border-radius: 5px; }
  .work-area { display: flex; flex-direction: column; min-width: 0; height: 100%; overflow: hidden; }
  .topbar { min-height: 68px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 11px 17px; }
  .topbar h1 { font-size: 24px; }
  .arrows { gap: 0; }
  .top-actions { flex-shrink: 0; }
  .top-actions :global(svg) { width: 15px; height: 15px; }
  .calendar-view { padding: 6px 8px; min-height: 33px; }

  .shade { display: none; }
  .top-actions { max-width: 100%; }
  @media(max-width: 960px) {
    .workspace { grid-template-columns: 187px minmax(0, 1fr); }
    .topbar h1 { font-size: 20px; }
  }
  @media(max-width: 760px) {
    .workspace.server { grid-template-columns: minmax(0,1fr); }
    .server .shade { display: block; position: fixed; inset: 0; border: 0; z-index: 12; background: #08182870; }
    .server .sidebar { position: fixed; inset: 0 auto 0 0; width: min(82vw, 255px); z-index: 13; }
    .server .topbar { padding: 10px; }
    .server .topbar h1 { font-size: 18px; }
    .server .top-actions { flex-shrink: 1; gap: 4px; }
  }
</style>
