export type Locale = 'en' | 'ru'
export type CaptureMode = 'screen' | 'microphone'
export const callClients = ['Google Meet', 'Zoom', 'Yandex Telemost', 'Microsoft Teams', 'Slack'] as const
export type DetectionMode = 'off' | 'observe' | 'auto'
export type AgendaItem = { title: string; minutes: number }
export type MeetingEntry = { id: string; offset: number; kind: 'mark' | 'note'; text: string }
export type MeetingPanel = { id: string; series?: string | null; entries: MeetingEntry[]; agenda: AgendaItem[]
  agenda_index: number; agenda_started: number; markdown?: string; description?: string; description_html?: string }
export type LiveTrack = 'microphone' | 'call'
export type LiveLine = { id: number; track: LiveTrack; offset: number; end: number; text: string
  draft?: boolean; tail?: string; interrupted?: boolean }
export type LiveMeetingText = { state: 'warming' | 'ready' | 'lagging' | 'unavailable' | 'disabled'; lines: LiveLine[] }
export type MeetingWidgetState = {
  id: string; title: string; source: string; active: boolean; elapsed: number; visible: boolean; expanded: boolean; live?: LiveMeetingText
  paused?: boolean; notice?: string
}
export type FloatingGesture = 'move' | 'resize'
export type MeetingWidgetCommand =
  | { action: 'open' | 'state' | 'agenda' | 'hide' | 'start' }
  | { action: 'download' | 'stop' | 'pause' | 'resume'; id: string }
  | { action: 'expand'; expanded: boolean }
  | { action: 'gesture'; gesture: FloatingGesture; phase: 'start' | 'stop' }
  | { action: 'resize'; direction: 'ArrowLeft' | 'ArrowRight' | 'ArrowUp' | 'ArrowDown' }
  | { action: 'save'; id: string; markdown: string }
  | { action: 'annotate'; id: string; kind: 'mark' | 'note' | 'agenda' | 'next'; fields?: Record<string, unknown> }
