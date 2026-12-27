import { expect, test as base } from '@playwright/test'
import { messages as words } from '../src/shared/i18n'
import { calendarPlugin, detectedCall, driveFolder, finished, harnessPluginPath, job, meeting, pendingJob, pluginUpdatePath } from './desktopFixture'
import type {} from './harness'
import { settingsSections } from '../src/renderer/features/settings/sections'

// Keep the cold Windows Vite import outside the interaction timeout, as in components.spec.
const test = base.extend<{ workspace: void }>({
  workspace: [async ({ page }, use) => {
    await page.goto('/tests/harness.html')
    await page.evaluate(() => window.testHarness.render('App'))
    await use()
  }, { auto: true, timeout: 120_000 }],
})

test('desktop settings work locally without any archive requests', async ({ page }) => {
  await page.getByRole('navigation', { name: words.workspace }).getByRole('button', { name: words.settings }).click()
  const settings = page.getByRole('navigation', { name: words.settings })
  await expect(settings.getByRole('button')).toHaveText(settingsSections.map(key => words[key]))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(words.appearance)
  await settings.getByRole('button', { name: words.recordingMode }).click()
  await expect(page.getByLabel(words.processingAddress)).toBeHidden()
  await expect(page.getByRole('heading', { name: words.obsSetup })).toBeHidden()
  await expect(page.getByLabel(words.audioInput)).toBeVisible()
  await page.getByRole('combobox', { name: words.source, exact: true }).selectOption('obs')
  await expect(page.getByRole('heading', { name: words.obsSetup })).toBeVisible()
  await expect(page.getByLabel(words.audioInput)).toBeHidden()
  await page.getByRole('combobox', { name: words.source, exact: true }).selectOption('native')
  await page.getByText(words.detector, { exact: true }).click()
  await page.getByRole('combobox', { name: 'Zoom', exact: true }).selectOption('observe')
  await settings.getByRole('button', { name: words.transcriptSettings }).click()
  await expect(page.getByRole('combobox', { name: words.model, exact: true })).toBeVisible()
  await page.getByLabel(words.callDiarize).uncheck()
  await settings.getByRole('button', { name: words.diagnostics }).click()
  await expect(page.getByRole('button', { name: words.showLogs })).toBeVisible()
  await expect(page.getByLabel(words.dictationTrace)).toBeVisible()
  await expect.poll(() => page.evaluate(() => window.testHarness.snapshot.settings))
    .toMatchObject({ detectors: { Zoom: 'observe' }, call_diarize: false })
  await settings.getByRole('button', { name: words.paths }).click()
  await expect(page.getByRole('button', { name: words.importHistory })).toBeVisible()
  await settings.getByRole('button', { name: words.appearance }).click()
  await page.getByRole('combobox', { name: words.theme, exact: true }).selectOption('dark')
  expect(await page.evaluate(() => window.testHarness.calls.some(c => c.name === 'archive'))).toBe(false)
})

test('server archive is opt-in and links to the connection settings', async ({ page }) => {
  await page.getByRole('button', { name: words.archive, exact: true }).click()
  await page.getByRole('button', { name: words.archiveLink }).click()
  await expect(page.getByLabel(words.processingMode)).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.some(c => c.name === 'archive'))).toBe(false)
})

test('install an external calendar plugin and copy a meeting into its calendar', async ({ page }) => {
  const workspace = page.getByRole('navigation', { name: words.workspace })
  await workspace.getByRole('button', { name: words.settings }).click()
  await expect(page.getByRole('button', { name: words.installStudioPlugin, exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: words.plugins, exact: true }).click()
  await page.getByRole('button', { name: words.installStudioPlugin, exact: true }).click()
  await page.getByRole('dialog', { name: words.pluginReview })
    .getByRole('button', { name: words.pluginInstallConfirm }).click()
  await expect(page.getByText('Fixture Calendar', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.calendars, exact: true }).click()
  await page.getByRole('button', { name: words.calendarAddAccount + ' · Fixture Calendar', exact: true }).click()
  await expect(page.getByLabel(words.calendarAccountName)).toHaveCount(0)
  await expect(page.getByLabel(words.calendarAppPassword)).toHaveCount(0)
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'openLink')?.fields))
    .toEqual({ url: 'https://signin.example.test/authorize' })
  await page.getByLabel(words.calendarAccessToken).fill('fixture-oauth-token')
  await page.locator('form').getByRole('button', { name: words.connect, exact: true }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'calendarPluginConnect')?.fields))
    .toEqual({ plugin: 'test.calendar', login: '', token: 'fixture-oauth-token' })
  await expect(page.getByText('person@example.test', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.backFromSettings, exact: true }).click()
  await page.getByText(meeting.title, { exact: true }).first().click()
  await page.getByRole('button', { name: words.meetingActions }).click()
  await page.getByRole('menuitem', { name: words.copyCalendarEvent }).click()
  const copy = page.getByRole('dialog', { name: words.copyCalendarEvent })
  await copy.getByLabel(words.calendars).selectOption({ label: 'Personal DAV Import · Fixture Calendar · person@example.test' })
  await copy.getByRole('button', { name: words.save }).click()
  await expect(copy).toBeHidden()
  await expect(page.getByRole('dialog', { name: meeting.title }).getByRole('group', { name: words.calendarEventSource }))
    .toHaveText('Personal DAV Import · Fixture Calendar')
})

test('show one calendar source and edit or delete only the opened event', async ({ page }) => {
  const google = { ...calendarPlugin, id: 'studio.google-calendar', name: 'Google Calendar', auth: 'google' as const }
  const bitrix = { ...calendarPlugin, id: 'studio.bitrix24-calendar', name: 'Bitrix24 Calendar', write: false }
  await page.evaluate(({ google, bitrix }) => {
    const { snapshot } = window.testHarness
    snapshot.calendar_plugins = [google, bitrix]
    snapshot.calendar_accounts = snapshot.accounts.slice(0, 2).map((account, i) => ({
      ...account, calendar_plugin: i ? google.id : bitrix.id,
    }))
    snapshot.calendars = snapshot.calendars.slice(0, 2).map((calendar, i) => ({
      ...calendar, plugin: i ? google.id : bitrix.id, primary: !i, writable: false, can_authorize_write: !!i,
    }))
    snapshot.events = snapshot.events.map((event) => ({ ...event, attendees: [], attendee_contacts: [] }))
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, { google, bitrix })
  await page.getByText(meeting.title, { exact: true }).first().click()
  const original = page.getByRole('dialog', { name: meeting.title, exact: true })
  const source = original.getByRole('group', { name: words.calendarEventSource })
  await expect(source).toHaveText('Release calendar · Bitrix24 Calendar')
  await expect(source.getByRole('combobox')).toHaveCount(0)
  await original.getByRole('button', { name: words.meetingActions }).click()
  await expect(original.getByRole('menuitem', { name: words.deleteCalendarEvent })).toHaveCount(0)
  await original.getByRole('menuitem', { name: words.copyCalendarEvent }).click()
  const copy = page.getByRole('dialog', { name: words.copyCalendarEvent })
  await expect(copy).toContainText(words.calendarWritePermission)
  await copy.getByRole('button', { name: words.enableCalendarEditing }).click()
  await expect(copy.getByRole('status')).toHaveText(words.googleWaiting)
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'authorize')?.fields))
    .toEqual({ account: '2', calendar_plugin: google.id, calendar_write: true })
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'openLink')?.fields))
    .toEqual({ url: 'https://accounts.google.com/fixture-consent' })
  await page.evaluate(() => {
    const { snapshot } = window.testHarness
    snapshot.calendar_accounts![1].calendar_write = true
    snapshot.calendars[1].writable = true
    snapshot.calendars[1].can_authorize_write = false
    window.testHarness.emitStudioEvent({ event: 'account', data: { id: '2' } })
  })
  await expect(copy.getByLabel(words.calendarEventTitle)).toHaveValue(meeting.title)
  await copy.getByLabel(words.calendars).selectOption({ label: 'Design · Google Calendar · team@line.example' })
  await copy.getByRole('button', { name: words.save }).click()
  await expect(copy).toBeHidden()
  await expect(source).toHaveText('Design · Google Calendar')
  await original.getByRole('button', { name: words.close }).click()
  const gridEvent = page.locator('.event-title').filter({ hasText: meeting.title })
  await expect(gridEvent).toHaveText([meeting.title])
  await gridEvent.click()
  await expect(source).toHaveText('Release calendar · Bitrix24 Calendar')
  await original.getByRole('button', { name: words.meetingActions }).click()
  await original.getByRole('menuitem', { name: words.copyCalendarEvent }).click()
  await expect(copy.getByText(words.calendarCopyExists)).toBeVisible()
  await copy.getByRole('button', { name: words.cancel }).click()
  await original.getByRole('button', { name: words.close }).click()
  const primaryCalendar = page.getByRole('button', { name: 'Release calendar', exact: true })
  await primaryCalendar.click()
  await gridEvent.click()
  await expect(source).toHaveText('Design · Google Calendar')
  await original.getByRole('button', { name: words.meetingActions }).click()
  await original.getByRole('menuitem', { name: words.editCalendarEvent }).click()
  const edit = page.getByRole('dialog', { name: words.editCalendarEvent })
  await expect(edit).toContainText('Design · Google Calendar · team@line.example')
  await expect(edit.getByRole('combobox')).toHaveCount(0)
  await edit.getByLabel(words.calendarEventTitle).fill('Launch planning personal copy')
  await edit.getByRole('button', { name: words.save }).click()
  const updated = page.getByRole('dialog', { name: 'Launch planning personal copy' })
  await updated.getByRole('button', { name: words.meetingActions }).click()
  await updated.getByRole('menuitem', { name: words.deleteCalendarEvent }).click()
  const removal = page.getByRole('dialog', { name: words.deleteCalendarEvent })
  await expect(removal).toContainText('Design · Google Calendar · team@line.example')
  await expect(removal).toContainText('Launch planning personal copy')
  await expect(removal).toContainText(/\d{2}\.\d{2} - \d{2}\.\d{2}/)
  await removal.getByRole('button', { name: words.cancel }).click()
  await expect(updated).toBeVisible()
  await updated.getByRole('button', { name: words.meetingActions }).click()
  await updated.getByRole('menuitem', { name: words.deleteCalendarEvent }).click()
  await removal.getByRole('button', { name: words.deleteCalendarEvent }).click()
  await expect(updated).toBeHidden()
  await primaryCalendar.click()
  await gridEvent.click()
  await expect(source).toContainText('Release calendar · Bitrix24 Calendar')
  await expect(original.getByRole('button', { name: words.goToLibraryRecording })).toBeVisible()
  expect((await page.evaluate(() => window.testHarness.calls.filter(({ name }) => name === 'calendarWrite')))
    .map(({ fields }) => fields)).toMatchObject([
    { action: 'create', account: '2', calendar: 'line', original: meeting.id },
    { action: 'update', account: '2', calendar: 'line', id: 'fixture-copy' },
    { action: 'delete', account: '2', calendar: 'line', id: 'fixture-copy' },
  ])
})

