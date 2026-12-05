import { createRawSnippet, mount, type Component } from 'svelte'
import { FileText } from '@lucide/svelte'
import { messages } from '../src/shared/i18n'
import { api, calls, dictationAudio, dictationModel, finished, job, markdown, mediaSelection, meeting, options, pendingJob, snapshot, transcript } from './desktopFixture'
import '../src/renderer/theme.css'

const modules = import.meta.glob<{ default: Component<Record<string, unknown>> }>('../src/renderer/**/*.svelte')
const componentName = (path: string) => path.split('/').at(-1)!.replace('.svelte', '')
const components = Object.fromEntries(Object.entries(modules).map(([path, module]) => [
  componentName(path), module,
]))

const emit = (name: string) => (value?: unknown) => { calls.push({ name, fields: { value } }) }
const noOp = () => {}
const act = async (fn: () => Promise<unknown>) => { await fn() }
const content = (html: string) => createRawSnippet(() => ({ render: () => html }))
const props: Record<string, Record<string, unknown>> = {
  Button: { children: content('<span>Run</span>'), onclick: emit('clicked') },
  StoryButton: { label: 'Unavailable', tone: 'plain', disabled: true },
  ActionMenu: { id: 'actions', label: 'Test actions',
    children: content('<div><button type="button" role="menuitem">Save</button><button type="button" role="menuitem">Close</button></div>') },
  Modal: { title: 'Test dialog', label: 'Close', children: content('<p>Dialog body</p>'), close: emit('closed') },
  Markdown: {
    text: markdown + '\n\n[Open](https://docs.example.test/page) [Invalid](javascript:alert%281%29)\n\n<script>window.unsafe=1</script>\n\n![Remote](https://docs.example.test/beacon)',
  },
  MarkdownEditor: { text: '## Existing markup' },
  AudioPlayer: { src: '/missing.wav', onError: emit('audio-error') },
  AudioPreview: { id: pendingJob.id, track: 2 },
  CalendarGrid: {
    events: [meeting], jobs: [], view: 'timeGridWeek', date: new Date(meeting.start), timeZone: 'UTC',
    changed: noOp, select: emit('select'),
  },
  WorkspaceActions: { importFile: emit('file'), openDictation: emit('dictation'), sync: emit('syncCalendars') },
  CalendarOverlapList: {
    group: { id: 'overlap', start: Date.parse(meeting.start), end: Date.parse(meeting.end),
      sharedStart: Date.parse(meeting.start), sharedEnd: Date.parse(meeting.end),
      meetings: [meeting, { ...meeting, id: 'other-meeting', title: 'Other meeting' }] },
    zone: 'UTC', close: noOp, select: emit('overlapMeeting'),
  },
  MeetingAbout: {
    description: 'An extended agenda. '.repeat(500), attendees: ['Alex', 'Dana', 'Pat', 'Fourth attendee'],
  },
  MeetingMaterialRow: { icon: FileText, name: messages.transcript, activate: emit('openMaterial') },
  MeetingMaterials: { recordings: [job], summaries: { [job.id]: finished }, openRecording: emit('openMaterial') },
  MeetingPresentation: {
    mode: 'dialog', title: 'Meeting presentation', children: content('<p>Meeting body</p>'), close: emit('closed'),
  },
  StoryCalendar: { theme: 'dark', empty: true },
  MiniCalendar: { date: new Date(2026, 10, 23), select: (date: Date) => emit('date')(date.getDate()) },
  MeetingDetails: {
    meeting: { ...meeting, meeting_url: 'https://meet.google.com/abc-defg-hij' },
    calendar: 'Release calendar', zone: 'UTC', alternate: 'side', tags: ['Release'],
    switchView: emit('switch'), close: noOp, importRecording: noOp, saveTags: async () => {},
    recordings: [job], openRecording: emit('openRecording'),
  },
  RecordingActions: { job, api, words: messages, act, showMeeting: emit('meeting'),
    summarize: emit('summarize'), remove: emit('remove'), transcribe: emit('transcribe'), rename: emit('rename') },
  RecordingMeta: { job, snapshot, showMeeting: emit('meeting'), reveal: emit('reveal'), saveTags: async () => {}, renameTag: async () => {} },
  RecordingRow: { item: job, section: 'library', linked: meeting, active: true, act, select: emit('selected'),
    tags: ['Release'], showMeeting: noOp, summarize: emit('summarize'), remove: noOp, transcribe: noOp, rename: emit('rename') },
  InboxDetails: { selected: { ...pendingJob, diarization_state: 'running', diarization_progress: 0.42 }, snapshot, act, showMeeting: noOp, transcribe: emit('transcribe'), remove: noOp, rename: emit('rename') },
  RecordingCard: {
    job: pendingJob, candidates: [meeting], models: snapshot.models, defaultModel: snapshot.default_model,
    accounts: snapshot.accounts, accept: emit('accept'), match: noOp, close: noOp,
  },
  SummaryCard: { summary: finished, load: async () => markdown, open: emit('open') },
  SummaryDialog: { job, close: noOp, started: emit('started'), configure: noOp },
  TagChip: { tag: 'Release', color: 'sage' },
  RecordingTags: { tags: ['Release'], allTags: ['Release'], setColor: emit('tagColor'), saveTags: emit('saveTags') },
  RecordingTabs: { id: 'story', active: 'details', select: emit('tab') },
  FileLocationRow: { label: 'Recording · raw.webm', detail: '/demo/raw.webm', kind: 'video', open: emit('fileFolder') },
  LibraryFiles: {
    content: { ...transcript, exports: [{ kind: 'transcript', destination: 'drive', url: 'https://drive.google.com/file/d/report' }] },
    destinations: [], reveal: emit('revealFile'), openLink: emit('fileLink'), exportFiles: emit('exportFiles'),
  },
  TranscriptSegment: {
    line: transcript.segments[0], label: 'Speaker 1',
    options: [{ key: 'two', group: 'voices', name: 'Speaker 2', emails: [], choice: { speaker_id: 'SPEAKER_01' } }],
    canPlay: true, editable: true, play: emit('playChunk'), saveText: emit('saveText'), assign: emit('assignSpeaker'),
  },
  SpeakerPicker: {
    label: 'Speaker 1', scope: messages.assignSpeaker, choose: emit('assignSpeaker'),
    options: [
      { key: 'alex', group: 'meeting', name: 'Alex', emails: ['alex@example.test'], choice: { person_id: 'alex' } },
      { key: 'maria', group: 'people', name: 'Maria', emails: ['maria@example.test'], choice: { person_id: 'maria' } },
    ],
  },
  TranscriptPane: {
    segments: [...transcript.segments, { ...transcript.segments[0],
      text: 'Check the schedule. '.repeat(50) + 'Unique ending.', start: 30, end: 42, speaker: 'Speaker 2', speaker_id: 'SPEAKER_01' }],
    speakers: [], people: [], speakerName: (line: { speaker: string }) => line.speaker,
    canPlay: true, editable: true, play: (_: unknown, index: number) => emit('segmentIndex')(index), download: emit('download'),
  },
  TranscriptView: {
    content: transcript, snapshot, updated: async () => {}, settings: noOp,
    retry: noOp, showMeeting: noOp, summarize: emit('summarize'), removeTranscript: noOp, rename: emit('rename'),
  },
  Settings: { snapshot, section: 'appearance', refresh: async () => {}, signInAgain: noOp },
  AudioDevices: { settings: snapshot.settings, save: emit('saveDevices') },
  DictationSettings: { snapshot, refresh: async () => {} },
  ModelCatalog: { snapshot, act, refresh: async () => {} },
  DictationWidget: { autostart: true },
  PeopleView: { openRecording: emit('openRecording') },
  Diagnostics: {},
  PromptEditor: { prompt: options.prompts[0], changed: emit('changed') },
  PromptWorkspace: {},
  AgentSettings: {},
}

