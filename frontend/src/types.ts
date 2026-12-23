export type TabKey = "live" | "recordings" | "speakers" | "report";
export type SummaryStatus = "idle" | "queued" | "running" | "completed" | "failed";
export type AgendaItemType = "todo" | "schedule" | "milestone";

export interface ClipJumpTarget {
  recordingId: string;
  startSec?: number;
  endSec?: number;
  quote?: string;
}

export interface HealthStatus {
  status: string;
  asr_model: string;
  asr_device: string;
  speaker_model: string;
  speaker_model_ready: boolean;
  enhancer_mode: string;
}

export interface Settings {
  speaker_match_threshold: number;
  cluster_distance_threshold: number;
  enable_audio_enhancement: boolean;
  llm_base_url: string;
  llm_api_key_set: boolean;
  llm_model: string;
  whisper_language: string;
}

export interface Speaker {
  id: string;
  name: string;
  color: string;
  is_enrolled: boolean;
  is_self: boolean;
  sample_count: number;
  prototype_count?: number;
  match_threshold?: number | null;
  feedback_count?: number;
  sample_audio_path?: string | null;
  segment_count?: number;
  created_at?: string;
  updated_at?: string;
}

export interface Segment {
  id?: string;
  recording_id?: string;
  seq_index: number;
  start_sec: number;
  end_sec: number;
  text: string;
  speaker_id: string;
  speaker_name: string;
  speaker_color: string;
  speaker_is_enrolled?: boolean;
  speaker_is_self?: boolean;
  confidence?: number;
  srt_block?: string;
}

export interface RecordingSummary {
  id: string;
  title: string;
  source_type?: string;
  recorded_date: string;
  duration_sec: number;
  speaker_count?: number;
  segment_count?: number;
  created_at?: string;
  has_summary?: boolean;
  summary_status?: SummaryStatus;
  summary_error?: string | null;
}

export interface AudioCitation {
  seq_index: number;
  start_sec: number;
  end_sec: number;
  speaker_name: string;
  quote: string;
}

export interface SummaryPointItem {
  text: string;
  citations?: AudioCitation[];
}

export interface RecordingActionItem {
  title: string;
  assignee?: string;
  due_hint?: string;
  target_date?: string;
  priority?: "high" | "medium" | "low";
  citations?: AudioCitation[];
}

export interface RecordingScheduleItem {
  title: string;
  time_hint?: string;
  target_date?: string;
  participants?: string;
  citations?: AudioCitation[];
}

export interface RecordingMilestoneItem {
  title: string;
  due_hint?: string;
  target_date?: string;
  owner?: string;
  citations?: AudioCitation[];
}

export interface RecordingSummaryContent {
  overview: string;
  key_points: Array<string | SummaryPointItem>;
  decisions: Array<string | SummaryPointItem>;
  action_items: RecordingActionItem[];
  schedules?: RecordingScheduleItem[];
  milestones?: RecordingMilestoneItem[];
  generator_mode?: string;
  updated_at?: string;
}

export interface RecordingDetail extends RecordingSummary {
  audio_path?: string;
  speakers: Speaker[];
  segments: Segment[];
  srt: string;
  summary?: RecordingSummaryContent | null;
}

export interface CompletedWorkItem {
  content: string;
  source?: string;
}

export interface DiscussionItem {
  topic: string;
  speakers?: string;
  content: string;
}

export interface DailyReport {
  report_date: string;
  summary: string;
  completed_work: CompletedWorkItem[];
  key_discussions: DiscussionItem[];
  markdown: string;
  generator_mode: string;
  updated_at?: string;
}

export interface TodoItem {
  id: string;
  report_date: string;
  title: string;
  assignee: string;
  is_mine: boolean;
  priority: "high" | "medium" | "low";
  due_hint: string;
  status: "pending" | "done";
  recording_id?: string | null;
  source_quote?: string;
  item_type?: AgendaItemType;
  scheduled_time?: string;
  source_recording_title?: string;
  source_start_sec?: number | null;
  source_end_sec?: number | null;
  auto_extracted?: boolean;
}

export interface ReportResponse {
  report_date: string;
  report: DailyReport | null;
  todos: TodoItem[];
  all_items?: TodoItem[];
  recordings: RecordingSummary[];
}

export interface IdentifyTarget {
  speakerId: string;
  currentName: string;
  recordingId?: string;
  isSelf: boolean;
}