test('connect Bitrix24 by webhook and remove only its plugin', async ({ page }) => {
  const plugin = { api: 1, id: 'studio.bitrix24-calendar', name: 'Bitrix24 Calendar',
    version: '1.0.0', origin: 'https://bitrix24.com', auth: 'webhook' as const, write: false }
  await page.evaluate((connector) => {
    window.testHarness.snapshot.calendar_plugins = [connector]
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, plugin)
  await page.getByRole('navigation', { name: words.workspace })
    .getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.calendars, exact: true }).click()
  await page.getByRole('button', { name: words.calendarAddAccount + ' · ' + plugin.name }).click()
  const webhook = page.getByLabel(words.calendarWebhookUrl)
  await expect(webhook).toHaveAttribute('type', 'password')
  await expect(page.getByLabel(words.calendarAccountName)).toHaveCount(0)
  const url = 'https://office.example.test/rest/42/fixture/'
  await webhook.fill(url)
  await page.locator('form').getByRole('button', { name: words.connect, exact: true }).click()
  await expect(page.getByText('person@example.test', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'calendarPluginConnect')?.fields))
    .toEqual({ plugin: plugin.id, login: '', token: url })

  await page.getByRole('button', { name: words.plugins, exact: true }).click()
  const actions = page.getByRole('button', { name: words.pluginActions + ' · ' + plugin.name })
  const remove = page.getByRole('menuitem', { name: words.removeCalendarPlugin })
  const dialog = page.getByRole('dialog', { name: words.removeCalendarPlugin })
  await actions.click()
  await remove.click()
  await expect(dialog).toContainText('person@example.test')
  await dialog.getByRole('button', { name: words.cancel }).click()
  await expect(actions).toBeVisible()
  await actions.click()
  await remove.click()
  await dialog.getByRole('button', { name: words.removeCalendarPlugin, exact: true }).click()
  await expect(actions).toHaveCount(0)
  await page.getByRole('button', { name: words.calendars, exact: true }).click()
  await expect(page.getByRole('heading', { name: words.calendarPluginUnavailable })).toBeVisible()
  await expect(page.getByText('person@example.test', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.filter(({ name }) => name === 'removeStudioPlugin')
    .map(({ fields }) => fields))).toEqual([{ type: 'calendar', id: plugin.id }])
})

test('review the version and approve added permissions before updating a calendar plugin', async ({ page }) => {
  await page.evaluate(({ connector, path }) => {
    window.testHarness.snapshot.calendar_plugins = [{ ...connector, write: false }]
    window.testHarness.calendarPluginPicker.path = path
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, { connector: calendarPlugin, path: pluginUpdatePath })
  await page.getByRole('navigation', { name: words.workspace }).getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.plugins, exact: true }).click()
  await page.getByRole('button', { name: words.pluginActions + ' · Fixture Calendar' }).click()
  await page.getByRole('menuitem', { name: words.pluginUpdateFile }).click()
  const review = page.getByRole('dialog', { name: words.pluginReview })
  await expect(review).toContainText('1.0.0 → 2.0.0')
  await expect(review.getByRole('listitem')).toHaveText(words.pluginWriteCalendar)
  const update = review.getByRole('button', { name: words.pluginUpdate })
  await expect(update).toBeDisabled()
  await review.getByRole('checkbox', { name: words.pluginGrantAccess }).check()
  await update.click()
  await expect(review).toBeHidden()
  await expect(page.getByRole('region', { name: words.pluginCalendars })).toContainText('2.0.0')
  expect(await page.evaluate(() => window.testHarness.calls
    .filter(({ name }) => name === 'previewStudioPlugin' || name === 'installStudioPlugin')))
    .toEqual([{ name: 'previewStudioPlugin', fields: { id: calendarPlugin.id, type: 'calendar' } },
      { name: 'installStudioPlugin', fields: { digest: 'fixture-calendar-next', approve: true } }])
})

test('a plugin declares browser sign-in and a CalDAV fallback', async ({ page }) => {
  const plugin = { ...calendarPlugin, auth: 'none' as const, oauth_url: null, connections: [
    { id: 'browser', kind: 'browser' as const, label: 'Browser sign-in' },
    { id: 'dav', kind: 'basic' as const, label: 'Use portal address' },
  ] }
  await page.evaluate((connector) => {
    window.testHarness.snapshot.calendar_plugins = [connector]
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, plugin)
  await page.getByRole('navigation', { name: words.workspace })
    .getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.calendars, exact: true }).click()
  await page.getByRole('button', { name: words.calendarAddAccount + ' · ' + plugin.name }).click()
  await expect(page.getByLabel(words.calendarAppPassword)).toHaveCount(0)
  await page.getByRole('button', { name: words.calendarBrowserSignIn }).click()
  await expect(page.getByRole('alert')).toHaveText('Calendar tools are unavailable on this portal.')
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'openLink')?.fields))
    .toEqual({ url: 'https://signin.example.test/oauth' })
  await page.getByLabel(words.calendarConnectionMethod).selectOption('dav')
  await page.getByRole('textbox', { name: words.calendarPortal, exact: true }).fill('office.example.test')
  await page.getByLabel(words.calendarAccountName).fill('person')
  await page.getByLabel(words.calendarAppPassword).fill('fixture-dav')
  await page.locator('form').getByRole('button', { name: words.connect, exact: true }).click()
  await expect(page.getByText('person@example.test', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'calendarPluginConnect')?.fields))
    .toEqual({ plugin: plugin.id, connection: 'dav', portal: 'office.example.test',
      login: 'person', password: 'fixture-dav' })
})

test('explain an empty sync and connect a separate iCal export from a plugin', async ({ page }) => {
  const plugin = { ...calendarPlugin, name: 'Bitrix fixture', auth: 'webhook' as const,
    oauth_url: null, connections: [
      { id: 'caldav', kind: 'basic' as const, label: 'CalDAV' },
      { id: 'ical', kind: 'ical' as const, label: 'iCal export' },
    ] }
  await page.evaluate((connector) => {
    const { snapshot } = window.testHarness
    const account = snapshot.accounts[0]
    snapshot.calendar_plugins = [connector]
    snapshot.calendar_accounts = [{ ...account, calendar_plugin: connector.id }]
    snapshot.calendars = snapshot.calendars.filter((item) => item.account === account.id)
      .map((item) => ({ ...item, sync_event_count: 0 }))
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, plugin)
  await page.getByRole('navigation', { name: words.workspace })
    .getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.calendars, exact: true }).click()
  await page.locator('details.account > summary').click()
  await expect(page.getByText(words.calendarNoSyncedEvents)).toBeVisible()
  await page.getByRole('button', { name: words.calendarAddAccount + ' · ' + plugin.name }).click()
  await page.getByLabel(words.calendarConnectionMethod).selectOption('ical')
  const field = page.getByLabel(words.calendarIcalLink)
  await expect(field).toHaveAttribute('type', 'password')
  await expect(page.getByLabel(words.calendarAccountName)).toHaveCount(0)
  const link = 'https://office.example.test/calendar?sign=fixture'
  await field.fill(link)
  await expect(page.getByText(words.pluginNetwork + ' · office.example.test')).toBeVisible()
  await page.locator('form').getByRole('button', { name: words.connect, exact: true }).click()
  await expect(page.getByText('person@example.test', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) =>
    name === 'calendarPluginConnect')?.fields)).toEqual({
    plugin: plugin.id, connection: 'ical', login: '', token: link,
  })
})

test('calendar sync can pause and resume while preserving the recording attached to its meeting', async ({ page }) => {
  await page.evaluate((googlePlugin) => {
    const { snapshot } = window.testHarness
    snapshot.calendar_plugins = [googlePlugin]
    snapshot.calendar_accounts = snapshot.accounts.map((account) => ({
      ...account, calendar_plugin: googlePlugin.id, calendar_plugin_available: true,
    }))
    snapshot.google_oauth_path = 'C:/fixture/client.json'
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, { ...calendarPlugin, id: 'studio.google-calendar', name: 'Google Calendar', auth: 'google' as const,
    oauth_url: undefined })
  await page.getByText(meeting.title, { exact: true }).first().click()
  await page.getByRole('button', { name: words.meetingActions }).click()
  await page.getByRole('menuitem', { name: words.copyCalendarEvent }).click()
  const copy = page.getByRole('dialog', { name: words.copyCalendarEvent })
  await expect(copy).toContainText(words.calendarNoWritableTarget)
  await expect(copy.getByRole('button', { name: words.save, exact: true })).toHaveCount(0)
  await copy.getByRole('button', { name: words.calendarOpenSettings }).click()

  const account = page.locator('details.account').filter({ hasText: 'team@north.example' })
  await expect(account).toHaveCount(1)
  await account.locator('summary').first().click()
  const toggle = account.getByRole('checkbox', { name: words.calendarSync + ' · Release calendar' })
  await toggle.click()
  await expect(toggle).not.toBeChecked()
  await expect(account.getByText(words.calendarAllPaused, { exact: true })).toBeVisible()
  await account.getByRole('button', { name: words.calendarPause }).click()
  await expect(account.getByText(words.calendarDisconnected, { exact: true })).toBeVisible()
  await expect(toggle).toHaveCount(0)
  const removeCalendar = account.getByRole('button', { name: words.calendarRemoveCalendar + ' · Release calendar' })
  await removeCalendar.focus()
  await expect(removeCalendar.getByText(words.calendarRemoveAction, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.backFromSettings }).click()
  await expect(page.getByText(meeting.title, { exact: true })).toHaveCount(0)

  await page.getByRole('navigation', { name: words.workspace }).getByRole('button', { name: words.settings }).click()
  await account.locator('summary').first().click()
  await account.getByRole('button', { name: words.googleSignInAgain }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'authorize')?.fields))
    .toEqual({ calendar_plugin: 'studio.google-calendar', account: '1' })
  await account.getByRole('button', { name: words.calendarResume }).click()
  await expect(account.getByText(words.calendarAllPaused, { exact: true })).toBeVisible()
  await expect(toggle).not.toBeChecked()
  await toggle.click()
  await expect(toggle).toBeChecked()
  await expect(account.getByText(words.calendarSyncActive, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.backFromSettings }).click()
  await page.getByText(meeting.title, { exact: true }).first().click()
  await page.getByRole('button', { name: words.goToLibraryRecording }).click()
  await expect(page.getByRole('heading', { name: job.title })).toBeVisible()
})

