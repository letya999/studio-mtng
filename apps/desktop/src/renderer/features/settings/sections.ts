export const settingsGroups = [
  { title: 'settingsBasics', items: ['appearance', 'recordingMode', 'transcriptSettings', 'dictationSetup'] },
  { title: 'settingsIntegrations', items: ['calendars', 'googleIntegration', 'plugins'] },
  { title: 'settingsData', items: ['paths', 'serverSync', 'destinations'] },
  { title: 'settingsSystem', items: ['advancedSettings', 'diagnostics'] },
] as const

export type SettingsSection = typeof settingsGroups[number]['items'][number]
export const settingsSections = settingsGroups.flatMap<SettingsSection>(group => group.items)

// The web uses the current server and configures Google directly in Drive.
export const webSettingsGroups = settingsGroups.map(({ title, items }) => ({
  title, items: (items as readonly SettingsSection[]).filter(item =>
    item !== 'transcriptSettings' && item !== 'serverSync' && item !== 'advancedSettings'),
}))