export type DetectedCall = {
  id: string; client: typeof callClients[number]; started: string
  state: 'active' | 'reconnecting' | 'ended'; offer: boolean
  without_event?: boolean; time_match?: boolean; exact_match?: boolean; auto_event?: string | null
  meetings: { id: string; title: string; calendar_name: string; start: string; mode: DetectionMode }[]
}
export type Theme = 'system' | 'light' | 'dark'
export type DictationSize = 'button' | 'medium' | 'large'
export type JobState = 'inbox' | 'queued' | 'running' | 'cancelled' | 'failed' | 'review' | 'ready'
export type MediaKind = 'video' | 'transcript' | 'summary'
export type TagColor = 'gray' | 'pink' | 'lilac' | 'blue' | 'sage' | 'sand'
export type FileKind = 'media' | 'transcript' | 'oauth' | 'obs' | 'agent' | 'directory'
export type SummaryPrompt = { id: string; name: string; body: string; filename?: string; version?: number; builtin?: boolean; problem?: string }
export type PromptVersion = { version: number; name: string; body: string; created_at: string }
export type Harness = string
export type HarnessDetails = {
  id: Harness; name: string; version: string; kind: 'cli' | 'api'
  executable?: string; reasoning: boolean; models?: Record<string, string>; reasoningLevels?: string[]
}
export type SummaryAgent = {
  id: string; name: string; kind: 'cli' | 'api'; adapter?: Harness
  executable?: string; args?: string[]; base_url?: string; has_key?: boolean
  model: string; reasoning: string; detected?: boolean; harnessMissing?: boolean
}
export type SummarySettings = {
  prompts: SummaryPrompt[]; agents: SummaryAgent[]; default_prompt: string; default_agent: string
  harnesses?: HarnessDetails[]
  harnessPackages?: HarnessDetails[]
  calendarPackages?: CalendarConnector[]
}
export type MeetingSummary = {
  id: string; status: 'running' | 'ready' | 'failed' | 'cancelled'; path: string | null; output_path?: string
  agent_id?: string; prompt_id?: string; error?: string; available: boolean; updated_at: string
}
export type Job = {
  id: string
  remote?: { url?: string; audio?: string; original?: string }
  title: string
  description: string
  attendees: string[]
  attendee_contacts?: AttendeeContact[]
  source: string
  started: string
  ended: string | null
  origin: string
  state: JobState
  stage: string | null
  progress: number
  audio_duration: number | null
  audio_processed: number
  error: string | null
  event_key: string | null
  meeting_url: string | null
  model: string | null
  diarize: number
  speaker_count: number | null
  track: number | null
  result: string | null
  names: Record<string, string>
  overrides: Record<string, string>
  fingerprint?: string | null
  batch_id?: string | null
  capture_id?: string | null
  capture_state?: 'complete' | 'incomplete'
  diarization_state?: 'off' | 'queued' | 'running' | 'ready' | 'failed' | 'cancelled'
  diarization_error?: string | null
  diarization_progress?: number
  summary_requested?: number
  transcript_path?: string | null
  summary_path?: string | null
  transcript_url?: string | null
  summary_url?: string | null
  video_path?: string | null
  video_url?: string | null
}
export type Meeting = {
  version?: number
  id: string
  calendar_removed?: boolean
  remote_id?: string
  event_location?: string
  description_html?: string
  series?: string | null
  occurrence?: string
  organizer_copy?: boolean
  copy_ids?: string[]
  account: string
  calendar: string
  calendar_name: string
  calendar_plugin?: string | null
  color: string
  title: string
  description: string
  attendees: string[]
  has_guests?: boolean
  attendee_contacts?: AttendeeContact[]
  organizer?: string
  start: string
  end: string
  all_day: boolean
  start_date: string | null
  end_date: string | null
  url: string
  meeting_url: string
  local_job_id?: string
  transcript_path?: string | null
  summary_path?: string | null
  video_path?: string | null
  video_url?: string | null
}
export type CalendarSyncError = 'network' | 'failed' | 'permission'
export type Account = {
  calendar_plugin?: string; calendar_write?: boolean
  calendar_connected?: boolean; calendar_plugin_available?: boolean
  calendar_auth?: 'password' | 'token' | 'webhook' | 'none'
  calendar_connection?: string; calendar_login?: string; calendar_portal?: string
  id: string; email: string; name: string; full_drive: boolean; needs_sign_in?: boolean
  sync_error?: CalendarSyncError
}
export type WorkCalendar = {
  plugin?: string; writable?: boolean; can_authorize_write?: boolean; connected?: boolean
  id: string; account: string; name: string; color: string; primary: boolean
  selected?: boolean
  timeZone?: string; last_synced_at?: string; sync_error?: CalendarSyncError; sync_event_count?: number
}
export type CalendarConnectionMethod = {
  id: string; kind: 'basic' | 'token' | 'browser' | 'webhook' | 'ical'; label: string
  label_ru?: string | null; help?: string | null; help_ru?: string | null
  endpoint?: string | null
}
export type CalendarConnector = {
  api: number; id: string; name: string; version: string; origin: string
  description?: string; description_ru?: string
  auth: 'google' | 'password' | 'token' | 'webhook' | 'none'; write: boolean
  oauth_url?: string | null
  oauth_api?: string | null
  connections?: CalendarConnectionMethod[]
}
export type StudioPluginTarget = { type: 'calendar' | 'harness'; id: string }
export type PluginAccessChange = {
  kind: 'network' | 'scope' | 'write' | 'credentials' | 'connection' | 'command'
  value: string
}
export type PluginUpdate = { previous: string; additions: PluginAccessChange[]; reconnect: boolean; blocked?: boolean }
export type CalendarPluginAccess = {
  network: { url: string; kind: 'calendar' | 'signIn' | 'token' | 'identity' }[]
  dynamic: boolean; write: boolean
}
export type PluginModuleReview = {
  imports: string[]
  problem?: 'malformed' | 'interface' | 'imports'
}
export type StudioPluginPreview = { digest: string; source: string; update: PluginUpdate } & (
  { type: 'calendar'; manifest: CalendarConnector; access: CalendarPluginAccess; module: PluginModuleReview } |
  { type: 'harness'; manifest: HarnessDetails & { description?: string; description_ru?: string }; environment: string[] }
)
export type MeetingFile = { name: string; path?: string; url?: string }
export type SuggestedMeetingFile = { name: string; path: string; kind: 'media' | 'transcript' }
export type Destination = {
  id: string; type: 'local' | 'drive'; kind: MediaKind; label: string; folder: string; account?: string
}
export type DriveFolder = { id: string; name: string; parent: string | null; writable: boolean }
export type CalendarDrive = { folder: string; destinations: Partial<Record<MediaKind, string>> }
export type Model = {
  id: string; role: string; path: string; bytes: number; ready: boolean
  label?: string
  languages?: string[]
  adapter?: string
  version?: string
  quality?: { language: string; wer: number; source: string; url?: string }[]
  downloading: boolean; quantization: string | null
}
export type DictationCommand = 'open' | 'models' | 'settings' | 'arm' | 'start' | 'audio' | 'finish' | 'cancel' | 'copy' | 'close'
  | 'target' | 'resize' | 'edit' | 'problem' | 'stopDelivery' | 'drag' | 'firstPacket'