test('remove a calendar and its paused account from Studio while keeping the linked recording', async ({ page }) => {
  await page.setViewportSize({ width: 720, height: 720 })
  await page.evaluate((plugin) => {
    const { snapshot } = window.testHarness
    snapshot.calendar_plugins = [plugin]
    snapshot.calendar_accounts = snapshot.accounts.map((account) => ({
      ...account, calendar_plugin: plugin.id, calendar_plugin_available: true,
    }))
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, calendarPlugin)
  const workspace = page.getByRole('navigation', { name: words.workspace })
  await workspace.getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.calendars, exact: true }).click()
  const account = page.locator('details.account').filter({ hasText: 'team@north.example' })
  await account.locator('summary').first().click()
  const removeCalendar = account.getByRole('button', { name: words.calendarRemoveCalendar + ' · Release calendar' })
  await removeCalendar.click()
  const calendarDialog = page.getByRole('dialog', { name: words.calendarRemoveCalendar, exact: true })
  await calendarDialog.getByRole('button', { name: words.cancel }).click()
  await expect(removeCalendar).toBeVisible()
  await removeCalendar.click()
  await calendarDialog.getByRole('button', { name: words.calendarRemoveCalendar, exact: true }).click()
  await expect(removeCalendar).toHaveCount(0)
  await expect(account).toBeVisible()
  await page.getByRole('button', { name: words.backFromSettings }).click()
  await expect(page.getByText(meeting.title, { exact: true })).toHaveCount(0)

  await workspace.getByRole('button', { name: words.settings }).click()
  await account.locator('summary').first().click()
  await account.getByRole('button', { name: words.calendarPause }).click()
  await expect(account.getByText(words.calendarDisconnected)).toBeVisible()
  await account.getByRole('button', { name: words.calendarRemoveAccountAction, exact: true }).click()
  const accountDialog = page.getByRole('dialog', { name: words.calendarRemoveAccount })
  await accountDialog.getByRole('button', { name: words.calendarRemoveAccount }).click()
  await expect(account).toHaveCount(0)
  await expect(page.getByText('team@line.example')).toBeVisible()
  await page.getByRole('button', { name: words.backFromSettings }).click()
  await workspace.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByText(job.title, { exact: true }).first().click()
  await expect(page.getByRole('tabpanel', { name: words.meetingDetailsTab })).toContainText(meeting.description)
})

test('Advanced settings display Chrome connection status and copy the full setup', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.extension_path = 'C:\\Studio\\resources\\meet-extension'
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  })
  await page.getByRole('navigation', { name: words.workspace }).getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.advancedSettings, exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: words.chromeWaiting })).toBeVisible()
  await expect(page.getByText('C:\\Studio\\resources\\meet-extension', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.copyKey, exact: true }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'extension')?.fields))
    .toEqual({ action: 'setup' })
  await page.evaluate(() => {
    window.testHarness.snapshot.chrome_connected = true
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  })
  await expect(page.getByRole('status').filter({ hasText: words.chromeConnected })).toBeVisible()
})

test('a new calendar match updates the open call dialog and dismiss stays dismissed', async ({ page }) => {
  await page.evaluate((call) => {
    window.testHarness.snapshot.calls = [{ ...call, meetings: [], without_event: true }]
    window.testHarness.emitStudioEvent({ event: 'detected', data: { id: call.id, state: 'active' } })
  }, detectedCall)
  const prompt = page.getByRole('dialog', { name: words.callRecordTitle })
  await expect(prompt.getByText(words.callNoMeeting)).toBeVisible()
  await page.evaluate((call) => {
    window.testHarness.snapshot.calls = [{ ...call, exact_match: true, meetings: [call.meetings[0]] }]
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, detectedCall)
  await expect(prompt.getByRole('combobox', { name: words.callPickMeeting })).toHaveValue(meeting.id)
  await prompt.getByRole('button', { name: words.cancel, exact: true }).click()
  await page.evaluate(() => window.testHarness.emitStudioEvent({ event: 'sync', data: {} }))
  await expect(prompt).toBeHidden()
  expect(await page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'recordDetected'))).toBe(false)
  await page.evaluate(() => window.testHarness.emitStudioEvent({
    event: 'browserCallRequested', data: { id: 'call-one' },
  }))
  await expect(prompt).toBeVisible()
  await expect(prompt.getByRole('combobox', { name: words.callPickMeeting })).toHaveValue(meeting.id)
})

test('choose a detected calendar event, see active audio, and send its materials to the chosen account', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(({ call, folder }) => {
    const { snapshot } = window.testHarness
    snapshot.calls = [call]
    snapshot.destinations.push(folder)
    snapshot.accounts.push({ id: folder.account, email: 'other@example.test', name: 'QA', full_drive: false })
    const event = snapshot.events[0]
    snapshot.settings.calendar_drive = { [event.account + '/' + event.calendar]: {
      folder: folder.id, destinations: { transcript: folder.id },
    } }
    return window.testHarness.render('App')
  }, { call: detectedCall, folder: driveFolder })
  const prompt = page.getByRole('dialog', { name: words.callRecordTitle })
  await prompt.getByRole('combobox', { name: words.callPickMeeting }).selectOption(meeting.id)
  await prompt.getByRole('button', { name: words.startRecording, exact: true }).click()
  await expect(prompt).toBeHidden()
  await expect(page.getByText('Fixture draft text')).toHaveCount(0)
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'widget.open'))).toBe(true)
  await page.evaluate(() => window.testHarness.render('MeetingWidget'))
  const widget = page.getByRole('region', { name: words.meetingPanel, exact: true })
  await expect(widget).toContainText(meeting.title)
  await expect(page.getByText('Fixture draft text')).toBeVisible()
  await expect(widget.getByRole('link', { name: 'Release link' })).toBeVisible()
  await widget.getByRole('button', { name: 'Markdown', exact: true }).click()
  await widget.getByRole('textbox', { name: words.editAgenda }).fill('## Launch agenda\n\n- [ ] Check audio before export')
  await widget.getByRole('button', { name: words.agendaRich }).click()
  await widget.getByRole('checkbox', { name: 'Check audio before export' }).click()
  await widget.getByRole('button', { name: words.downloadAgenda }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'widget.file')?.fields?.markdown))
    .toContain('- [x] Check audio before export')
  await widget.getByRole('button', { name: words.meetingNotes, exact: true }).click()
  await widget.getByRole('button', { name: words.markMoment }).click()
  await widget.getByRole('button', { name: words.meetingNotes, exact: true }).last().click()
  await page.getByLabel(words.meetingNote).fill('Check the audio at this point')
  await page.getByRole('button', { name: words.saveNote }).click()
  await expect(widget.getByText('Check the audio at this point', { exact: true })).toBeVisible()
  await widget.getByRole('button', { name: words.stopRecording, exact: true }).click()
  await expect(widget.getByRole('status').filter({ hasText: words.meetingRecordingEnded })).toBeVisible()
  await expect(widget.getByRole('button', { name: words.downloadAgenda })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'recordStop')?.fields))
    .toEqual({ id: job.id })
  await widget.getByRole('button', { name: words.close, exact: true }).click()
  await expect(widget).toBeHidden()
  await page.getByRole('navigation', { name: words.workspace }).getByRole('button', { name: words.library }).click()
  await page.getByText(job.title, { exact: true }).first().click()
  const archived = page.getByRole('tabpanel', { name: words.meetingDetailsTab })
  await expect(archived.getByText('Check the audio at this point', { exact: true })).toBeVisible()
  await archived.locator('summary').filter({ hasText: words.meetingAgenda }).click()
  await expect(archived.getByRole('heading', { name: 'Launch agenda' })).toBeVisible()
  await expect(archived.getByText('Check audio before export')).toBeVisible()
  await page.getByRole('tab', { name: 'Files', exact: true }).click()
  const control = page.getByRole('button', { name: words.calendarDriveUpload })
  const confirmation = page.getByRole('checkbox', { name: /other@example.test/ })
  await expect(control).toBeDisabled()
  await confirmation.check()
  await confirmation.uncheck()
  await expect(control).toBeDisabled()
  await confirmation.check()
  await control.click()
  await expect(page.getByRole('button', { name: words.openInDrive })).toBeVisible()
  await expect(page.getByRole('region', { name: words.drive }).getByText('Synthetic QA · other@example.test').last()).toBeVisible()
})

test('meeting panel can pause, close and reopen with the same recording', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.recording = { active: false, backend: 'native', started: '' }
    return window.testHarness.render('MeetingWidget')
  })
  await page.getByRole('button', { name: words.meetingPanel, exact: true }).click()
  const widget = page.getByRole('region', { name: words.meetingPanel, exact: true })
  await expect(widget.getByRole('status')).toHaveText(words.meetingRecordingIdle)
  await widget.getByRole('button', { name: words.startRecording, exact: true }).click()
  await expect(widget.getByRole('button', { name: words.stopRecording, exact: true })).toBeVisible()
  const capture = await page.evaluate(() => window.testHarness.snapshot.recording?.id)
  await widget.getByRole('button', { name: words.pauseRecording }).click()
  await expect(widget.getByRole('button', { name: words.resumeRecording })).toBeVisible()
  await widget.getByRole('button', { name: words.close, exact: true }).click()
  await expect(widget).toBeHidden()
  await page.evaluate(() => window.studio!.meetingWidget({ action: 'open' }))
  await widget.getByRole('button', { name: words.resumeRecording }).click()
  await expect(widget.getByRole('button', { name: words.pauseRecording })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.snapshot.recording)).toMatchObject({ active: true, id: capture, paused: false })
  await widget.getByRole('button', { name: words.stopRecording, exact: true }).click()
  await expect(widget.getByRole('status').filter({ hasText: words.meetingRecordingEnded })).toBeVisible()
  await expect(widget.getByRole('button', { name: words.startRecording, exact: true })).toBeVisible()
})

test('calendar keeps cached meetings visible and groups failed calendars under one retry', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => {
    const { snapshot } = window.testHarness
    const older = new Date(Date.now() - 100 * 60_000).toISOString()
    snapshot.calendars = snapshot.calendars.map((calendar, index) => ({ ...calendar, last_synced_at: older,
      ...(index <= 1 ? { sync_error: 'network' as const } : {}) }))
    return window.testHarness.render('App')
  })
  const banner = page.getByRole('region', { name: words.refreshCalendar })
  await expect(banner.getByRole('status')).toHaveText(words.calendarNetworkError)
  await expect(banner.getByText(words.calendarLastSynced)).toHaveCount(2)
  await expect(banner.getByText(words.calendarLastSynced).first()).toBeHidden()
  await expect(page.getByText(meeting.title, { exact: true })).toBeVisible()
  await banner.getByRole('button', { name: words.retry }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'sync'))).toBe(true)
})

test('workspace screens keep recording and the same overflow menu in the header', async ({ page }) => {
  const header = page.getByRole('banner')
  const navigation = page.getByRole('navigation', { name: words.workspace })
  const screens = [words.calendar, words.inbox, words.library, words.people, words.models,
    words.prompts, words.aiAgents, words.settings]
  for (const screen of screens) {
    const destination = navigation.getByRole('button', { name: screen })
    await destination.click()
    if (screen === words.settings) {
      await expect(page.getByRole('navigation', { name: words.settings })).toBeVisible()
    } else {
      await expect(destination).toHaveAttribute('aria-current', 'page')
    }
    await expect(header.getByRole('button', { name: words.startRecording, exact: true })).toBeVisible()
    await expect(header.getByRole('button', { name: words.importMedia, exact: true })).toHaveCount(0)
    await expect(header.getByRole('button', { name: words.openDictation, exact: true })).toHaveCount(0)
    await header.getByRole('button', { name: words.workspaceActions }).click()
    const menu = header.getByRole('menu', { name: words.workspaceActions })
    await expect(menu.getByRole('menuitem')).toHaveText([words.importMedia, words.startDictation, words.refreshCalendar])
    if (screen === words.settings) {
      await menu.getByRole('menuitem', { name: words.refreshCalendar }).click()
      await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'sync'))).toBe(true)
    } else {
      await page.keyboard.press('Escape')
    }
    await expect(menu).toBeHidden()
  }
})

