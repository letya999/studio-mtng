<script lang="ts">
  import { AlertCircle } from '@lucide/svelte'
  import type { Account, CalendarSyncError, Locale, WorkCalendar } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'

  let { accounts, calendars, accountLabels, calendarLabels, locale, words, authorizing = false, syncing = false,
    retry, signIn, cancelSignIn }: {
    accounts: Account[]; calendars: WorkCalendar[]; accountLabels?: Record<string, string>
    calendarLabels?: Record<string, string>; locale: Locale; words: Words; authorizing?: boolean; syncing?: boolean
    retry: () => void; signIn: (account: string) => void; cancelSignIn: () => void
  } = $props()

  type Issue = CalendarSyncError | 'sign-in'
  const groups = $derived(accounts.flatMap((account) => {
    const affected = calendars.filter((calendar) => calendar.account === account.id && calendar.sync_error)
    const errors = [account.sync_error, ...affected.map((calendar) => calendar.sync_error)]
    const issue: Issue | undefined = account.needs_sign_in ? 'sign-in' : ([
      'permission', 'failed', 'network',
    ] as const).find((reason) => errors.includes(reason))
    return issue ? [{ account, issue, affected }] : []
  }))
  const needsSignIn = (issue: Issue) => issue === 'sign-in' || issue === 'permission'
  const issueText = $derived({ 'sign-in': words.googleSignInRequired, permission: words.calendarAccessRequired,
    network: words.calendarNetworkError, failed: words.calendarSyncError })
  const heading = $derived(groups.every(({ issue }) => issue === groups[0]?.issue)
    ? issueText[groups[0]?.issue ?? 'failed'] : words.calendarSyncError)
  const formatter = $derived(new Intl.DateTimeFormat(locale, { dateStyle: 'short', timeStyle: 'short' }))
</script>

{#if authorizing || groups.length}
  <section class="sync-status" aria-label={words.refreshCalendar}>
    <div class="status-header">
      {#if !authorizing}<AlertCircle size={16} aria-hidden="true" />{/if}
      <strong role="status">{authorizing ? words.googleWaiting : heading}</strong>
      {#if authorizing}<Button onclick={cancelSignIn}>{words.googleCancelSignIn}</Button>
      {:else if groups.length === 1 && needsSignIn(groups[0].issue)}
        <Button onclick={() => signIn(groups[0].account.id)}>{words.googleSignInAgain}</Button>
      {:else if groups.some(({ issue }) => !needsSignIn(issue))}
        <Button disabled={syncing} onclick={retry}>{syncing ? words.syncing : words.retry}</Button>
      {/if}
    </div>
    {#if groups.length && !authorizing}
      <details>
        <summary>{words.calendarSyncDetails}</summary>
        <ul>
          {#each groups as { account, issue, affected } (account.id)}
            <li>
              <div class="row wrap">
                <strong title={account.email}>{accountLabels?.[account.id] || account.name || account.email}</strong>
                {#if groups.length > 1}<span class="muted">{issueText[issue]}</span>{/if}
                {#if groups.length > 1 && needsSignIn(issue)}
                  <Button onclick={() => signIn(account.id)}>{words.googleSignInAgain}</Button>
                {/if}
              </div>
              {#if affected.length}
                <ul>
                  {#each affected as calendar (calendar.id)}
                    <li class="row wrap muted">
                      <span>{calendarLabels?.[account.id + '/' + calendar.id] || calendar.name}</span>
                      {#if calendar.last_synced_at && Number.isFinite(Date.parse(calendar.last_synced_at))}
                        <small>{words.calendarLastSynced} <time datetime={calendar.last_synced_at}>{formatter.format(new Date(calendar.last_synced_at))}</time></small>
                      {:else}<small>{words.calendarNeverSynced}</small>{/if}
                    </li>
                  {/each}
                </ul>
              {/if}
            </li>
          {/each}
        </ul>
      </details>
    {/if}
  </section>
{/if}

<style>
  .sync-status { display: flex; flex-wrap: wrap; align-items: start; gap: 0 12px;
    margin: 0 17px 10px; padding: 6px 10px; border: 1px solid var(--line); border-radius: 8px;
    background: var(--surface); font-size: 12px; min-width: 0; }
  .status-header { display: flex; flex-wrap: wrap; align-items: center; gap: 5px 9px; min-height: 32px; }
  .status-header :global(svg) { flex: none; color: var(--danger); }
  details[open] { flex-basis: 100%; }
  summary { color: var(--accent); cursor: pointer; padding: 7px 2px; }
  ul { padding: 0; margin: 0; list-style: none; }
  details > ul { padding: 3px 4px 4px; max-block-size: 20vh; overflow: auto; }
  details > ul > li + li { margin-top: 7px; }
  li li { padding-block: 4px; }
</style>
