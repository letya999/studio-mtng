export type ExtraAction = {
  label: string
  icon: 'calendar' | 'folderPlus' | 'folder' | 'copy' | 'user'
  onclick: () => void
  disabled?: boolean
}