test('calendar groups actual overlaps and retains meeting details across presentation changes', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(({ original, summary }) => {
    const day = new Date().toISOString().slice(0, 10)
    const at = (clock: string) => day + 'T' + clock + ':00Z'
    const { snapshot } = window.testHarness
    snapshot.events = [
      { ...original, id: 'shared-copy', account: '2', calendar: 'line', occurrence: 'launch-occurrence',
        start: at('11:00'), end: at('12:00'),
        meeting_url: 'https://telemost.yandex.ru/j/123456789', attendees: ['Alex', 'Dana', 'Pat', 'Fourth attendee'] },
      { ...original, start: at('11:00'), end: at('12:00'), occurrence: 'launch-occurrence' },
      { ...original, id: 'parallel', title: 'Parallel meeting', start: at('11:30'), end: at('12:30') },
      { ...original, id: 'adjacent', title: 'Later, separate meeting', start: at('12:30'), end: at('13:00') },
    ]
    snapshot.jobs = snapshot.jobs.filter((recording) => recording.event_key === original.id)
    snapshot.summaries = { [summary.id]: summary }
    return window.testHarness.render('App')
  }, { original: meeting, summary: finished })
  await expect(page.getByText(words.allDay, { exact: true })).toHaveCount(0)
  await expect(page.getByText('Later, separate meeting', { exact: true })).toBeVisible()
  await page.getByText('2 ' + words.meetingCountMany, { exact: true }).click()
  const overlaps = page.getByRole('region', { name: words.overlappingMeetings })
  await expect(overlaps.getByRole('button', { name: /Parallel meeting/ })).toBeVisible()
  await expect(overlaps.getByText('11:30–12:00', { exact: true })).toBeVisible()
  await overlaps.getByRole('button', { name: /Launch planning/ }).click()
  const dialog = page.getByRole('dialog', { name: meeting.title })
  await dialog.getByRole('button', { name: words.joinTelemost }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'openLink')))
    .toMatchObject({ fields: { url: 'https://telemost.yandex.ru/j/123456789' } })
  await dialog.getByRole('button', { name: words.showAllAttendees }).click()
  await dialog.getByRole('button', { name: words.meetingActions }).click()
  await dialog.getByRole('menuitem', { name: words.meetingInPanel }).click()
  const panel = page.getByRole('complementary', { name: meeting.title })
  await expect(panel.getByText('Fourth attendee')).toBeVisible()
  await panel.getByRole('button', { name: words.meetingActions }).click()
  await panel.getByRole('menuitem', { name: words.meetingInDialog }).click()
  await expect(dialog.getByText('Fourth attendee')).toBeVisible()
  await expect(dialog.getByRole('button', { name: words.addMeetingMaterial })).toBeHidden()
  await dialog.getByRole('button', { name: words.summaryTask }).click()
  await expect(page.getByRole('tabpanel', { name: words.summaryTask })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Launch decisions' })).toBeVisible()
  await page.getByRole('button', { name: words.calendar, exact: true }).click()
  await page.getByText('2 ' + words.meetingCountMany, { exact: true }).click()
  await overlaps.getByRole('button', { name: /Launch planning/ }).click()
  await dialog.getByRole('button', { name: new RegExp('^' + words.transcript) }).click()
  await expect(page.getByText('Ship on Tuesday.', { exact: true })).toBeVisible()
  await expect(page.getByRole('tabpanel', { name: words.transcript, exact: true })).toBeFocused()
})

test('empty meeting exposes only applicable actions and keeps its calendar provider separate', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate((original) => {
    const { snapshot } = window.testHarness
    const day = original.start.slice(0, 10)
    const nextDay = new Date(Date.parse(day) + 86_400_000).toISOString().slice(0, 10)
    snapshot.events = [
      { ...original, attendees: [], description: '', url: 'https://outlook.office.com/calendar/item/example',
        meeting_url: 'https://teams.microsoft.com/l/meetup-join/example' },
      { ...original, id: 'all-day', title: 'All-day release', all_day: true, start_date: day, end_date: nextDay },
    ]
    snapshot.jobs = []
    return window.testHarness.render('App')
  }, meeting)
  await expect(page.getByText('All-day release', { exact: true })).toBeVisible()
  await page.getByText(meeting.title, { exact: true }).click()
  const dialog = page.getByRole('dialog', { name: meeting.title })
  await expect(dialog.getByRole('heading', { name: words.attendees })).toHaveCount(0)
  await expect(dialog.getByRole('heading', { name: words.description })).toHaveCount(0)
  await dialog.getByRole('button', { name: words.meetingActions }).click()
  await dialog.getByRole('menuitem', { name: words.editMeetingTags }).click()
  const tags = dialog.getByRole('dialog', { name: words.editMeetingTags })
  await tags.getByRole('searchbox', { name: words.findTag }).fill('Planning')
  await tags.getByRole('button', { name: words.createTag + ' «Planning»' }).click()
  await tags.getByRole('button', { name: words.save }).click()
  await expect(dialog.getByRole('button', { name: 'Planning', exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: words.joinTeams })).toBeVisible()
  await expect(dialog.getByRole('group', { name: words.calendarEventSource }))
    .toHaveText('Release calendar')
  await dialog.getByRole('button', { name: words.meetingActions }).click()
  await page.getByRole('menuitem', { name: words.openOutlookEvent }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'openLink')))
    .toMatchObject({ fields: { url: 'https://outlook.office.com/calendar/item/example' } })
  await dialog.getByRole('button', { name: words.addMeetingMaterial }).click()
  await expect(page.getByRole('menuitem', { name: words.attachTranscriptFile })).toBeVisible()
})

test('server sign-in remembers only the login and never reuses a password for another host', async ({ page }) => {
  await page.getByRole('button', { name: words.settings, exact: true }).click()
  const connection = page.getByRole('button', { name: words.serverSync, exact: true })
  await connection.click()
  await page.getByLabel(words.processingMode).selectOption({ label: words.processOnServer })
  await page.getByLabel(words.processingAddress).fill('https://studio.example.org')
  await page.getByLabel(words.processingUsername).fill('studio')
  const password = page.getByLabel(words.processingPassword, { exact: true })
  await password.fill('controlled password')
  await page.getByRole('button', { name: words.processingSignIn }).click()
  await expect(password).toHaveValue('')
  await expect(password).toHaveAttribute('placeholder', words.processingSavedPassword)
  await page.getByRole('button', { name: words.appearance, exact: true }).click()
  await connection.click()
  await expect(page.getByLabel(words.processingUsername)).toHaveValue('studio')
  await expect(page.getByRole('button', { name: words.processingVerify })).toBeEnabled()
  await expect(password).toHaveValue('')
  await page.getByLabel(words.processingAddress).fill('https://other.example.org')
  await expect(page.getByRole('button', { name: words.processingSignIn })).toBeDisabled()
})

test('panel auto-open and live transcription can be turned off independently', async ({ page }) => {
  await page.getByRole('button', { name: words.settings, exact: true }).click()
  const recording = page.getByRole('button', { name: words.recordingMode, exact: true })
  await recording.click()
  const panel = page.getByRole('checkbox', { name: words.autoMeetingPanel })
  const live = page.getByRole('checkbox', { name: words.enableMeetingLive })
  await expect(panel).toBeChecked()
  await panel.uncheck()
  await expect(live).toBeChecked()
  await live.uncheck()
  await expect.poll(() => page.evaluate(() => window.testHarness.snapshot.settings))
    .toMatchObject({ meeting_panel_auto: false, meeting_live: false })
  await page.getByRole('button', { name: words.appearance, exact: true }).click()
  await recording.click()
  await expect(panel).not.toBeChecked()
  await expect(live).not.toBeChecked()
})

test('leaving Recording settings stops the PCM microphone test', async ({ page }) => {
  await page.evaluate(() => window.testHarness.mockPcmMicrophone())
  await page.getByRole('button', { name: words.settings, exact: true }).click()
  await page.getByRole('button', { name: words.recordingMode, exact: true }).click()
  const protection = page.getByRole('checkbox', { name: words.hideMeetingPanelFromShare })
  await expect(protection).not.toBeChecked()
  await protection.check()
  await expect.poll(() => page.evaluate(() => window.testHarness.snapshot.settings.meeting_panel_protected)).toBe(true)
  await page.getByRole('button', { name: words.pcmStart }).click()
  await expect(page.getByText(words.pcmListening)).toBeVisible()
  await page.getByRole('button', { name: words.appearance, exact: true }).click()
  await expect(page.getByRole('heading', { name: words.pcmProbe })).toBeHidden()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name, fields }) =>
    name === 'pcmProbe' && fields?.start === false))).toBe(true)
  expect(await page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'pcmMicrophoneStopped'))).toBe(true)
  await page.getByRole('button', { name: words.recordingMode, exact: true }).click()
  await expect(page.getByRole('button', { name: words.listen, exact: true })).toBeHidden()
})

test('cold start captures speech before the model is ready and stop sends the tail only to the draft', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => {
    window.testHarness.holdDictationModel()
    return window.testHarness.render('DictationWidget')
  })
  await expect(page.getByRole('status')).toHaveText(words.dictationMicWarming)
  await expect(page.getByRole('main')).toHaveAttribute('data-size', 'medium')
  expect(await page.evaluate(() => window.testHarness.calls.some((row) => row.name === 'dictation.audio'))).toBe(false)
  const stop = page.getByRole('button', { name: words.stopRecording, exact: true })
  await stop.click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some((row) => row.name === 'pcmMicrophoneStopped'))).toBe(true)
  await page.evaluate(() => window.testHarness.releaseDictationModel())
  await expect(page.getByRole('log')).toHaveText('Live partial text, including the last word.')
  const commands = await page.evaluate(() => window.testHarness.calls
    .filter((row) => ['dictation.stopDelivery', 'dictation.audio', 'dictation.finish'].includes(row.name)))
  expect(commands[0]?.name).toBe('dictation.stopDelivery')
  expect(commands.at(-1)?.name).toBe('dictation.finish')
  expect(commands.find((row) => row.name === 'dictation.audio')?.fields).toMatchObject({ audible: true })
})