const harness = {
  calls,
  holdDictationModel() {
    dictationModel.ready = new Promise((resolve) => { dictationModel.release = resolve })
  },
  releaseDictationModel() { dictationModel.release() },
  holdDictationAudio() {
    dictationAudio.held = true
    dictationAudio.ready = new Promise((resolve) => { dictationAudio.release = resolve })
  },
  releaseDictationAudio() { dictationAudio.release() },
  snapshot,
  transcript,
  mediaSelection,
  files: Object.keys(modules).map(componentName).sort(),
  disconnectMic: noOp,
  audioDevices() {
    Object.defineProperty(navigator.mediaDevices, 'enumerateDevices', { configurable: true, value: async () => [
      { kind: 'audioinput', deviceId: 'mic-usb', label: 'USB microphone' },
      { kind: 'audiooutput', deviceId: 'speaker-usb', label: 'USB speakers' },
    ] })
  },
  mockPcmMicrophone() {
    Object.defineProperty(navigator.mediaDevices, 'getUserMedia', { configurable: true, value: async (media: MediaStreamConstraints) => {
      calls.push({ name: 'pcmMicrophoneOpened', fields: { audio: media.audio } })
      const context = new AudioContext({ sampleRate: 16_000 })
      const oscillator = context.createOscillator()
      const gain = context.createGain()
      gain.gain.value = 0.2
      const output = context.createMediaStreamDestination()
      oscillator.connect(gain).connect(output)
      oscillator.start()
      await context.resume()
      const track = output.stream.getAudioTracks()[0]
      Object.defineProperty(track, 'label', { value: 'USB microphone' })
      this.disconnectMic = () => { track.dispatchEvent(new Event('ended')) }
      const stop = track.stop.bind(track)
      track.stop = () => {
        stop()
        void context.close()
        calls.push({ name: 'pcmMicrophoneStopped' })
      }
      return output.stream
    } })
  },
  async render(name: string) {
    if (name === 'AudioDevices' || name === 'DictationSettings') this.audioDevices()
    if (name === 'App') { await import('../src/renderer/main'); return }
    if (name === 'DictationWidget') this.mockPcmMicrophone()
    const { default: component } = await components[name]()
    mount(component, {
      target: document.getElementById('app')!,
      props: { api, locale: 'en', words: messages, notice: noOp, openLink: api.openLink, ...props[name] },
    })
  },
}
declare global { interface Window { testHarness: typeof harness } }
window.studio = api
window.testHarness = harness
