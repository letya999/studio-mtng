import { createRawSnippet, mount, type Component } from 'svelte'
import { FileText } from '@lucide/svelte'
import { messages } from '../src/shared/i18n'
import { agendaMarkdown, api, calls, detectedCall, driveFolder, dictationAudio, dictationModel, finished, finishDriveUpload, finishRecognition, finishSummary, emitStudioEvent, fixtureLive, job, markdown, mediaSelection, meeting, options, pendingJob, snapshot, transcript } from './desktopFixture'
import '../src/renderer/theme.css'
import { calendarPlugin, calendarPluginPicker, calendarPreview, pluginCalendar } from './desktopFixture'

const modules = import.meta.glob<{ default: Component<Record<string, unknown>> }>('../src/renderer/**/*.svelte')
const componentName = (path: string) => path.split('/').at(-1)!.replace('.svelte', '')
const components = Object.fromEntries(Object.entries(modules).map(([path, module]) => [
  componentName(path), module,
]))

const emit = (name: string) => (value?: unknown) => { calls.push({ name, fields: { value } }) }
const noOp = () => {}
const act = async (fn: () => Promise<unknown>) => { await fn() }
const content = (html: string) => createRawSnippet(() => ({ render: () => html }))
const profile = { id: 'maria', name: 'Мария Волкова', emails: ['maria@example.test', 'maria@work.test'],
  recordings: [{ id: job.id, title: job.title, started: job.started, examples: [{ start: 12, end: 26 }] }] }