test('an unplugged microphone stops delivery and the widget can retry with the system input', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => {
    window.testHarness.snapshot.settings.audio_input = 'mic-usb'
    return window.testHarness.render('DictationWidget')
  })
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some((row) => row.name === 'dictation.audio'))).toBe(true)
  await page.evaluate(() => window.testHarness.disconnectMic())
  await expect(page.getByRole('alert')).toHaveText(words.pcmInterrupted)
  await page.getByRole('button', { name: words.dictationUseWindowsMic }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.filter((row) => row.name === 'pcmMicrophoneOpened')
    .map((row) => row.fields?.audio))).toEqual([
      { channelCount: 1, deviceId: { exact: 'mic-usb' } }, { channelCount: 1 },
    ])
})

test('dragging the floating microphone leaves dictation running and the controls visible', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  const widget = page.getByRole('main')
  const stop = page.getByRole('button', { name: words.stopRecording, exact: true })
  const expand = page.getByRole('button', { name: words.dictationExpand })
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(
    ({ name }) => name === 'dictation.firstPacket',
  ))).toBe(true)
  await stop.hover()
  const bounds = (await stop.boundingBox())!
  await page.mouse.down()
  await page.mouse.move(bounds.x + bounds.width / 2 + 10, bounds.y + bounds.height / 2)
  await expect(widget).toHaveClass(/dragging/)
  await expect(expand).toBeVisible()
  await page.mouse.up()
  await expect(widget).not.toHaveClass(/dragging/)
  await expect(stop).toHaveAttribute('aria-pressed', 'true')

  await expand.click()
  const grip = page.getByTitle(words.dictationDrag)
  await grip.hover()
  const header = (await grip.boundingBox())!
  await page.mouse.down()
  await page.mouse.move(header.x + header.width / 2 + 10, header.y + header.height / 2)
  await expect(widget).toHaveClass(/dragging/)
  await page.mouse.up()
  await stop.click()
  await expect(page.getByRole('button', { name: words.dictation, exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.flatMap(({ name, fields }) =>
    name === 'dictation.drag' ? [fields?.value] : name === 'dictation.stopDelivery' ? [name] : [],
  ))).toEqual(['start', 'stop', 'start', 'stop', 'dictation.stopDelivery'])
})

test('continue here closes the old dictation and appends the new session to the draft', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  await page.getByRole('button', { name: words.stopRecording, exact: true }).hover()
  await page.getByRole('button', { name: words.dictationExpand }).click()
  const draft = page.getByRole('log', { name: words.dictation })
  const move = page.getByRole('button', { name: words.dictationContinueHere })
  await move.click()
  await expect(draft).toHaveText('Live partial text, including the last word. Live partial text')
  expect(await page.evaluate(() => window.testHarness.calls.map(({ name }) => name)
    .filter((name) => name === 'dictation.start' || name === 'dictation.finish')))
    .toEqual(['dictation.start', 'dictation.finish', 'dictation.start'])
})

test('closing the dictation widget cancels in-flight audio before hiding', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  await page.getByRole('button', { name: words.stopRecording, exact: true }).hover()
  await page.getByRole('button', { name: words.dictationExpand }).click()
  const draft = page.getByRole('log', { name: words.dictation })
  await expect(draft).toHaveText('Live partial text')
  await page.evaluate(() => window.testHarness.holdDictationAudio())
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(
    ({ name, fields }) => name === 'dictation.audio' && fields?.held === true,
  ))).toBe(true)
  await page.getByRole('button', { name: words.close, exact: true }).click()
  await expect(page.getByRole('main')).toHaveAttribute('data-size', 'button')
  await page.evaluate(() => window.testHarness.releaseDictationAudio())
  expect(await page.evaluate(() => window.testHarness.calls.map(({ name }) => name)
    .filter((name) => ['dictation.cancel', 'dictation.finish', 'dictation.close'].includes(name))))
    .toEqual(['dictation.cancel', 'dictation.close'])
})

test('stop returns to idle while a decoder packet is still blocked', async ({ page }) => {
  await page.clock.install()
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  await page.getByRole('button', { name: words.stopRecording, exact: true }).hover()
  await page.getByRole('button', { name: words.dictationExpand }).click()
  await expect(page.getByRole('log', { name: words.dictation })).toHaveText('Live partial text')
  await page.evaluate(() => window.testHarness.holdDictationAudio())
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(
    ({ name, fields }) => name === 'dictation.audio' && fields?.held === true,
  ))).toBe(true)
  await page.getByRole('button', { name: words.stopRecording, exact: true }).click()
  await page.clock.fastForward(6000)
  await expect(page.getByRole('button', { name: words.dictation, exact: true })).toBeEnabled()
  await expect(page.getByRole('log', { name: words.dictation })).toHaveText('Live partial text')
  expect(await page.evaluate(() => window.testHarness.calls.some(
    ({ name, fields }) => name === 'dictation.problem' && fields?.value === 'finishTimeout',
  ))).toBe(true)
  await page.evaluate(() => window.testHarness.releaseDictationAudio())
})

test('choose and download dictation models from the catalog without changing the meeting model', async ({ page }) => {
  await page.evaluate(() => {
    const { snapshot } = window.testHarness
    const voice = { ...snapshot.models[0], label: 'Voice one', id: 'voice-one', role: 'dictation' }
    snapshot.settings.dictation_model = voice.id
    snapshot.models.push(voice, { ...voice, label: 'Voice two', id: 'voice-two' },
      { ...voice, label: 'Voice three', id: 'voice-three', ready: false })
  })
  await page.getByRole('button', { name: words.models, exact: true }).click()
  await expect(page.getByRole('heading', { name: words.dictationModels })).toBeVisible()
  const row = (label: string) => page.locator('.model-row').filter({ has: page.getByRole('heading', { name: label }) })
  await expect(row('Voice one').getByRole('radio')).toBeChecked()
  await row('Voice two').getByRole('radio').check()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.find((entry) => entry.name === 'preferences')?.fields))
    .toEqual({ values: { dictation_model: 'voice-two' } })
  await expect(row('Voice three').getByRole('radio')).toBeDisabled()
  await row('Voice three').getByRole('button', { name: words.download }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find((entry) => entry.name === 'preload')?.fields))
    .toEqual({ id: 'voice-three' })
})

test('follow a Devin summary in Tasks from running through failure, retry and completion', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.getByRole('tab', { name: words.summaryTask, exact: true }).click()
  await page.getByRole('button', { name: words.sendSummary }).click()
  await page.getByLabel(words.chooseAgent).selectOption('cli:devin')
  await page.getByLabel(words.summaryComment).fill('Show owners')
  await page.getByRole('button', { name: words.summarySend }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  const detail = page.locator('.item-detail')
  await expect(detail.getByText(words.summaryRunning)).toBeVisible()
  await expect(page.getByRole('button', { name: words.inbox + ' 1', exact: true })).toBeVisible()
  await page.evaluate(() => window.testHarness.finishSummary('failed'))
  await expect(detail.getByText('Devin CLI rejected the model.')).toBeVisible()
  await detail.getByRole('button', { name: words.rowActions }).click()
  await detail.getByRole('menuitem', { name: words.retry }).click()
  await expect(page.getByLabel(words.chooseAgent)).toHaveValue('cli:devin')
  await page.getByRole('button', { name: words.summarySend }).click()
  await expect(detail.getByText(words.summaryRunning)).toBeVisible()
  await page.evaluate(() => window.testHarness.finishSummary('ready'))
  await expect(page.locator('.record-entry').filter({ hasText: job.title })).toHaveCount(0)
  await expect(page.locator('.record-entry').filter({ hasText: pendingJob.title })).toBeVisible()
  await expect(page.getByRole('button', { name: words.inbox, exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.getByRole('tab', { name: words.summaryTask, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Launch decisions' })).toBeVisible()
  await expect(page.getByRole('row', { name: 'Ship on Tuesday Alex' })).toBeVisible()
})

test('save calendar details for an automatically queued recording and relink it from Library', async ({ page }) => {
  await page.evaluate(({ id, actual }) => {
    const { snapshot, emitStudioEvent } = window.testHarness
    snapshot.jobs = snapshot.jobs.map((item) => item.id === id
      ? { ...item, state: 'running', origin: 'native', title: 'Screen recording' } : item)
    snapshot.events.push({ ...actual, id: 'rescheduled-review', title: 'Review meeting', attendees: ['Dana'] })
    emitStudioEvent({ event: 'recorded', data: { id } })
  }, { id: pendingJob.id, actual: meeting })
  const card = page.getByRole('dialog', { name: words.editMeeting })
  await card.getByLabel(words.pickEvent).selectOption(meeting.id)
  await card.getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByRole('heading', { name: meeting.title })).toBeVisible()
  await expect(page.locator('.item-detail')).toContainText('Alex')
  expect(await page.evaluate(() => window.testHarness.calls.filter((call) => call.name === 'queue'))).toEqual([])

  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: job.title })
  await row.getByRole('button', { name: words.rowActions }).click()
  await row.getByRole('menuitem', { name: words.changeCalendarEvent }).click()
  const relink = page.getByRole('dialog', { name: words.changeCalendarEvent })
  await relink.getByLabel(words.pickEvent).selectOption('rescheduled-review')
  await relink.getByRole('button', { name: words.save, exact: true }).click()
  await expect(relink).toBeHidden()
  await row.getByRole('button', { name: /Launch recording/ }).click()
  await expect(page.locator('.item-detail')).toContainText('Dana')
  await row.getByRole('button', { name: words.rowActions }).click()
  await row.getByRole('menuitem', { name: words.showLinkedMeeting }).click()
  await expect(page.getByRole('dialog', { name: 'Review meeting' })).toBeVisible()
})

test('edit a prompt in source, preview its table and restore a saved revision', async ({ page }) => {
  await page.getByRole('button', { name: words.prompts, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'First revision' })).toBeVisible()
  await page.getByRole('button', { name: 'Markdown', exact: true }).click()
  await page.getByRole('textbox', { name: words.promptText }).fill('| Current |\n| --- |\n| Plan |')
  await page.getByRole('button', { name: words.agendaRich, exact: true }).click()
  await expect(page.getByRole('cell', { name: 'Plan' })).toBeVisible()
  await page.getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByText(/Version 2/)).toBeVisible()
  await page.getByRole('button', { name: words.promptHistory }).click()
  await page.getByRole('combobox', { name: words.promptHistory }).selectOption('1')
  await page.getByRole('button', { name: words.restorePrompt }).click()
  await expect(page.getByRole('heading', { name: 'First revision' })).toBeVisible()
  await expect(page.getByText(/Version 3/)).toBeVisible()
})

test('import a prompt folder and save changes made in the rich checklist', async ({ page }) => {
  await page.getByRole('button', { name: words.prompts, exact: true }).click()
  await page.getByRole('button', { name: words.importPromptFolder }).click()
  await expect(page.getByRole('status')).toContainText(words.importedPrompts.replace('{count}', '1'))
  await expect(page.getByRole('status')).toContainText(words.failedPrompts.replace('{count}', '1'))
  await page.getByRole('button', { name: 'Weekly planning', exact: true }).click()
  const editor = page.getByRole('textbox', { name: words.promptText })
  await expect(editor.getByRole('cell', { name: 'Plan' })).toBeVisible()
  await editor.getByRole('checkbox', { name: 'Check milestones' }).check()
  await page.getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByText(/Version 2/)).toBeVisible()
  await page.getByRole('navigation', { name: words.prompts }).getByRole('button', { name: /^Release notes/ }).click()
  await page.getByRole('button', { name: 'Weekly planning', exact: true }).click()
  await expect(editor.getByRole('checkbox', { name: 'Check milestones' })).toBeChecked()
  const saved = await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'saveSummaryPrompt')?.fields)
  expect(saved).toMatchObject({ id: 'imported', version: 1, body: expect.stringContaining('[x] Check milestones') })
})