export type DictationTarget = 'ready' | 'noField' | 'paused' | 'blocked' | 'unsupported'
export type DictationDelivery = 'direct' | 'ctrl-v' | 'ctrl-shift-v' | 'shift-insert' | 'draft'
export type DictationUpdate = {
  confirmed: string; draft: string; target: DictationTarget; model?: string; language?: string
  languageDetected?: boolean; inserted?: boolean
  capture?: { input: string; output: string; signal: boolean }
}
export type Preferences = {
  theme?: Theme; obs_path?: string; obs_port?: number; model?: string
  dictation_model?: string
  dictation_widget?: boolean
  dictation_copy?: boolean
  audio_input?: string; audio_output?: string
  dictation_signal?: boolean; dictation_delivery?: DictationDelivery
  dictation_hotkey?: string; dictation_hold?: boolean
  dictation_language?: string; dictation_languages?: string[]
  dictation_dictionary?: string
  obs_host?: string; obs_recordings?: string
  locale?: Locale; calendar_zone?: string; calendar_zones?: Record<string, string>; calendar_poll?: boolean
  account_labels?: Record<string, string>; calendar_labels?: Record<string, string>; meeting_files_dir?: string
  calendar_colors?: Record<string, string>
  capture_backend?: 'native' | 'obs'; capture_mode?: CaptureMode
  processing?: { url?: string; username?: string; video?: boolean; days?: number; live?: boolean; archive?: boolean; text_only?: boolean }
  meeting_panel_auto?: boolean
  meeting_live?: boolean
  meeting_panel_protected?: boolean
  call_diarize?: boolean
  detectors?: Record<string, DetectionMode>
  calendar_detectors?: Record<string, DetectionMode>
  calendar_drive?: Record<string, CalendarDrive>
}
export type Task = {
  id: string; job_id: string; kind: 'transcription' | 'summary'; title: string
  started: string; event_key: string | null; batch_id?: string | null
  state: string; stage: string | null; capture_state?: string; diarization_state?: string; diarization_progress?: number
  progress: number; audio_duration?: number | null; audio_processed?: number
  error: string | null; result: string | null; result_available: boolean; action: string
}
export type MediaInspection = {
  path: string; name: string; started?: string; ended?: string; duration?: number | null
  dated?: boolean; error?: string
}
export type BatchResult = {
  batch_id: string
  results: ({ path: string; id?: string; state?: string; existing?: boolean; error?: string })[]
}
export type Snapshot = {
  version: number
  default_model: string
  jobs: Job[]
  tasks?: Task[]
  events: Meeting[]
  event_tags?: Record<string, string[]>
  recording_tags?: Record<string, string[]>
  tag_catalog?: string[]
  tag_colors?: Record<string, TagColor>
  summaries?: Record<string, MeetingSummary>
  calendars: WorkCalendar[]
  accounts: Account[]
  calendar_accounts?: Account[]
  calendar_plugins?: CalendarConnector[]
  destinations: Destination[]
  calls?: DetectedCall[]
  chrome_connected?: boolean
  extension_path?: string
  models: Model[]
  model_importing?: boolean
  model_catalog_refreshing?: boolean
  people?: Person[]
  obs: {
    connected: boolean; recording: boolean; started: string; origin: string
    binary: string; problem: string
    paused?: boolean; elapsed?: number
  }
  settings: Preferences
  dictation_trace?: boolean
  meeting_widget_available?: boolean
  recording?: {
    active: boolean; started: string; backend: 'native' | 'obs'; id?: string
    mode?: CaptureMode; loopback?: boolean; call?: string; client?: string
    paused?: boolean; elapsed?: number
    panel?: MeetingPanel
    live?: LiveMeetingText
    metadata?: Record<string, unknown>
  }
  syncing: boolean
  oauthRedirect?: string
  authFailed?: boolean
  google_authorizing?: boolean
  google_oauth_path?: string | null
  paths: { recordings: string; outputs: string; models: string }
  export_progress: Record<string, { id: string; destination: string; progress: number }>
}
export type Segment = {
  start: number; end: number; text: string; speaker: string; speaker_id?: string; timecode: string
  assigned_speaker_id?: string; speaker_unnamed?: boolean
  person_id?: string
}
export type AttendeeContact = { name: string; email: string }
export type Person = { id: string; version?: number; name: string; emails?: string[]; is_self?: boolean }
export type PersonRecording = {
  id: string; title: string; started: string; meeting?: string | null
  examples: { start: number; end: number; excluded?: boolean; prepared?: boolean; quality?: number | null }[]
}
export type PersonDetails = Person & { recordings: PersonRecording[] }
export type SpeakerProfileMatch = { id: string; name: string; reference?: { job_id: string; start: number; end: number } | null }
export type Transcript = {
  job: Job; audio: boolean; source_available: boolean; removable_video: boolean
  duration: number | null; segments: Segment[]
  speaker_suggestions?: Record<string, string>
  speaker_profiles?: Record<string, SpeakerProfileMatch>
  speaker_examples?: Record<string, { start: number; end: number }>
  merged_parts?: { id: string; title: string; start: number }[]
  recognizing?: boolean
  attendee_contacts?: AttendeeContact[]
  meeting_panel?: MeetingPanel
  exports: { kind: MediaKind; path?: string; url?: string; destination: string; name?: string
    stale?: boolean; pending?: boolean; error?: string; verified?: boolean }[]
}
export type StudioEvent = {
  event: string
  data: { id?: string; message?: string; review?: boolean
  summarize?: boolean; url?: string; path?: string
    stage?: string; model?: string; errorType?: string; theme?: Theme; state?: DetectedCall['state']
    recording?: boolean }
}

