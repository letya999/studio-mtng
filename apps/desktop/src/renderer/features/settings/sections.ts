export const settingsSections = [
  'calendars', 'googleIntegration', 'recordingMode', 'dictationSetup', 'destinations', 'paths', 'appearance', 'advancedSettings',
] as const

export type SettingsSection = typeof settingsSections[number]