test('a confirmed harness plugin appears as a selectable CLI adapter', async ({ page }) => {
  const workspace = page.getByRole('navigation', { name: words.workspace })
  await workspace.getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.plugins, exact: true }).click()
  await page.evaluate((path) => { window.testHarness.calendarPluginPicker.path = path }, harnessPluginPath)
  await page.getByRole('button', { name: words.installStudioPlugin, exact: true }).click()
  await expect(page.getByRole('dialog', { name: words.pluginReview })).toContainText('Fixture CLI')
  await expect(page.getByText(words.harnessRunsExecutable.replace('{name}', 'fixture'))).toBeVisible()
  await page.getByRole('dialog', { name: words.pluginReview })
    .getByRole('button', { name: words.pluginInstallConfirm, exact: true }).click()
  await expect(page.getByRole('status')).toHaveText('Installed Fixture CLI')
  await page.getByRole('button', { name: words.backFromSettings, exact: true }).click()
  await workspace.getByRole('button', { name: words.aiAgents, exact: true }).click()
  await page.getByRole('button', { name: words.addCliAgent }).click()
  await expect(page.getByRole('combobox', { name: words.agentAdapter }).getByRole('option', { name: 'Fixture CLI' }))
    .toHaveAttribute('value', 'fixture-cli')
  await page.getByRole('button', { name: words.close, exact: true }).click()
  await workspace.getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.plugins, exact: true }).click()
  await page.getByRole('button', { name: words.pluginActions + ' · Fixture CLI' }).click()
  await page.getByRole('menuitem', { name: words.removeCalendarPlugin }).click()
  await page.getByRole('dialog', { name: words.removeCalendarPlugin })
    .getByRole('button', { name: words.removeCalendarPlugin }).click()
  await expect(page.getByRole('region', { name: words.aiAgents })).not.toContainText('Fixture CLI')
  await expect(page.getByRole('region', { name: words.aiAgents })).toContainText('Codex')
})

test('a supplied harness can update, retain connection settings through removal, and reinstall', async ({ page }) => {
  const workspace = page.getByRole('navigation', { name: words.workspace })
  const plugins = page.getByRole('button', { name: words.plugins, exact: true })
  const menu = page.getByRole('button', { name: words.pluginActions + ' · Codex', exact: true })
  const review = page.getByRole('dialog', { name: words.pluginReview })
  await workspace.getByRole('button', { name: words.settings }).click()
  await plugins.click()
  await menu.click()
  await expect(page.getByRole('menuitem', { name: words.pluginUpdateFile })).toBeVisible()
  await page.getByRole('menuitem', { name: words.pluginUpdateFromStudio }).click()
  await expect(review).toContainText('1.0.0 → 1.1.0')
  await review.getByRole('button', { name: words.pluginUpdate }).click()
  await expect(review).toBeHidden()

  await menu.click()
  await page.getByRole('menuitem', { name: words.harnessConfigureConnection }).click()
  const editor = page.getByRole('dialog', { name: words.editAgent })
  await expect(editor.getByRole('combobox', { name: words.agentAdapter, exact: true })).toHaveValue('codex')
  await editor.getByRole('textbox', { name: words.agentPath }).fill('C:/Tools/codex.exe')
  await editor.getByRole('textbox', { name: words.agentArgs }).fill('--config\ncustom=true')
  await editor.getByLabel(words.agentModel).fill('private-model')
  await editor.getByRole('combobox', { name: words.agentReasoning, exact: true }).selectOption('medium')
  await editor.getByRole('button', { name: words.save }).click()
  await expect(editor).toBeHidden()

  await plugins.click()
  await menu.click()
  await page.getByRole('menuitem', { name: words.removeCalendarPlugin }).click()
  const removal = page.getByRole('dialog', { name: words.removeCalendarPlugin })
  await expect(removal).toContainText(words.pluginConnectionsIntact)
  await removal.getByRole('button', { name: words.removeCalendarPlugin }).click()
  await expect(menu).toHaveCount(0)

  await page.getByRole('button', { name: words.pluginInstallConfirm + ' · Codex' }).click()
  await expect(review).toContainText('1.1.0')
  await review.getByRole('button', { name: words.pluginInstallConfirm, exact: true }).click()
  await expect(review).toBeHidden()
  await menu.click()
  await page.getByRole('menuitem', { name: words.harnessConfigureConnection }).click()
  await expect(editor.getByRole('textbox', { name: words.agentPath })).toHaveValue('C:/Tools/codex.exe')
  await expect(editor.getByRole('textbox', { name: words.agentArgs })).toHaveValue('--config\ncustom=true')
  await expect(editor.getByLabel(words.agentModel)).toHaveValue('private-model')
  await expect(editor.getByRole('combobox', { name: words.agentReasoning, exact: true })).toHaveValue('medium')
})

test('link an inbox recording to a meeting and queue it for transcription', async ({ page }) => {
  await page.evaluate((id) => {
    window.testHarness.snapshot.jobs = window.testHarness.snapshot.jobs.map((item) =>
      item.id === id ? { ...item, state: 'failed', error: 'Transcription failed' } : item)
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, pendingJob.id)
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  await page.getByRole('button', { name: /Pending recording/ }).click()
  await page.locator('.job-heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.retry }).click()
  await page.getByLabel(words.pickEvent).selectOption(meeting.id)
  await page.getByRole('button', { name: words.transcribe, exact: true }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(page.getByRole('button', { name: /Launch planning.*Queued/ })).toBeVisible()
})

test('submit several recordings as one batch and keep a file error isolated', async ({ page }) => {
  await page.evaluate(() => window.testHarness.mediaSelection.paths.push('/week/one.wav', '/week/broken.wav', '/week/two.wav'))
  await page.getByRole('button', { name: words.workspaceActions }).click()
  await page.getByRole('menuitem', { name: words.importMedia }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByText('one.wav')).toBeVisible()
  await expect(page.getByText('two.wav')).toBeVisible()
  await page.getByRole('button', { name: words.transcribe, exact: true }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  const batch = await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'submitTranscriptionBatch'))
  expect(batch?.fields?.paths).toEqual(['/week/one.wav', '/week/broken.wav', '/week/two.wav'])
  await expect(page.getByRole('button', { name: /one\.wav/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /two\.wav/ })).toBeVisible()
})

test('export a copy by default and require a separate confirmation to move the original', async ({ page }) => {
  await page.evaluate(() => { window.studio!.choose = async () => '/target/transcripts' })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  await page.locator('[data-export-kind=transcript]').getByRole('button', { name: words.chooseFolder }).click()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'export')?.fields))
    .toMatchObject({ id: 'a'.repeat(32), destination: 'local-transcript', move_original: false })
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'localFolder')?.fields))
    .toEqual({ path: '/target/transcripts', kind: 'transcript' })
  await page.getByRole('dialog', { name: words.exportFiles }).getByRole('button', { name: words.later }).click()
  await page.getByRole('tab', { name: words.libraryFiles }).click()
  const transcript = page.locator('.file').filter({ hasText: '/test/launch.md' })
  await transcript.getByRole('button', { name: words.moveOriginal }).click()
  const confirm = page.getByRole('dialog', { name: words.moveOriginal })
  await expect(confirm).toContainText(words.moveOriginalDetail)
  await confirm.getByRole('button', { name: words.chooseFolder }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.filter((call) => call.name === 'export').at(-1)?.fields))
    .toMatchObject({ id: job.id, destination: 'local-transcript', move_original: true })
})

test('open the export dialog from library row actions', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  await expect(page.getByRole('dialog', { name: words.exportFiles })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Launch recording' })).toBeVisible()
})

test('upload each meeting file to Drive and offer removal after verification', async ({ page }) => {
  await page.evaluate(({ drive, account, summary }) => {
    const { snapshot, emitStudioEvent } = window.testHarness
    snapshot.summaries = { [summary.id]: summary }
    snapshot.destinations = [
      { ...drive, id: 'drive-video', kind: 'video', account },
      { ...drive, id: 'drive-transcript', kind: 'transcript', account },
      { ...drive, id: 'drive-summary', kind: 'summary', account },
      { ...drive, id: 'local-summary', kind: 'summary', type: 'local', label: 'Local summaries' },
    ]
    emitStudioEvent({ event: 'sync', data: {} })
  }, { drive: driveFolder, account: meeting.account, summary: finished })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await expect(page.getByRole('menuitem', { name: words.uploadToDrive })).toHaveCount(0)
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  const transfer = page.getByRole('dialog', { name: words.exportFiles })
  await expect(transfer).toBeVisible()
  await expect(transfer.getByRole('option', { name: /Local summaries/ })).toHaveCount(1)
  await transfer.getByRole('radio', { name: words.drive }).check()
  await expect(transfer.getByRole('option', { name: /Local summaries/ })).toHaveCount(0)
  for (const kind of ['video', 'transcript', 'summary']) {
    const file = transfer.locator(`[data-export-kind=${kind}]`)
    await file.getByRole('combobox').selectOption('drive-' + kind)
    await file.getByRole('button', { name: words.upload, exact: true }).click()
  }
  expect(await page.evaluate(() => window.testHarness.calls.filter((call) => call.name === 'export')
    .map((call) => call.fields?.destination))).toEqual(['drive-video', 'drive-transcript', 'drive-summary'])
  await expect(transfer.getByRole('button', { name: words.removeDriveOriginal })).toHaveCount(0)

  await page.evaluate(() => window.testHarness.finishDriveUpload('drive-summary'))
  const remove = transfer.getByRole('button', { name: words.removeDriveOriginal })
  await remove.click()
  const confirm = page.getByRole('dialog', { name: words.confirmDriveRemoval })
  await expect(confirm.getByText('/test/meeting-summary.md', { exact: true })).toBeVisible()
  await confirm.getByRole('button', { name: words.cancel }).click()
  expect(await page.evaluate(() => window.testHarness.calls.some((call) => call.name === 'removeDriveOriginal'))).toBe(false)
  await remove.click()
  await confirm.getByRole('button', { name: words.deleteItem }).click()
  await expect(transfer.locator('[data-export-kind=summary]')).toHaveCount(0)
  await expect(transfer.getByRole('button', { name: words.openInDrive })).toBeVisible()
  await expect(remove).toHaveCount(0)
  await transfer.getByRole('button', { name: words.later }).click()
  await page.getByRole('tab', { name: words.summaryTask }).click()
  await page.getByRole('button', { name: words.openInDrive }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'openLink')?.fields))
    .toEqual({ url: 'https://drive.google.com/file/d/drive-summary' })
})

