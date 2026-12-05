export type Locale = 'en' | 'ru'
export type CaptureMode = 'screen' | 'microphone'
export type Theme = 'system' | 'light' | 'dark'
export type DictationSize = 'button' | 'medium' | 'large'
export type JobState = 'inbox' | 'queued' | 'running' | 'cancelled' | 'failed' | 'review' | 'ready'
export type MediaKind = 'video' | 'transcript' | 'summary'
export type TagColor = 'gray' | 'pink' | 'lilac' | 'blue' | 'sage' | 'sand'
export type FileKind = 'media' | 'transcript' | 'oauth' | 'obs' | 'agent' | 'directory'
export type SummaryPrompt = { id: string; name: string; body: string; filename?: string; version?: number; builtin?: boolean; problem?: string }
export type PromptVersion = { version: number; name: string; body: string; created_at: string }
export type Harness = 'codex' | 'claude' | 'opencode' | 'pi' | 'omp' | 'grok' | 'agy' | 'devin' | 'custom'
export type SummaryAgent = {
  id: string; name: string; kind: 'cli' | 'api'; adapter?: Harness
  executable?: string; args?: string[]; base_url?: string; has_key?: boolean
  model: string; reasoning: string; detected?: boolean
}
export type SummarySettings = {
  prompts: SummaryPrompt[]; agents: SummaryAgent[]; default_prompt: string; default_agent: string
}
export type MeetingSummary = {
  id: string; status: 'running' | 'ready' | 'failed'; path: string | null; output_path?: string
  agent_id?: string; error?: string; available: boolean; updated_at: string
}
export type Job = {
  id: string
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
  diarization_state?: 'off' | 'queued' | 'running' | 'ready' | 'failed'
  diarization_error?: string | null
  diarization_progress?: number
  summary_requested?: number
  transcript_path?: string | null
  summary_path?: string | null
  video_path?: string | null
  video_url?: string | null
}
export type Meeting = {
  id: string
  account: string
  calendar: string
  calendar_name: string
  color: string
  title: string
  description: string
  attendees: string[]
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
export type Account = {
  id: string; email: string; name: string; full_drive: boolean; needs_sign_in?: boolean
}
export type WorkCalendar = {
  id: string; account: string; name: string; color: string; primary: boolean
  selected?: boolean
  timeZone?: string; last_synced_at?: string; sync_error?: 'network' | 'failed'
}
export type MeetingFile = { name: string; path?: string; url?: string }
export type SuggestedMeetingFile = { name: string; path: string; kind: 'media' | 'transcript' }
export type Destination = {
  id: string; type: 'local' | 'drive'; kind: MediaKind; label: string; folder: string; account?: string
}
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
  audio_input?: string; audio_output?: string
  dictation_signal?: boolean; dictation_delivery?: DictationDelivery
  dictation_hotkey?: string; dictation_hold?: boolean
  dictation_language?: string; dictation_languages?: string[]
  obs_host?: string; obs_recordings?: string
  locale?: Locale; calendar_zone?: string; calendar_zones?: Record<string, string>; calendar_poll?: boolean
  account_labels?: Record<string, string>; calendar_labels?: Record<string, string>; meeting_files_dir?: string
  calendar_colors?: Record<string, string>
  capture_backend?: 'native' | 'obs'; capture_mode?: CaptureMode
  detectors?: Record<string, 'off' | 'observe' | 'auto'>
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
  tag_colors?: Record<string, TagColor>
  summaries?: Record<string, MeetingSummary>
  calendars: WorkCalendar[]
  accounts: Account[]
  destinations: Destination[]
  models: Model[]
  model_importing?: boolean
  model_catalog_refreshing?: boolean
  people?: Person[]
  obs: {
    connected: boolean; recording: boolean; started: string; origin: string
    binary: string; problem: string
  }
  settings: Preferences
  dictation_trace?: boolean
  recording?: {
    active: boolean; started: string; backend: 'native' | 'obs'; id?: string
    metadata?: Record<string, unknown>
  }
  syncing: boolean
  google_authorizing?: boolean
  google_oauth_path?: string | null
  paths: { recordings: string; outputs: string; models: string }
  export_progress: Record<string, { id: string; destination: string; progress: number }>
}
export type Segment = {
  start: number; end: number; text: string; speaker: string; speaker_id?: string; timecode: string
  assigned_speaker_id?: string
  person_id?: string
}
export type AttendeeContact = { name: string; email: string }
export type Person = { id: string; name: string; emails?: string[] }
export type PersonRecording = {
  id: string; title: string; started: string; meeting?: string | null
  examples: { start: number; end: number }[]
}
export type PersonDetails = Person & { recordings: PersonRecording[] }
export type Transcript = {
  job: Job; audio: boolean; source_available: boolean; removable_video: boolean
  duration: number | null; segments: Segment[]
  speaker_suggestions?: Record<string, string>
  attendee_contacts?: AttendeeContact[]
  exports: { kind: MediaKind; path?: string; url?: string; destination: string; name?: string }[]
}
export type StudioEvent = {
  event: string
  data: { id?: string; message?: string; review?: boolean
  summarize?: boolean; url?: string; path?: string
    stage?: string; model?: string; errorType?: string; theme?: Theme }
}

export type DiagnosticEntry = {
  time: string
  source: 'ui' | 'system'
  level: 'info' | 'error'
  event: string
  details: Record<string, string | number | boolean | undefined>
}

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
  extension(): Promise<void>
  showMain(): Promise<void>
  logUi(action: string, control: string): void
  logs(): Promise<DiagnosticEntry[]>
  captureChunk(bytes: Uint8Array): Promise<void>
  captureEnded(): void
  pcmProbe(start: boolean): Promise<void>
  dictation(command: DictationCommand, value?: Float32Array | string | boolean): Promise<DictationUpdate | undefined>
  onEvent(callback: (event: StudioEvent) => void): () => void
}

declare global {
  interface Window { studio?: Desktop }
}
