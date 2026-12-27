<script lang="ts">
  import type { Snippet } from 'svelte'
  import { ArrowUpRight, Bot, CircleCheck, Plus, CalendarDays, CalendarPlus, Captions, ChevronLeft, ChevronRight, Cloud, FileText,
    HardDrive, Inbox, PanelLeftClose, PanelLeftOpen, Settings2, Users } from '@lucide/svelte'
  import { settingsGroups, webSettingsGroups, type SettingsSection } from './features/settings/sections'
  import { localCalendarColor, localCalendarKey } from './features/calendar/localMeetings'
  import { calendarVisible, type CalendarLayout } from './features/calendar/layout'
  import type { Desktop, Locale, Snapshot, WorkCalendar, WorkspaceApi } from '../shared/contracts'
  import type { Words } from '../shared/i18n'
  import Settings from './features/settings/Settings.svelte'
  import PeopleView from './features/library/PeopleView.svelte'
  import AgentSettings from './features/agents/AgentSettings.svelte'
  import PromptWorkspace from './features/prompts/PromptWorkspace.svelte'
  import ModelCatalog from './features/models/ModelCatalog.svelte'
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
    goDate, createEvent, pageTitle, tools, children, footer, snapshot, layout = $bindable({}), localLabel,
    settingsSection = $bindable('appearance'), settingsReturn = 'calendar',
    api, act, notice, refresh, signInAgain, openRecording, sources, processing, server, locked = false }: {
    section: Section; words: Words; locale: Locale; date: Date; view: string
    active: number; sidebarClosed: boolean; toggle: () => void; go: (next: Section, subsection?: SettingsSection) => void
    goDate: (value: Date) => void; createEvent?: () => void; pageTitle: string
    snapshot: Snapshot; layout?: CalendarLayout; localLabel?: string
    settingsSection?: SettingsSection; settingsReturn?: Exclude<Section, 'settings'>
    tools?: Snippet; children: Snippet; footer?: Snippet
    api?: Desktop | WorkspaceApi; act: (fn: () => Promise<unknown>) => Promise<void>
    notice: (message: string, error?: boolean) => void; refresh: () => Promise<void>
    signInAgain?: (account: string) => void; openRecording: (id: string) => void
    sources?: Snippet; processing?: Snippet; server?: { folder?: string; free: number; count: number; web: boolean; models: string[]; captureLocked?: boolean; openTrash?: () => void }
    locked?: boolean
  } = $props()
  let harnessToConfigure = $state('')
  $effect(() => { if (section !== 'aiAgents') harnessToConfigure = '' })
  const connectedAccounts = $derived((snapshot.calendar_accounts ?? snapshot.accounts)
    .filter(item => item.calendar_connected !== false))
  const connectedCalendars = $derived(snapshot.calendars.filter(item => item.connected !== false))
  function selectCalendar(key: string, calendar?: WorkCalendar) {
    layout.visibleCalendars = { ...layout.visibleCalendars, [key]: !calendarVisible(layout, key, calendar) }
  }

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
      {#if section === 'settings'}
        <div class="settings-sidebar-head">
          <Button tone="icon" label={words.backFromSettings} disabled={locked} onclick={() => go(settingsReturn)}><ChevronLeft /></Button>
          <strong>{words.settings}</strong>
        </div>
        <nav class="settings-nav" aria-label={words.settings}>
          {#each server?.web ? webSettingsGroups : settingsGroups as group}
            <div role="group" aria-label={words[group.title]}>
              <h3>{words[group.title]}</h3>
              {#each group.items as item}
                <button type="button" data-log={'settings.' + item} class:chosen={settingsSection === item} aria-current={settingsSection === item ? 'page' : undefined}
                  disabled={locked} onclick={() => {
                    settingsSection = item
                    if (server && matchMedia('(max-width: 760px)').matches) toggle()
                  }}><span>{words[item]}</span></button>
              {/each}
            </div>
          {/each}
        </nav>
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
      <div class="work-calendars">
        <div class="row spread">
          <h3>{words.calendars}</h3>
          <Button tone="icon" label={words.connect} disabled={locked} onclick={() => go('settings', 'calendars')}><Plus /></Button>
        </div>
        {#each connectedAccounts as account (account.id)}
          <div class="account-group">
            <div class="account-switch row">
              <label title={account.email}>
                <input type="checkbox" checked={!layout.hiddenAccounts?.[account.id]}
                  onchange={() => { layout.hiddenAccounts = { ...layout.hiddenAccounts, [account.id]: !layout.hiddenAccounts?.[account.id] } }} />
                <span>{snapshot.settings.account_labels?.[account.id] || account.name}</span>
              </label>
              <button type="button" class="account-expand" aria-expanded={!layout.closedAccounts?.[account.id]}
                aria-label={words.accountCalendars + ' · ' + account.email}
                onclick={() => { layout.closedAccounts = { ...layout.closedAccounts, [account.id]: !layout.closedAccounts?.[account.id] } }}>
                <ChevronRight />
              </button>
            </div>
            {#if !layout.closedAccounts?.[account.id]}
            {#each connectedCalendars.filter((item) => item.account === account.id) as item (item.id)}
              {@const key = item.account + '/' + item.id}
              <button class="calendar-filter" type="button" aria-pressed={calendarVisible(layout, key, item)} data-log="calendar.filter"
                disabled={layout.hiddenAccounts?.[account.id]} onclick={() => selectCalendar(key, item)}>
                <span class="calendar-dot" style:background={snapshot.settings.calendar_colors?.[key] ?? item.color}></span>
                <span class="calendar-name" title={snapshot.settings.calendar_labels?.[key] || item.name}>
                  {snapshot.settings.calendar_labels?.[key] || item.name}</span>
                {#if calendarVisible(layout, key, item)}<CircleCheck />{/if}
              </button>
            {/each}
            {/if}
          </div>
        {/each}
        {#if localLabel}
          <button class="calendar-filter" type="button" aria-pressed={calendarVisible(layout, localCalendarKey)}
            data-log="calendar.filter.local" onclick={() => selectCalendar(localCalendarKey)}>
            <span class="calendar-dot" style:background={localCalendarColor}></span>
            <span class="calendar-name">{localLabel}</span>
            {#if calendarVisible(layout, localCalendarKey)}<CircleCheck />{/if}
          </button>
        {/if}
        {#if !connectedAccounts.length}
          <button class="text-link" type="button" onclick={() => go('settings', 'calendars')}>{words.connect}<ArrowUpRight /></button>
        {/if}
      </div>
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
          <h1>{section === 'calendar' ? pageTitle || words.calendar : section === 'settings' ? words[settingsSection] : words[section]}</h1>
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
      {#if section === 'people' && api}
        <div class="scroll-pane">
          <PeopleView web={!!server?.web} {api} {words} {locale} accounts={snapshot.accounts} {openRecording} />
        </div>
      {:else if (section === 'prompts' || section === 'aiAgents') && api}
        <div class="scroll-pane">
          {#if section === 'prompts'}<PromptWorkspace {api} {words} server={!!server} />
          {:else}<AgentSettings {api} {words} initialHarness={harnessToConfigure}
            openPrompts={server ? () => go('prompts') : undefined} openPlugins={() => go('settings', 'plugins')} />{/if}
        </div>
      {:else if section === 'settings' && api}
        {#key settingsSection}
          <div class="scroll-pane">
            <Settings {server} {sources} {processing} section={settingsSection} {snapshot} {words} {api} {notice} {refresh} {signInAgain}
              openSection={(item) => settingsSection = item}
              openHarness={(id) => { go('aiAgents'); harnessToConfigure = id }} />
          </div>
        {/key}
      {:else if section === 'models'}
        <div class="scroll-pane"><ModelCatalog selectable={server?.models} {api} {snapshot} {words} {locale} {act} refresh={() => refresh()} /></div>
      {/if}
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

  .calendar-filter { border: 0; display: flex; background: transparent; align-items: center; text-align: left; }
  .calendar-filter:hover { background: var(--hover); }
  .text-link { display: flex; align-items: center; gap: 4px; background: none; color: var(--accent); border: 0; padding: 3px; font-size: 12px; font-weight: 580; }
  .text-link :global(svg) { width: 12px; height: 12px; }
  .text-link:hover { text-decoration: underline; }
  .work-calendars h3 { font-size: 12px; }
  .calendar-filter { gap: 7px; width: 100%; min-height: 28px; padding: 2px 5px; border-radius: 6px; font-size: 12px; }
  .calendar-filter[aria-pressed=false] { color: var(--subtle); }
  .calendar-filter :global(svg) { width: 13px; height: 13px; color: var(--subtle); }
  .calendar-name, .account-switch label span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .calendar-dot { border-radius: 50%; height: 7px; width: 7px; flex: 0 0 auto; background: var(--subtle); }
  .account-group { margin-bottom: 8px; }
  .account-switch { gap: 4px; min-height: 31px; }
  .account-switch label { display: flex; align-items: center; gap: 7px; flex: 1; min-width: 0; font-size: 12px; font-weight: 650; cursor: pointer; }
  .account-switch input { margin: 0 0 0 4px; }
  .account-expand { color: var(--muted); display: grid; place-items: center; padding: 4px;
    border: 0; border-radius: 5px; background: none; }
  .account-expand:hover { background: var(--hover); }
  .account-expand[aria-expanded=true] :global(svg) { transform: rotate(90deg); }
  .account-expand :global(svg) { width: 14px; height: 14px; }
  .account-group .calendar-filter { padding-inline-start: 19px; }
  .calendar-filter:disabled { opacity: .55; cursor: default; }
  .settings-nav { gap: 16px; }
  .settings-nav h3 { color: var(--muted); margin: 0 9px 5px; font-size: 11px; font-weight: 600; letter-spacing: .065em; text-transform: uppercase; }
  .settings-nav button { min-height: 34px; padding-block: 6px; }
  .settings-sidebar-head { display: flex; align-items: center; gap: 8px; }
  .scroll-pane { flex: 1; min-height: 0; margin: 0 17px 15px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); overflow: auto; }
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
    .server .scroll-pane { margin: 0 9px 10px; }
    .server .topbar { padding: 10px; }
    .server .topbar h1 { font-size: 18px; }
    .server .top-actions { flex-shrink: 1; gap: 4px; }
  }
</style>
