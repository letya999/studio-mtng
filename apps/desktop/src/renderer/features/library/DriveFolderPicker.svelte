<script lang="ts">
  import { ArrowUp, ChevronRight, Folder } from '@lucide/svelte'
  import type { Account, Desktop, DriveFolder } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'

  let { accounts, preferred, api, words, close, select, authorize, authorizing = false }: {
    accounts: Account[]; preferred?: string; api: Desktop; words: Words; close: () => void
    select: (account: string, folder: string) => Promise<void>
    authorize: (account: string, fullDrive?: boolean) => Promise<void>; authorizing?: boolean
  } = $props()

  let accountId = $state('')
  const account = $derived(accounts.find((item) => item.id === accountId)
    ?? accounts.find((item) => item.id === preferred) ?? accounts[0])
  const selectedId = $derived(account?.id)
  const needsSignIn = $derived(account?.needs_sign_in)
  const fullDrive = $derived(account?.full_drive)
  let folders = $state<DriveFolder[]>([])
  let currentId = $state('')
  let query = $state('')
  let reload = $state(0)
  let loading = $state(true)
  let loadError = $state('')
  let busy = $state(false)
  let actionError = $state('')
  const byId = $derived(new Map(folders.map((folder) => [folder.id, folder])))
  const current = $derived(byId.get(currentId))
  const searching = $derived(query.trim().toLocaleLowerCase())
  const rows = $derived(folders.filter((folder) => searching
    ? names(folder).toLocaleLowerCase().includes(searching)
    : (folder.parent && byId.has(folder.parent) ? folder.parent : '') === (current?.id ?? ''))
    .sort((a, b) => a.name.localeCompare(b.name)))

  function names(folder: DriveFolder) {
    const path = [folder.name]
    const visited = new Set([folder.id])
    let parent = folder.parent && byId.get(folder.parent)
    while (parent && !visited.has(parent.id)) {
      visited.add(parent.id)
      path.unshift(parent.name)
      parent = parent.parent && byId.get(parent.parent)
    }
    return path.join(' / ')
  }

  $effect(() => {
    void reload
    void fullDrive
    folders = []
    currentId = ''
    query = ''
    loadError = ''
    actionError = ''
    if (!selectedId || needsSignIn) { loading = false; return }
    loading = true
    let active = true
    void api.call<DriveFolder[]>('folders', { account: selectedId, browse: true })
      .then((result) => { if (active) folders = result })
      .catch((error: Error) => { if (active) loadError = error.message })
      .finally(() => { if (active) loading = false })
    return () => { active = false }
  })

  async function act(action: () => Promise<void>) {
    if (busy) return
    busy = true
    actionError = ''
    try { await action() }
    catch (error) { actionError = error instanceof Error ? error.message : String(error) }
    finally { busy = false }
  }
</script>

<div class="stack">
  {#if account}
    <label class="field">{words.account}
      <select disabled={busy} value={account.id} onchange={(event) => { accountId = event.currentTarget.value }}>
        {#each accounts as item (item.id)}<option value={item.id}>{item.email}</option>{/each}
      </select>
    </label>
    {#if account.needs_sign_in}
      <div class="row wrap">
        <small class="muted">{words.googleSignInRequired}</small>
        <Button disabled={busy || authorizing} onclick={() => void act(() => authorize(account.id))}>
          {words.googleSignInAgain}
        </Button>
      </div>
    {:else if !account.full_drive}
      <div class="row wrap">
        <small class="muted">{words.driveFoldersLimited}</small>
        <Button disabled={busy || authorizing} onclick={() => void act(() => authorize(account.id, true))}>
          {words.driveAllowAllFolders}
        </Button>
      </div>
    {/if}
    {#if loading}
      <p class="muted" role="status">{words.driveFoldersLoading}</p>
    {:else if loadError}
      <p role="alert">{loadError}</p>
      <div><Button onclick={() => { reload += 1 }}>{words.retry}</Button></div>
    {:else if !account.needs_sign_in}
      <input type="search" aria-label={words.driveFolderSearch} placeholder={words.driveFolderSearch}
        bind:value={query} disabled={busy} />
      {#if current}
        <div class="row folder-path">
          <Button tone="icon" label={words.driveFolderParent} disabled={busy}
            onclick={() => { currentId = current?.parent ?? ''; query = '' }}><ArrowUp /></Button>
          <strong>{names(current)}</strong>
        </div>
      {/if}
      {#if rows.length}
        <ul aria-label={words.driveFolderList}>
          {#each rows as folder (folder.id)}
            <li><button type="button" disabled={busy} onclick={() => { currentId = folder.id; query = '' }}>
              <Folder /><span>{searching ? names(folder) : folder.name}</span>
              {#if !folder.writable}<small class="muted">{words.driveFolderReadOnly}</small>{/if}
              <ChevronRight />
            </button></li>
          {/each}
        </ul>
      {:else}
        <p class="muted">{searching ? words.driveFolderNoResults : words.driveFolderEmpty}</p>
      {/if}
    {/if}
  {/if}
  {#if actionError}<p role="alert">{actionError}</p>{/if}
  <div class="modal-footer">
    <Button disabled={busy} onclick={close}>{words.cancel}</Button>
    <Button tone="primary" disabled={busy || loading || !current?.writable || !!searching}
      onclick={() => { if (account && current) void act(() => select(account.id, current!.id)) }}>
      {words.driveUseFolder}
    </Button>
  </div>
</div>

<style>
  .folder-path { overflow-wrap: anywhere; }
  ul { list-style: none; margin: 0; padding: 0; max-height: min(250px, 34vh); overflow-y: auto;
    border: 1px solid var(--line); border-radius: var(--radius); }
  li + li { border-top: 1px solid var(--line); }
  li button { width: 100%; display: flex; gap: 9px; align-items: center; text-align: start;
    min-height: 38px; padding: 5px 9px; border: 0; background: none; }
  li button:hover:not(:disabled) { background: var(--hover); }
  li span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
</style>