export type DiagnosticEntry = {
  time: string
  source: 'ui' | 'system'
  level: 'info' | 'error'
  event: string
  details: Record<string, string | number | boolean | undefined>
}

export type WorkspaceApi = Pick<Desktop, 'call' | 'openLink' | 'onEvent'>
export interface Desktop {
  call<T = void>(method: string, args?: Record<string, unknown>): Promise<T>
  choose(kind: FileKind): Promise<string | null>
  chooseMany(kind: FileKind): Promise<string[]>
  openLink(url: string): Promise<void>
  openMeetingFile(id: string): Promise<void>
  removeTranscript(id: string): Promise<void>
  deleteTask(id: string): Promise<void>
  reveal(id: string, kind: 'source' | 'result' | 'summary'): Promise<void>
  mcp(): Promise<string>
  extension(action?: 'open' | 'folder' | 'setup'): Promise<void>
  showMain(): Promise<void>
  logUi(action: string, control: string): void
  logs(): Promise<DiagnosticEntry[]>
  captureChunk(bytes: Uint8Array): Promise<void>
  captureLive(track: LiveTrack, pcm: Float32Array, offset: number): Promise<void>
  captureEnded(reason: 'recorder' | 'write' | 'screen' | 'microphone' | 'loopback', continuing?: boolean): void
  pcmProbe(start: boolean): Promise<void>
  dictation(command: DictationCommand, value?: Float32Array | string | boolean): Promise<DictationUpdate | undefined>
  meetingWidget<T = void>(command: MeetingWidgetCommand): Promise<T>
  onEvent(callback: (event: StudioEvent) => void): () => void
}

declare global {
  interface Window { studio?: Desktop }
}
