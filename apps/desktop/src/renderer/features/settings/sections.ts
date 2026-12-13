export const settingsSections = [
  'calendars', 'plugins', 'googleIntegration', 'recordingMode', 'dictationSetup', 'destinations', 'paths', 'appearance', 'advancedSettings',
] as const

export type SettingsSection = typeof settingsSections[number]
