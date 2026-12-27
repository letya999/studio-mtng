<script lang="ts">
  import { FileAudio, Mic, RefreshCw } from '@lucide/svelte'
  import type { Words } from '../shared/i18n'
  import ActionMenu from './shared/ui/ActionMenu.svelte'

  let { words, importFile, openDictation, sync, exit, available = true,
    dictationDisabled = false, syncDisabled = false, syncing = false }: {
    words: Words; importFile?: () => void; openDictation?: () => void; sync: () => void
    exit?: import('svelte').Snippet; available?: boolean; dictationDisabled?: boolean; syncDisabled?: boolean; syncing?: boolean
  } = $props()
  const id = $props.id()
</script>

<ActionMenu id={'workspace-actions-' + id} label={words.workspaceActions} log="workspace.actions">
  {#if importFile}
  <button type="button" role="menuitem" tabindex="-1" disabled={!available} onclick={importFile}>
    <FileAudio />{words.importMedia}
  </button>
  {/if}
  {#if openDictation}
  <button type="button" role="menuitem" tabindex="-1" disabled={!available || dictationDisabled} onclick={openDictation}>
    <Mic />{words.startDictation}
  </button>
  {/if}
  {#if importFile || openDictation}<hr />{/if}
  <button type="button" role="menuitem" tabindex="-1" disabled={!available || syncDisabled || syncing} onclick={sync}>
    <RefreshCw />{syncing ? words.syncing : words.refreshCalendar}
  </button>
  {@render exit?.()}
</ActionMenu>