test('browse existing Drive folders and upload without any saved destinations', async ({ page }) => {
  await page.evaluate((account) => {
    const { snapshot, emitStudioEvent } = window.testHarness
    snapshot.destinations = []
    snapshot.accounts = [{ id: account, email: 'work@example.test', name: 'Work', full_drive: true }]
    emitStudioEvent({ event: 'sync', data: {} })
  }, meeting.account)
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  const transfer = page.getByRole('dialog', { name: words.exportFiles })
  await transfer.getByRole('radio', { name: words.drive }).check()
  const transcript = transfer.locator('[data-export-kind=transcript]')
  await transcript.getByRole('button', { name: words.browseDriveFolders }).click()
  const picker = page.getByRole('dialog', { name: words.driveFolderList })
  await picker.getByRole('button', { name: /Projects/ }).click()
  await expect(picker.getByRole('button', { name: words.driveUseFolder })).toBeDisabled()
  await picker.getByRole('button', { name: 'Weekly calls' }).click()
  await picker.getByRole('button', { name: words.driveUseFolder }).click()
  await expect(transcript.locator('option:checked')).toContainText('Weekly calls · work@example.test')
  await transcript.getByRole('button', { name: words.upload, exact: true }).click()
  const calls = await page.evaluate(() => window.testHarness.calls)
  expect(calls.find((item) => item.name === 'driveFolder')?.fields)
    .toEqual({ account: meeting.account, folder: 'weekly', kind: 'transcript' })
  expect(calls.find((item) => item.name === 'export')?.fields?.destination).toBe('picked-weekly')
})

test('rename a recording from the library actions', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.renameRecording }).click()
  await page.getByRole('dialog').getByLabel(words.title).fill('Launch decision record')
  await page.getByRole('dialog').getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(page.getByRole('button', { name: /Launch decision record/ })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'linkMeeting')?.fields))
    .toMatchObject({ id: job.id, metadata: { title: 'Launch decision record' } })
})

test('rename a failed task without requeueing it', async ({ page }) => {
  await page.evaluate((id) => {
    window.testHarness.snapshot.jobs = window.testHarness.snapshot.jobs.map((item) =>
      item.id === id ? { ...item, state: 'failed', error: 'Transcription failed' } : item)
  }, pendingJob.id)
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Pending recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.renameRecording }).click()
  await page.getByRole('dialog').getByLabel(words.title).fill('Recovered interview')
  await page.getByRole('dialog').getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByRole('button', { name: /Recovered interview/ })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'queue'))).toBeUndefined()
})

test('name a voice, link a calendar email, and reopen the transcript from People', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  const article = page.locator('article.transcript')
  await article.getByRole('button', { name: words.linkParticipant }).click()
  const link = article.getByRole('dialog', { name: words.linkParticipant })
  await expect(link).toContainText('alex@example.test')
  await link.getByRole('button', { name: words.addPerson }).click()
  await link.getByLabel(words.personName).fill('Alexandra')
  await link.getByRole('button', { name: words.save }).click()
  await expect(article.getByRole('button', { name: 'Alexandra' })).toBeVisible()
  await article.getByRole('tab', { name: words.transcript, exact: true }).click()
  await article.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await article.getByRole('button', { name: words.speakerGroupsMode }).click()
  await article.getByRole('heading', { name: /Speaker 1/ }).getByRole('button').click()
  await article.getByRole('button', { name: new RegExp(words.assignGroup) }).click()
  const assign = article.getByRole('dialog', { name: new RegExp(words.assignGroup) })
  await assign.getByRole('searchbox').fill('alex@example.test')
  await assign.getByRole('button', { name: /Alexandra/ }).click()
  await expect(article.getByRole('heading', { name: /Alexandra/ })).toBeVisible()
  await page.getByRole('button', { name: words.people, exact: true }).click()
  await page.getByRole('searchbox', { name: words.personSearch }).fill('ALEXANDRA  example.test')
  await page.getByRole('button', { name: 'Alexandra', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Alexandra' })).toBeVisible()
  await expect(page.getByText('alex@example.test')).toBeVisible()
  await page.getByRole('region', { name: 'Alexandra' }).getByRole('button', { name: job.title }).click()
  await article.getByRole('tab', { name: words.transcript, exact: true }).click()
  await article.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await expect(article.locator('.segment').getByRole('button', { name: 'Alexandra' })).toBeVisible()
  await article.getByRole('button', { name: words.diarizationOptions }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(words.speakerCount).fill('2')
  await dialog.getByRole('button', { name: words.rediarizeWithCount }).click()
  await expect(dialog).toBeHidden()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'rediarize')?.fields))
    .toMatchObject({ id: job.id, speaker_count: 2 })
})

test('finish voice recognition in place and copy the resolved speaker', async ({ page }) => {
  await page.evaluate(() => {
    const app = window.testHarness
    app.transcript.job.diarization_state = 'ready'
    app.snapshot.people = [{ id: 'alex', name: 'Alex Alexander' }]
    Object.defineProperty(navigator.clipboard, 'writeText', {
      configurable: true, value: async (text: string) => { app.calls.push({ name: 'clipboard', fields: { text } }) },
    })
  })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.getByRole('tab', { name: words.transcript, exact: true }).click()
  await page.getByRole('button', { name: words.copyUtterances, exact: true }).click()
  const clipboard = () => page.evaluate(() =>
    window.testHarness.calls.filter((entry) => entry.name === 'clipboard').at(-1)?.fields?.text)
  await expect.poll(clipboard).toBe('Ship on Tuesday.')
  await page.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await page.getByRole('button', { name: words.recognizeSpeakers }).click()
  await expect(page.getByText(words.recognizingSpeakers, { exact: true })).toBeVisible()
  await page.evaluate(() => {
    window.testHarness.transcript.job.overrides = { 0: 'Old name' }
    window.testHarness.transcript.segments[0].person_id = 'alex'
    window.testHarness.finishRecognition()
  })
  await expect(page.getByText(words.recognizingSpeakers, { exact: true })).toBeHidden()
  await expect(page.getByRole('button', { name: 'Alex Alexander' })).toBeVisible()
  await page.getByRole('button', { name: words.copyTimedUtterances }).click()
  await expect.poll(clipboard).toBe('[00:00 – 00:30] Alex Alexander: Ship on Tuesday.')
})

test('dismiss a failed transcription task and delete its recording separately', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.jobs = window.testHarness.snapshot.jobs.map((item) => item.state === 'inbox'
      ? { ...item, state: 'failed', error: 'Transcription failed' }
      : item)
  })
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Pending recording' })
  await expect(row).toContainText('Transcription failed', { timeout: 3000 })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.deleteTask }).click()
  await expect(page.getByRole('dialog')).toContainText(words.deleteTranscriptionTaskDetail)
  await page.getByRole('dialog').getByRole('button', { name: words.deleteTask }).click()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'deleteTask')?.fields?.id)).toBe('b'.repeat(32) + ':transcription')
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(page.getByRole('heading', { name: words.untranscribedRecordings })).toBeVisible()
  await expect(row).not.toContainText('Transcription failed')
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.deleteRecording }).click()
  const confirmation = page.getByRole('dialog')
  await expect(confirmation.getByRole('checkbox', { name: words.deleteOriginalRecording })).not.toBeChecked()
  await confirmation.getByRole('button', { name: words.deleteRecording }).click()
  await expect.poll(async () => page.evaluate(() =>
    window.testHarness.calls.find((call) => call.name === 'removeRecording')?.fields,
  )).toEqual({ id: 'b'.repeat(32), include_source: false })
  await expect(row).toBeHidden()
})

test('cancel a running task and keep it available to dismiss', async ({ page }) => {
  await page.evaluate(({ job, pendingJob }) => {
    window.testHarness.snapshot.tasks = [
      { id: job.id + ':transcription', job_id: job.id, kind: 'transcription', title: 'Completed recording', started: job.started, event_key: null, state: 'ready', stage: null, progress: 1, error: null, result: job.result, result_available: true, action: '' },
      { id: pendingJob.id + ':transcription', job_id: pendingJob.id, kind: 'transcription', title: pendingJob.title, started: pendingJob.started, event_key: null, state: 'running', stage: 'transcribe', progress: 0.4, error: null, result: null, result_available: false, action: 'cancel' },
      { id: job.id + ':summary', job_id: job.id, kind: 'summary', title: job.title, started: job.started, event_key: null, state: 'failed', stage: 'summary', progress: 0, error: 'Agent failed', result: null, result_available: false, action: 'retry_summary' },
    ]
  }, { job, pendingJob })
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  await expect(page.getByText('Pending recording')).toBeVisible()
  await expect(page.getByText('Agent failed')).toBeVisible()
  await expect(page.getByText('Completed recording')).toHaveCount(0)
  const row = page.locator('.record-entry').filter({ hasText: pendingJob.title })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.cancelTask }).click()
  await expect(row).toContainText(words.cancelled)
  await row.getByRole('button', { name: words.rowActions }).click()
  await expect(page.getByRole('menuitem', { name: words.deleteTask })).toBeVisible()
})

test('merge two recordings in the chosen order and open the combined recording', async ({ page }) => {
  await page.evaluate((id) => {
    const part = window.testHarness.snapshot.jobs.find((item) => item.id === id)!
    Object.assign(part, { state: 'ready', title: 'Recording part two', result: '/test/part-two.md' })
  }, pendingJob.id)
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: job.title })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.mergeRecordings }).click()
  const preview = page.getByRole('dialog')
  await preview.getByLabel(words.mergeSecondPart).selectOption(pendingJob.id)
  await preview.getByRole('button', { name: words.swapMergeOrder }).click()
  await preview.getByLabel(words.title, { exact: true }).fill('Combined launch')
  await preview.getByRole('button', { name: words.mergeRecordings }).click()
  await expect(page.getByRole('heading', { name: 'Combined launch' })).toBeVisible()
  await expect(page.getByRole('button', { name: /Recording part two · 00:00/ })).toBeVisible()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find(
    (call) => call.name === 'mergeRecordings',
  )?.fields?.ids)).toEqual([pendingJob.id, job.id])
})

test('open the linked recording from a calendar meeting', async ({ page }) => {
  await page.getByText(meeting.title, { exact: true }).click()
  await page.getByRole('button', { name: words.goToLibraryRecording }).click()
  await expect(page.getByRole('heading', { name: 'Launch recording' })).toBeVisible()
  await expect(page.getByRole('tabpanel', { name: words.meetingDetailsTab }).getByText('Discuss the launch')).toBeVisible()
  await page.getByRole('tab', { name: words.transcript, exact: true }).click()
  await expect(page.getByText('Ship on Tuesday.')).toBeVisible()
})

