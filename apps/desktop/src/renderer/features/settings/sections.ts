export const settingsGroups = [
  { title: 'settingsBasics', items: ['appearance', 'recordingMode', 'transcriptSettings', 'dictationSetup'] },
  { title: 'settingsIntegrations', items: ['calendars', 'googleIntegration', 'plugins'] },
  { title: 'settingsData', items: ['paths', 'serverSync', 'destinations'] },
  { title: 'settingsSystem', items: ['advancedSettings', 'diagnostics'] },
] as const

export type SettingsSection = typeof settingsGroups[number]['items'][number]
export const settingsSections = settingsGroups.flatMap<SettingsSection>(group => group.items)