const props: Record<string, Record<string, unknown>> = {
  Workspace: { snapshot, act, refresh: async () => {}, openRecording: emit('openRecording'), section: 'calendar', active: 1, pageTitle: 'Demo week', date: new Date(),
    sidebarClosed: false, view: 'timeGridWeek', toggle: emit('toggle'), go: emit('go'),
    goDate: emit('goDate'), children: content('<div>Workspace fixture</div>') },
  ArchiveDocument: { api, configure: noOp, initial: { id: 'fixture', title: 'Studio test', started: '2026-01-10T09:00:00Z',
    duration: 10, model: 'demo', segments: [{ start: 0, end: 5, speaker: 'A', text: 'Hello' }], summary: 'Notes' },
    list: { meetings: [], free: 1e10 }, tags: [], web: false, events: [], back: noOp, refresh: async () => {},
    lock: noOp, queued: noOp, request: async (name: string) => name === 'people' ? [] : { prompts: [] } },
  Archive: { request: async (action: string, data: Record<string, unknown>) => {
    const row = { id: 'fixture', title: 'Team review', duration: 48, state: 'ready', started: '2026-01-10T09:00:00Z' }
    if (action === 'list') return { meetings: [row], free: 2 ** 30 }
    if (action === 'save') return data
    return { ...row, segments: [{ start: 1, end: 3, speaker: 'Ada', text: 'Review complete' }], summary: 'Ready' }
  } },
  Button: { children: content('<span>Run</span>'), onclick: emit('clicked') },
  StoryButton: { label: 'Unavailable', tone: 'plain', disabled: true },
  ActionMenu: { id: 'actions', label: 'Test actions',
    children: content('<div><button type="button" role="menuitem">Save</button><button type="button" role="menuitem">Close</button></div>') },
  Modal: { title: 'Test dialog', label: 'Close', children: content('<p>Dialog body</p>'), close: emit('closed') },
  PluginInstaller: { candidate: calendarPreview, confirm: emit('pluginConfirmed'), close: emit('pluginClosed') },
  PluginsSettings: { snapshot, refresh: async () => emit('pluginsChanged')() },
  Markdown: {
    text: markdown + '\n\n[Open](https://docs.example.test/page) [Invalid](javascript:alert%281%29)\n\n<script>window.unsafe=1</script>\n\n![Remote](https://docs.example.test/beacon)',
  },
  MarkdownEditor: { text: '## Existing markup' },
  RichMarkdownEditor: { text: agendaMarkdown, label: messages.editAgenda, changed: emit('richEdit') },
  FloatingWidgetButton: { children: content('<button type="button">Floating action</button>'),
    expand: emit('floatingExpand'), close: emit('floatingClose'), drag: {},
    dragLabel: 'Move floating widget', expandLabel: 'Expand floating widget', closeLabel: 'Close floating widget' },
  AgendaDocument: { initial: agendaMarkdown, save: async (value: string) => emit('agendaSave')(value),
    download: async () => emit('agendaDownload')(), collapse: emit('agendaCollapse') },
  LiveTranscript: { live: fixtureLive, elapsed: 65, collapse: emit('liveCollapse') },
  AudioPlayer: { src: '/missing.wav', onError: emit('audio-error') },
  AudioPreview: { id: pendingJob.id, track: 2 },
  CalendarFrame: { events: [meeting], jobs: [], view: 'timeGridWeek', date: new Date(meeting.start),
    changed: noOp, select: emit('select'), mode: 'dialog', meeting, close: emit('close'),
    meetingBody: content('<span>Meeting details</span>') },
  CalendarGrid: {
    events: [meeting], jobs: [], view: 'timeGridWeek', date: new Date(meeting.start), timeZone: 'UTC',
    changed: noOp, select: emit('select'),
  },
  CalendarSyncStatus: {
    accounts: [{ id: '1', name: 'Work', email: 'work@example.test', full_drive: false, sync_error: 'permission' }],
    calendars: [{ ...snapshot.calendars[0], sync_error: 'permission', last_synced_at: meeting.start }],
    retry: emit('retrySync'), signIn: emit('signIn'), cancelSignIn: noOp,
  },
  CalendarPluginsSettings: { snapshot: { ...snapshot, calendar_plugins: [calendarPlugin], calendar_accounts: [] },
    refresh: async () => emit('pluginsChanged')() },
  CalendarEventDialog: { action: 'copy', meeting, calendars: [pluginCalendar], events: [], plugins: [calendarPlugin],
    accounts: [{ id: pluginCalendar.account, name: 'Calendar owner', email: 'owner@example.test', full_drive: false }],
    close: emit('closed'), saved: async (event: unknown) => emit('calendarSaved')(event) },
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
  StoryCalendar: { empty: false },
  MeetingSource: {
    source: { calendar: 'Release calendar', provider: 'Bitrix24 Calendar', account: 'work@example.test' }, color: '#568d76',
  },
  MiniCalendar: { date: new Date(2026, 10, 23), select: (date: Date) => emit('date')(date.getDate()) },
  MeetingDetails: {
    meeting: { ...meeting, meeting_url: 'https://meet.google.com/abc-defg-hij' },
    calendar: 'Release calendar', zone: 'UTC', alternate: 'side', tags: ['Release'],
    switchView: emit('switch'), close: noOp, importRecording: noOp, saveTags: async () => {},
    editEvent: emit('editEvent'), deleteEvent: emit('deleteEvent'),
    recordings: [job], openRecording: emit('openRecording'),
  },
  RecordingActions: { job, linked: meeting, api, words: messages, act, showMeeting: emit('meeting'),
    exportFiles: emit('exportFiles'), editTags: emit('editTags'), remove: emit('remove'), transcribe: emit('transcribe'),
    rename: emit('rename'), editAssociation: emit('editAssociation') },
  RecordingMeta: { job: { ...job, remote: { url: 'https://example.org', audio: 'sample' } }, snapshot, showMeeting: emit('meeting'), reveal: emit('reveal'), saveTags: async () => {}, renameTag: async () => {} },
  RecordingList: { section: 'library', entries: [{ job }], options: ['Release'], snapshot,
    localCalendarKey: 'local/recordings', row: content('<span>Listed meeting</span>'), children: content('<span>Selected meeting</span>') },
  RecordingRow: { item: job, section: 'library', linked: meeting, active: true, act, select: emit('selected'),
    tags: ['Release'], showMeeting: noOp, exportFiles: emit('exportFiles'), remove: noOp, transcribe: noOp, rename: emit('rename') },
  InboxDetails: { selected: { ...pendingJob, diarization_state: 'running', diarization_progress: 0.42 }, snapshot, act, showMeeting: noOp, transcribe: emit('transcribe'), remove: noOp, rename: emit('rename') },
  RecordingCard: {
    job: pendingJob, candidates: [meeting], models: snapshot.models, defaultModel: snapshot.default_model,
    accounts: snapshot.accounts, accept: emit('accept'), match: noOp, close: noOp,
  },
  CallStatus: { calls: [detectedCall, { ...detectedCall, id: 'unlinked', client: 'Zoom',
    meetings: [], without_event: true }], zone: 'UTC',
    start: (call: string, event: string) => emit('startCall')({ call, event }) },
  MeetingTimeline: { entries: [{ id: 'mark', offset: 61, kind: 'mark', text: '' }], seek: emit('seekMark') },
  MeetingPanel: {
    title: meeting.title, source: messages.captureMicrophone,
    panel: { id: job.id, series: 'series', entries: [], agenda: [{ title: 'Updates', minutes: 5 },
      { title: 'Blockers', minutes: 3 }], agenda_index: 0, agenda_started: 0 }, elapsed: 61,
    live: fixtureLive,
    save: async (action: string, fields: unknown) => emit('savePanel')({ action, fields }),
  },
  CalendarDriveSettings: { destinations: [driveFolder],
    accounts: [{ id: driveFolder.account, email: 'other@example.test', name: 'QA', full_drive: false }],
    save: (folder: string, kinds: string[]) => emit('calendarDrive')({ folder, kinds }) },
  SummaryCard: { summary: finished, load: async () => markdown, open: emit('open') },
  MergeDialog: { mergeTarget: job, jobs: [job, { ...job, id: 'second', title: 'Second' }], close: emit('closed'),
    submit: async (ids: string[]) => emit('merged')(ids) },
  SummaryDialog: { job, close: noOp, started: emit('started'), configure: noOp },
  TagChip: { tag: 'Release', color: 'sage' },
  TagPicker: { options: ['Offline', 'Release'], value: ['Offline'], label: messages.filterByTags, change: emit('filterTags') },
  RecordingTags: { tags: ['Release'], allTags: ['Release'], setColor: emit('tagColor'), saveTags: emit('saveTags') },
  RecordingTabs: { id: 'story', active: 'details', select: emit('tab') },
  DriveFolderPicker: {
    accounts: [{ id: 'fixture', email: 'work@example.test', name: 'Work', full_drive: false },
      { id: 'backup-drive-account', email: 'backup@example.test', name: 'Backup', full_drive: true }],
    close: emit('close'), select: async (account: string, folder: string) => emit('driveSelection')({ account, folder }),
    authorize: async (account: string, full: boolean) => emit('driveAuthorization')({ account, full }),
  },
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
      text: 'Check the schedule. '.repeat(50) + 'Unique ending.', start: 30, end: 42, speaker: 'SPEAKER_01', speaker_id: 'SPEAKER_01' },
      { ...transcript.segments[0], text: 'Unassigned words', start: 42, end: 43, speaker: 'UNKNOWN' },
      { ...transcript.segments[0], text: '', start: 43, end: 43.2, speaker: 'SPEAKER_02' }],
    speakers: [], people: [], speakerName: (line: { speaker: string }) => line.speaker === 'SPEAKER_01'
      ? 'Speaker 2' : line.speaker === 'UNKNOWN' ? messages.unknown : line.speaker,
    profiles: { SPEAKER_01: { id: 'maria', name: 'Maria', reference: { job_id: job.id, start: 4, end: 8 } } },
    assignGroup: async (_: unknown, choice: unknown) => emit('assignReview')(choice),
    canPlay: true, editable: true, play: (_: unknown, index: number) => emit('segmentIndex')(index), download: emit('download'),
  },
  TranscriptView: {
    content: transcript, snapshot, updated: async () => {}, settings: noOp,
    retry: noOp, showMeeting: noOp, summarize: emit('summarize'), removeTranscript: noOp, rename: emit('rename'),
  },
  ProcessingSettings: { snapshot, refresh: async () => {} },
  Settings: { snapshot, section: 'appearance', refresh: async () => {}, signInAgain: noOp },
  AudioDevices: { settings: snapshot.settings, save: emit('saveDevices') },
  DictationSettings: { snapshot, refresh: async () => {} },
  ModelCatalog: { snapshot, act, refresh: async () => {} },
  DictationWidget: { autostart: true },
  PeopleView: { openRecording: emit('openRecording') },
  PersonAvatar: { name: profile.name },
  PersonCard: { person: profile, email: profile.emails[1], open: emit('openProfile') },
  PeopleProfile: { person: profile, back: emit('back'), edit: emit('editPerson'),
    openRecording: emit('openRecording'), exclude: emit('excludeVoiceExample'), report: noOp },
  Diagnostics: {},
  PromptEditor: { prompt: options.prompts[0], changed: emit('changed') },
  PromptWorkspace: {},
  AgentSettings: {},
}

const harness = {
  calls,
  finishDriveUpload,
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
  calendarPluginPicker,
  finishRecognition, finishSummary, emitStudioEvent,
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