test('edit a searched transcript chunk and keep local files separate from Drive copies', async ({ page }) => {
  const drive = 'https://drive.google.com/file/d/fixture-copy'
  await page.evaluate(({ id, ready, url }) => {
    const { snapshot, transcript } = window.testHarness
    snapshot.recording_tags = { [id]: ['Release'] }
    snapshot.summaries = { [id]: ready }
    transcript.segments.push({
      speaker: 'SPEAKER_01', start: 30, end: 39, timecode: '00:30 – 00:39', text: 'Review the schedule.',
    })
    transcript.exports = [{ kind: 'transcript', destination: 'drive-demo', url, name: 'launch.md' }]
    transcript.audio = true
    let paused = true
    let position = 0
    Object.defineProperties(HTMLMediaElement.prototype, {
      paused: { configurable: true, get: () => paused },
      duration: { configurable: true, get: () => 90 },
      currentTime: { configurable: true, get: () => position, set: (value: number) => { position = value } },
      play: { configurable: true, value(this: HTMLMediaElement) {
        paused = false
        this.dispatchEvent(new Event('play'))
        return Promise.resolve()
      } },
      pause: { configurable: true, value(this: HTMLMediaElement) {
        paused = true
        this.dispatchEvent(new Event('pause'))
      } },
    })
  }, { id: job.id, ready: finished, url: drive })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  const article = page.locator('article.transcript')
  await article.getByRole('button', { name: 'Release', exact: true }).click()
  await article.getByRole('button', { name: words.tagSage }).click()
  const recordingRow = page.locator('.record-entry').filter({ hasText: job.title })
  await expect(recordingRow.getByText('Release', { exact: true })).toHaveAttribute('data-color', 'sage')
  await article.getByRole('tab', { name: words.transcript, exact: true }).click()
  const search = article.getByRole('searchbox', { name: words.findTranscript })
  await search.fill('schedule')
  await expect(article.getByText('Ship on Tuesday.')).toBeHidden()
  await article.getByRole('button', { name: words.editTranscriptText }).click()
  await article.getByRole('textbox', { name: words.editTranscriptText }).fill('Approve the budget.')
  await article.getByRole('button', { name: words.save, exact: true }).click()
  await expect(article.getByText(words.noTranscriptMatches)).toBeVisible()
  await search.clear()
  const rows = article.locator('.segment')
  await expect(rows.nth(1).getByText('Approve the budget.')).toBeVisible()
  await article.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await rows.nth(1).getByRole('button', { name: 'Speaker 2' }).click()
  await article.getByRole('dialog', { name: new RegExp(words.onlyThisChunk) }).getByRole('button', { name: 'Speaker 1' }).click()
  await expect(rows.nth(1).getByRole('button', { name: 'Speaker 1' })).toBeVisible()
  await expect(rows.nth(0).getByText('Ship on Tuesday.')).toBeVisible()
  await rows.nth(1).getByRole('button', { name: words.playChunk + ' · 00:30' }).click()
  const audio = article.locator('audio')
  await expect(audio).toHaveJSProperty('currentTime', 30)
  await expect(audio).toHaveJSProperty('paused', false)
  await audio.evaluate((player: HTMLAudioElement) => {
    player.currentTime = 40
    player.dispatchEvent(new Event('timeupdate'))
  })
  await expect(audio).toHaveJSProperty('paused', true)
  await expect(audio).toHaveJSProperty('currentTime', 39)
  await article.getByRole('button', { name: words.download, exact: true }).click()
  await article.getByRole('tab', { name: words.summaryTask }).click()
  await expect(article.getByRole('cell', { name: 'Ship on Tuesday' })).toBeVisible()
  await article.getByRole('button', { name: words.download, exact: true }).click()
  await article.getByRole('tab', { name: words.libraryFiles }).click()
  const disk = article.getByRole('region', { name: words.onThisComputer })
  const cloud = article.getByRole('region', { name: words.drive })
  await expect(disk.getByText('/test/launch.md')).toBeVisible()
  await expect(cloud.getByText('/test/launch.md')).toHaveCount(0)
  await cloud.getByRole('button', { name: words.openInDrive }).click()
  expect(await page.evaluate(() => window.testHarness.calls.filter(({ name }) => name === 'downloadRecordingDocument').map(({ fields }) => fields)))
    .toEqual([{ id: job.id, kind: 'result' }, { id: job.id, kind: 'summary' }])
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'openLink')?.fields?.url)).toBe(drive)
})

test('filter library recordings by several exact tags', async ({ page }) => {
  await page.evaluate(({ first, second }) => {
    const data = window.testHarness.snapshot
    data.jobs = [first, { ...first, id: second.id, title: 'Operations recording' }]
    data.recording_tags = { [first.id]: ['Release'], [second.id]: ['Release', 'Ops'] }
  }, { first: job, second: pendingJob })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: words.filterByTags, exact: true }).click()
  const filter = page.getByRole('dialog', { name: words.filterByTags })
  await filter.getByRole('checkbox', { name: 'Release' }).check()
  await expect(page.getByRole('button', { name: /Launch recording/ })).toBeVisible()
  await filter.getByRole('checkbox', { name: 'Ops' }).check()
  await expect(page.getByRole('button', { name: /Operations recording/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /Launch recording/ })).toHaveCount(0)
  await filter.getByRole('button', { name: words.close }).click()
  await page.getByRole('button', { name: words.removeTagFilter + ' · Ops' }).click()
  await expect(page.getByRole('button', { name: /Launch recording/ })).toBeVisible()
  await page.getByLabel(words.searchTitle).fill('Missing')
  await expect(page.getByText(words.noRecordingTagMatches)).toBeVisible()
})


test('edit recording tags and rename a tag across recordings', async ({ page }) => {
  await page.evaluate(({ first, second }) => {
    window.testHarness.snapshot.recording_tags = { [first]: ['Release'], [second]: ['Release', 'Ops'] }
    window.testHarness.snapshot.tag_catalog = ['Release', 'Ops']
  }, { first: job.id, second: pendingJob.id })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.editRecordingTags }).click()
  const rowPicker = page.getByRole('dialog', { name: words.editRecordingTags })
  await rowPicker.getByRole('searchbox', { name: words.findTag }).fill('Reviewed')
  await rowPicker.getByRole('button', { name: words.createTag + ' «Reviewed»' }).click()
  await rowPicker.getByRole('button', { name: words.save }).click()
  await expect(row.getByText('Reviewed')).toBeVisible()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  const editor = page.locator('.recording-tags')
  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  const picker = editor.getByRole('dialog', { name: words.editRecordingTags })
  await picker.getByRole('searchbox', { name: words.findTag }).fill('Discard')
  await picker.getByRole('button', { name: words.createTag + ' «Discard»' }).click()
  await picker.getByRole('button', { name: words.cancel }).click()
  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  await expect(picker.getByRole('checkbox', { name: 'Discard' })).toHaveCount(0)
  await picker.getByRole('searchbox', { name: words.findTag }).fill('Offline')
  await picker.getByRole('button', { name: words.createTag + ' «Offline»' }).click()
  await picker.getByRole('checkbox', { name: 'Ops' }).check()
  await picker.getByRole('button', { name: words.save }).click()
  await expect(editor.getByRole('button', { name: 'Offline', exact: true })).toBeVisible()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.filter((call) => call.name === 'setRecordingTags').at(-1)?.fields?.tags)).toEqual(['Release', 'Reviewed', 'Offline', 'Ops'])

  await page.getByRole('button', { name: words.filterByTags, exact: true }).click()
  const filter = page.getByRole('dialog', { name: words.filterByTags })
  await filter.getByRole('checkbox', { name: 'Release' }).check()
  await filter.getByRole('button', { name: words.close }).click()
  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  await picker.getByRole('button', { name: words.editTag + ' · Release' }).click()
  await editor.getByLabel(words.newTagName).fill('Launch')
  await editor.getByRole('button', { name: words.renameTag }).click()
  await picker.getByRole('button', { name: words.close }).click()
  await expect(editor.getByRole('button', { name: 'Launch', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: words.removeTagFilter + ' · Launch' })).toBeVisible()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'renameRecordingTag')?.fields)).toEqual({ old: 'Release', new: 'Launch' })
  await expect.poll(async () => page.evaluate((id) => window.testHarness.snapshot.recording_tags?.[id], pendingJob.id)).toEqual(['Launch', 'Ops'])
})

test('use the same recording actions in the library row and transcript heading', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  const rowActions = await page.getByRole('menuitem').allTextContents()
  await page.keyboard.press('Escape')
  await row.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  const detailActions = await page.getByRole('menuitem').allTextContents()
  expect(detailActions).toEqual(rowActions)
})

test('show diarization models in a separate models group', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.models = [
      ...window.testHarness.snapshot.models,
      { id: 'sherpa-onnx-pyannote-segmentation-3-0', role: 'segmentation', path: '/models/seg', bytes: 5_000_000, ready: true, downloading: false, quantization: null },
      { id: 'wespeaker_en_voxceleb_resnet34_LM.onnx', role: 'embedding', path: '/models/emb.onnx', bytes: 6_000_000, ready: false, downloading: false, quantization: null },
    ]
  })
  await page.getByRole('button', { name: words.models, exact: true }).click()
  await expect(page.getByRole('heading', { name: words.speechModels })).toBeVisible({ timeout: 3000 })
  await expect(page.getByRole('heading', { name: words.diarizationModels })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'sherpa-onnx-pyannote-segmentation-3-0' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'wespeaker_en_voxceleb_resnet34_LM.onnx' })).toBeVisible()
})

test('suggest current meetings before starting a recording', async ({ page }) => {
  await page.getByText(meeting.title, { exact: true }).first().waitFor()
  await page.evaluate(() => {
    const now = Date.now()
    const item = window.testHarness.snapshot.events[0]
    item.start = new Date(now - 10 * 60_000).toISOString()
    item.end = new Date(now + 20 * 60_000).toISOString()
  })
  await page.getByRole('button', { name: words.startRecording }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel(words.pickEvent)).toBeVisible()
  await expect(dialog.getByLabel(words.title)).toHaveValue('Launch planning')
  await expect(dialog.getByLabel(words.attendees)).toHaveValue('Alex')
  await dialog.getByRole('button', { name: words.startRecording }).click()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'recordStart')?.fields)).toMatchObject({
    metadata: { event_key: meeting.id, title: 'Launch planning', attendees: ['Alex'] },
  })
})

test('copying a previous desktop recording to the archive is explicit', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.transcript.audio = true
    window.testHarness.snapshot.settings.processing = { username: 'studio', url: 'https://example.test' }
    window.testHarness.emitStudioEvent({ event: 'changed', data: {} })
  })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  const dialog = page.getByRole('dialog', { name: words.exportFiles })
  await expect(dialog.getByText(/example.test/)).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.some(c => c.name === 'exportArchive'))).toBe(false)
  await dialog.getByRole('button', { name: words.archiveExport, exact: true }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.find(c => c.name === 'exportArchive')?.fields))
    .toEqual({ id: 'a'.repeat(32), url: 'https://example.test', username: 'studio' })
  await expect(dialog.getByRole('button', { name: words.saved, exact: true })).toBeDisabled()
  await dialog.getByRole('button', { name: words.close, exact: true }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  await expect(dialog.getByRole('button', { name: words.archiveExport, exact: true })).toBeEnabled()
})
