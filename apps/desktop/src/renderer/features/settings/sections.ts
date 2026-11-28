export const settingsSections = [
  'calendars', 'googleIntegration', 'recordingMode', 'destinations', 'paths', 'appearance', 'advancedSettings',
] as const

export type SettingsSection = typeof settingsSections[number]
