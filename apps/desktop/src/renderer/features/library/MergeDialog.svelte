<script lang="ts">
  import { untrack } from 'svelte'
  import type { Job, Locale } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { shortDate } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { mergeTarget, jobs, words, locale, close, submit, transcribe }: {
    mergeTarget: Job; jobs: Job[]; words: Words; locale: Locale; close: () => void
    submit: (ids: string[], title: string) => Promise<void>; transcribe?: (id: string) => void
  } = $props()
  let mergeOtherId = $state('')
  let mergeTitle = $state(untrack(() => (mergeTarget.title + ' · ' + words.mergedTitleSuffix).slice(0, 300)))
  let mergeReversed = $state(false)
  let merging = $state(false)
  let mergeProblem = $state('')
  const mergeOther = $derived(jobs.find((job) => job.id === mergeOtherId))

  async function mergeSelected() {
    if (!mergeOther?.result || merging || !mergeTitle.trim()) return
    merging = true
    mergeProblem = ''
    try {
      const ids = [mergeTarget.id, mergeOther.id]
      await submit(mergeReversed ? ids.reverse() : ids, mergeTitle)
      close()
    } catch (error) { mergeProblem = String((error as Error).message ?? error) }
    finally { merging = false }
  }
</script>

<Modal title={words.mergeRecordings} label={words.close}
  close={() => { if (!merging) close() }}>
  <form class="stack" onsubmit={(event) => { event.preventDefault(); void mergeSelected() }}>
    <p class="muted">{words.mergeRecordingsDetail}</p>
    <label class="field">{words.mergeSecondPart}
      <select bind:value={mergeOtherId} disabled={merging}>
        <option value="">{words.chooseRecording}</option>
        {#each jobs.filter((job) => job.id !== mergeTarget?.id) as part (part.id)}
          <option value={part.id}>{part.title} · {shortDate(part.started, locale)}{part.result ? '' : ' · ' + words.transcribe}</option>
        {/each}
      </select>
    </label>
    {#if mergeOther}
      <div class="row spread">
        <div class="stack">
          <small class="muted">{words.mergeOrder}</small>
          <ol><li>{mergeReversed ? mergeOther.title : mergeTarget.title}</li>
            <li>{mergeReversed ? mergeTarget.title : mergeOther.title}</li></ol>
        </div>
        <Button onclick={() => { mergeReversed = !mergeReversed }} disabled={merging}>{words.swapMergeOrder}</Button>
      </div>
      {#if transcribe && !mergeOther.result && ['inbox', 'cancelled', 'failed'].includes(mergeOther.state)}
        <Button onclick={() => {
          const id = mergeOther!.id
          close()
          transcribe?.(id)
        }}>{words.transcribe}</Button>
      {/if}
    {/if}
    <label class="field">{words.title}<input bind:value={mergeTitle} maxlength="300" disabled={merging} required /></label>
    {#if mergeProblem}<p role="alert" class="transcript-danger">{mergeProblem}</p>{/if}
    <div class="modal-footer">
      <Button onclick={close} disabled={merging}>{words.cancel}</Button>
      <Button type="submit" tone="primary" disabled={merging || !mergeOther?.result || !mergeTitle.trim()}>{words.mergeRecordings}</Button>
    </div>
  </form>
</Modal>
