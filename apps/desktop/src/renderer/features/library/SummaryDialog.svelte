<script lang="ts">
  import { onMount } from 'svelte'
  import type { Desktop, Job, MeetingSummary, SummarySettings } from '../../../shared/contracts'
  import { modelLabel, reasoningLabel } from '../../../shared/agentLabels'
  import type { Words } from '../../../shared/i18n'
  import Modal from '../../shared/ui/Modal.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import MarkdownEditor from '../../shared/ui/MarkdownEditor.svelte'
  let { job, previous, api, words, close, started, configure, submit, initialPrompt = '' }: {
    submit?: (agent: string, prompt: string, comment: string) => Promise<void>; initialPrompt?: string
    job: Pick<Job, 'id' | 'title'>; api: Pick<Desktop, 'call' | 'openLink'>; words: Words; close: () => void; started: () => void; configure: () => void
    previous?: MeetingSummary
  } = $props()
  let options = $state<SummarySettings>()
  let selectedPrompt = $state('')
  let selectedAgent = $state('')
  let custom = $state('')
  let comment = $state('')
  let error = $state('')
  let busy = $state(false)
  const available = $derived(options?.agents.filter((item) => !item.harnessMissing) ?? [])
  onMount(() => { void api.call<SummarySettings>('summarySettings').then((settings) => {
    options = settings
    if (initialPrompt) custom = initialPrompt
    const prompt = previous?.prompt_id ?? settings.default_prompt
    const agent = previous?.agent_id ?? settings.default_agent
    selectedPrompt = settings.prompts.some((item) => item.id === prompt && !item.problem) ? prompt : 'custom'
    selectedAgent = settings.agents.some((item) => item.id === agent && !item.harnessMissing) ? agent : ''
  }).catch((reason: Error) => { error = reason.message }) })

  async function send(event: SubmitEvent) {
    event.preventDefault()
    if (busy) return
    busy = true
    error = ''
    try {
      if (submit) {
        const text = selectedPrompt === 'custom' ? custom : options?.prompts.find(p => p.id === selectedPrompt)?.body
        if (!text?.trim()) throw new Error(words.summaryPrompt)
        await submit(selectedAgent, text, comment)
      } else await api.call('summarize', {
        id: job.id, agent_id: selectedAgent, prompt_id: selectedPrompt === 'custom' ? '' : selectedPrompt,
        prompt: selectedPrompt === 'custom' ? custom : '', comment,
      })
      started()
    } catch (reason) { error = (reason as Error).message }
    finally { busy = false }
  }
</script>

<Modal title={words.sendSummary} label={words.close} close={() => { if (!busy) close() }}>
  <form class="form" onsubmit={send}>
    <p class="overflow">{job.title}</p>
    {#if options && available.length}
      <label class="field">{words.chooseAgent}
        <select bind:value={selectedAgent} required>
          <option value="">{words.chooseAgent}</option>
          {#each available as agent (agent.id)}
            <option value={agent.id}>{agent.name}{agent.model ? ' · ' + modelLabel(agent.model,
              options.harnesses?.find(({ id }) => id === agent.adapter)?.models) : ''}{agent.reasoning ? ' · ' + reasoningLabel(agent.reasoning, words) : ''}{agent.id === options.default_agent ? ' · ' + words.currentDefault : ''}</option>
          {/each}
        </select>
      </label>
      <label class="field">{words.summaryPrompt}
        <select bind:value={selectedPrompt} required>
          {#each options.prompts as prompt (prompt.id)}
            <option value={prompt.id} disabled={Boolean(prompt.problem)}>{prompt.builtin && prompt.name === 'Meeting summary' ? words.summaryHeading : prompt.name}{prompt.id === options.default_prompt ? ' · ' + words.currentDefault : ''}</option>
          {/each}
          <option value="custom">{words.customPrompt}</option>
        </select>
      </label>
      {#if selectedPrompt === 'custom'}
        <MarkdownEditor bind:text={custom} source={true} rows={5} {words}
          openLink={(url) => void api.openLink(url).catch((reason: Error) => { error = reason.message })} />
      {/if}
      <label class="field">{words.summaryComment}<textarea bind:value={comment} maxlength="8000" rows="3"></textarea></label>
      <div class="modal-footer">
        <Button type="submit" tone="primary" disabled={busy || !selectedAgent || selectedPrompt === 'custom' && !custom.trim()}>{words.summarySend}</Button>
      </div>
    {:else if options}
      <p class="muted">{words.noAgents}</p>
      <div class="modal-footer"><Button onclick={configure}>{words.configureAgents}</Button></div>
    {/if}
    {#if error}<p class="small overflow" role="alert">{error}</p>{/if}
  </form>
</Modal>
