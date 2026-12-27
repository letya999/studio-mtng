<script lang="ts">
  import type { Desktop, WorkspaceApi, DictationDelivery, Preferences, Snapshot } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import AudioDevices from './AudioDevices.svelte'

  let { api, words, snapshot, refresh, disabled = false }: {
    api: Desktop | WorkspaceApi; words: Words; snapshot: Snapshot; disabled?: boolean; refresh: () => Promise<void>
  } = $props()
  const settings = $derived(snapshot.settings)
  const displayLanguages = $derived(new Intl.DisplayNames([settings.locale ?? 'en'], { type: 'language' }))
  const languages = $derived([...new Set(snapshot.models.filter((model) => model.role === 'dictation' && model.ready)
    .flatMap((model) => model.languages ?? []))])
  const detectorReady = $derived(snapshot.models.some((model) => model.role === 'language-id' && model.ready))
  let shortcut = $state('')
  let hold = $state(false)
  let preferred = $state('')
  let dictionary = $state('')
  let error = $state('')
  let busy = $state(false)
  const storedShortcut = $derived(settings.dictation_hotkey ?? 'Ctrl+Alt+Space')
  const storedHold = $derived(settings.dictation_hold ?? false)
  const storedPreferred = $derived((settings.dictation_languages ?? ['ru', 'en']).join(', '))
  const storedDictionary = $derived(settings.dictation_dictionary ?? '')
  $effect(() => { shortcut = storedShortcut; hold = storedHold })
  $effect(() => { preferred = storedPreferred })
  $effect(() => { dictionary = storedDictionary })
  const choices: [DictationDelivery, keyof Words | 'Ctrl+V' | 'Ctrl+Shift+V' | 'Shift+Insert'][] = [
    ['direct', 'dictationDirect'], ['ctrl-v', 'Ctrl+V'], ['ctrl-shift-v', 'Ctrl+Shift+V'],
    ['shift-insert', 'Shift+Insert'], ['draft', 'dictationDraftMode'],
  ]

  async function save(values: Partial<Preferences>) {
    await api.call('preferences', { values })
    await refresh()
  }
  async function saveOption(values: Partial<Preferences>) {
    busy = true
    error = ''
    try {
      const codes = values.dictation_languages
      if (codes && (codes.length > 12 || codes.some(code => !/^[a-z]{2,3}$/.test(code)))) {
        throw new Error(words.dictationLanguageError)
      }
      await save(values)
    }
    catch (reason) { error = (reason as Error).message }
    finally { busy = false }
  }
</script>

<div class="stack controls">
  <label class="check"><input type="checkbox" checked={settings.dictation_signal ?? ('choose' in api)} disabled={busy || disabled}
    onchange={(event) => void saveOption({ dictation_signal: event.currentTarget.checked })} />{words.dictationSignal}</label>
  <label class="check"><input type="checkbox" checked={settings.dictation_widget ?? false} disabled={busy || disabled}
    onchange={event => void saveOption({ dictation_widget: event.currentTarget.checked })} />{words.dictationButton}</label>
  {#if 'choose' in api}
  <div class="form form-grid">
    <label class="field">{words.dictationDelivery}
      <select value={settings.dictation_delivery ?? 'direct'} disabled={busy}
        onchange={(event) => void saveOption({ dictation_delivery: event.currentTarget.value as DictationDelivery })}>
        {#each choices as [mode, label] (mode)}<option value={mode}>{words[label as keyof Words] ?? label}</option>{/each}
      </select>
    </label>
  </div>
  <form class="form" onsubmit={(event) => {
    event.preventDefault()
    void saveOption({ dictation_hotkey: shortcut.trim(), dictation_hold: hold })
  }}>
    <label class="field">{words.dictationShortcut}<input bind:value={shortcut} maxlength="60" required spellcheck="false" /></label>
    <label class="check"><input type="checkbox" bind:checked={hold} />{words.dictationHold}</label>
    {#if hold}<p class="muted small">{words.dictationHoldFunctionKey}</p>{/if}
    <div class="row"><Button type="submit" disabled={busy}>{words.save}</Button></div>
  </form>
  {:else}
    <label class="field">{words.dictationDelivery}
      <select value={settings.dictation_copy ? 'copy' : 'draft'} disabled={busy || disabled}
        onchange={event => void saveOption({ dictation_copy: event.currentTarget.value === 'copy' })}>
        <option value="draft">{words.dictationDraftMode}</option>
        <option value="copy">{words.dictationAutoCopy}</option>
      </select>
    </label>
    <label class="field">{words.webProbeShortcut}
      <select value={settings.dictation_hotkey ?? ''} disabled={busy || disabled}
        onchange={event => void saveOption({ dictation_hotkey: event.currentTarget.value })}>
        <option value="">{words.off}</option>
        {#each ['F8', 'F9'] as key}<option value={key}>{key}</option>{/each}
      </select>
    </label>
    {#if settings.dictation_hotkey}
      <label class="check"><input type="checkbox" checked={!!settings.dictation_hold} disabled={busy || disabled}
        onchange={event => void saveOption({ dictation_hold: event.currentTarget.checked })} />{words.dictationHold}</label>
    {/if}
  {/if}
  <label class="field">{words.dictationSpeechLanguage}
    <select value={settings.dictation_language ?? ''} disabled={busy || disabled}
      onchange={(event) => void saveOption({ dictation_language: event.currentTarget.value })}>
      <option value="">{words.dictationModelDefault}</option>
      <option value="auto">{words.automatic}</option>
      {#each languages as language (language)}<option value={language}>{displayLanguages.of(language)}</option>{/each}
    </select>
  </label>
  {#if settings.dictation_language === 'auto'}
    {#if !detectorReady}<p class="muted small">{'choose' in api ? words.dictationAutoHint : words.webDictationAutoHint}</p>{/if}
    <form class="row wrap" onsubmit={(event) => {
      event.preventDefault()
      void saveOption({ dictation_languages: [...new Set(preferred.toLowerCase().split(/[\s,]+/).filter(Boolean))] })
    }}>
      <label class="field">{words.dictationPreferredLanguages}<input bind:value={preferred} maxlength="60" placeholder="ru, en" /></label>
      <Button type="submit" disabled={busy || disabled}>{words.save}</Button>
    </form>
  {/if}
  <details>
    <summary>{words.dictationDictionary}</summary>
    <form class="form" onsubmit={(event) => { event.preventDefault(); void saveOption({ dictation_dictionary: dictionary }) }}>
      <textarea rows="4" maxlength="8000" spellcheck="false" aria-label={words.dictationDictionary}
        aria-describedby="dictation-dictionary-format" bind:value={dictionary}></textarea>
      <p class="muted small" id="dictation-dictionary-format">{words.dictationDictionaryHint}</p>
      <div><Button type="submit" disabled={busy || dictionary === storedDictionary}>{words.save}</Button></div>
    </form>
  </details>
  <AudioDevices {api} {words} {settings} {save} dictation={!('choose' in api)} disabled={disabled || snapshot.recording?.active} />
  {#if error}<p role="alert">{error}</p>{/if}
</div>

<style>
  .controls > form { align-items: end; }
  details { border-block: 1px solid var(--line); padding-block: 12px; }
  summary { cursor: pointer; font-weight: 600; }
  details form { margin-top: 10px; }
</style>
