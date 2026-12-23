export interface OllamaHealthStatus {
  connected: boolean;
  base_url: string;
  available_models: string[];
  llm_model: string;
  llm_model_ready: boolean;
  embedding_model: string;
  embedding_model_ready: boolean;
  error: string | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app: string;
  version: string;
  ollama: OllamaHealthStatus;
  vector_store_ready: boolean;
  indexed_chunks: number;
}

export interface SourceMetadata {
  source_type: string;
  category: string;
  filename: string;
  upload_date: string;
  content_hash: string;
  page: number | null;
  chunk_index: number | null;
  title?: string | null;
  sender?: string | null;
  location?: string | null;
  url?: string | null;
  snippet?: string | null;
}

export type FeedbackRating = "up" | "down";

export interface ChatHistoryItem {
  role: "user" | "assistant";
  content: string;
}

export interface ChatRequest {
  query: string;
  source_type: string | null;
  category: string | null;
  history?: ChatHistoryItem[];
}

export interface ChatResponse {
  answer: string;
  sources: SourceMetadata[];
  retrieved_chunks: number;
  filters_applied: Record<string, string>;
  planner_updated?: boolean;
  kind?: "rag" | "planner" | "weather";
}

export type TaskScope = "day" | "week" | "month";
export type PlannerView = "today" | "week" | "month";
export type EventColor =
  | "indigo"
  | "emerald"
  | "amber"
  | "rose"
  | "sky"
  | "violet";

export interface PlannerTask {
  id: string;
  title: string;
  scope: TaskScope;
  date: string;
  start_time: string | null;
  end_time: string | null;
  all_day: boolean;
  color: EventColor;
  notes: string;
  done: boolean;
  created_at: string;
}

export interface CalendarRangeResponse {
  start: string;
  end: string;
  events: PlannerTask[];
}

export interface PlannerEventCreatePayload {
  title: string;
  date?: string;
  scope?: TaskScope;
  start_time?: string | null;
  end_time?: string | null;
  all_day?: boolean;
  color?: EventColor;
  notes?: string;
  parse?: boolean;
}

export interface PlannerEventUpdatePayload {
  title?: string;
  date?: string;
  scope?: TaskScope;
  start_time?: string | null;
  end_time?: string | null;
  all_day?: boolean;
  color?: EventColor;
  notes?: string;
  done?: boolean;
}

export interface PlannerGroup {
  key: string;
  label: string;
  tasks: PlannerTask[];
}

export interface PlannerTasksResponse {
  view: string;
  label: string;
  groups: PlannerGroup[];
  pending_count: number;
  total_count: number;
}

export interface WeatherCityCandidate {
  name: string;
  admin1: string | null;
  country: string | null;
  latitude: number;
  longitude: number;
}

export interface WeatherHour {
  time: string;
  hour_label: string;
  temperature: number;
  label: string;
  icon: string;
  precipitation_mm: number;
  is_day: boolean;
}

export interface WeatherDay {
  date: string;
  weekday: string;
  short_date: string;
  label: string;
  icon: string;
  temp_max: number;
  temp_min: number;
  rain_chance: number | null;
  precipitation_sum_mm: number | null;
  sunrise: string | null;
  sunset: string | null;
  uv_index_max: number | null;
  wind_max_kmh: number | null;
}

export interface WeatherResponse {
  city: string;
  country: string | null;
  latitude: number | null;
  longitude: number | null;
  timezone: string | null;
  temperature: number;
  feels_like: number | null;
  label: string;
  icon: string;
  is_day: boolean;
  humidity: number | null;
  wind_kmh: number | null;
  wind_direction_deg: number | null;
  wind_direction_label: string | null;
  precipitation_mm: number | null;
  temp_max: number | null;
  temp_min: number | null;
  rain_chance: number | null;
  sunrise: string | null;
  sunset: string | null;
  uv_index_max: number | null;
  hourly: WeatherHour[];
  days: WeatherDay[];
  observed_at: string;
  updated_at: string;
}

export interface UploadResponse {
  status: "indexed" | "duplicate";
  message: string;
  filename: string;
  category: string;
  source_type: string;
  content_hash: string;
  chunks_added: number;
  upload_date: string;
}

export interface SourceSummary {
  source_type: string;
  category: string;
  filename: string;
  upload_date: string;
  content_hash: string;
  chunk_count: number;
}

export interface SourceContentResponse {
  content_hash: string;
  filename: string;
  source_type: string;
  category: string;
  upload_date: string;
  sender: string | null;
  chunk_count: number;
  content: string;
}

export interface SourcesResponse {
  total_sources: number;
  total_chunks: number;
  categories: string[];
  source_types: string[];
  type_counts?: Record<string, number>;
  filtered_total?: number;
  offset?: number;
  has_more?: boolean;
  sources: SourceSummary[];
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: SourceMetadata[];
  retrievedChunks?: number;
  filtersApplied?: Record<string, string>;
  createdAt: string;
  isError?: boolean;
  isStreaming?: boolean;
  /** Kullanıcının beğen/beğenme geri bildirimi */
  feedback?: FeedbackRating;
}

export interface ToastItem {
  id: string;
  variant: "success" | "warning" | "error" | "info";
  title: string;
  description?: string;
}

export const DEFAULT_CATEGORIES = ["genel", "okul", "iş", "kişisel"] as const;
export const ALLOWED_EXTENSIONS = [
  ".pdf",
  ".txt",
  ".md",
  ".docx",
  ".pptx",
  ".xlsx",
  ".csv",
] as const;
export const LINKEDIN_ALLOWED_EXTENSIONS = [".zip", ".csv"] as const;

export interface OutlookStatusResponse {
  connected: boolean;
  auth_in_progress: boolean;
  client_id: string;
  client_id_configured: boolean;
  account_username: string | null;
  account_name: string | null;
  error: string | null;
}

export interface OutlookAuthStartResponse {
  status: "pending" | "already_connected";
  user_code: string | null;
  verification_uri: string | null;
  expires_in: number | null;
  interval: number | null;
  message: string;
  client_id: string;
}

export interface OutlookSyncResponse {
  status: "synced" | "no_new_emails";
  message: string;
  category: string;
  source_type: string;
  fetched_count: number;
  indexed_count: number;
  duplicate_count: number;
  chunks_added: number;
}

export interface GoogleStatusResponse {
  connected: boolean;
  credentials_configured: boolean;
  auth_in_progress: boolean;
  gmail_authorized: boolean;
  drive_authorized: boolean;
  granted_scopes: string[];
  account_email: string | null;
  account_name: string | null;
  token_storage_path: string;
  error: string | null;
}

export interface GoogleAuthStartResponse {
  status: "pending" | "already_connected";
  auth_url: string | null;
  requested_scopes: string[];
  message: string;
}

export interface GoogleDisconnectRequest {
  revoke_remote?: boolean;
  purge_gmail_data?: boolean;
  purge_drive_data?: boolean;
}

export interface GoogleDisconnectResponse {
  status: "disconnected";
  revoked_remote: boolean;
  local_token_deleted: boolean;
  purged_chunks: number;
  message: string;
}

export interface GmailSyncRequest {
  limit: number;
  category: string;
  query?: string | null;
  exclude_promotions: boolean;
  exclude_security_emails: boolean;
  redact_pii: boolean;
}

export interface GmailSyncResponse {
  status: "synced" | "no_new_emails";
  message: string;
  category: string;
  source_type: string;
  fetched_count: number;
  indexed_count: number;
  duplicate_count: number;
  skipped_security_count: number;
  redacted_items_count: number;
  chunks_added: number;
}

export interface DesktopStatusResponse {
  folders: string[];
  existing_folders: string[];
  auto_watch: boolean;
  watcher_running: boolean;
  recursive: boolean;
  category: string;
  redact_pii: boolean;
  supported_extensions: string[];
  last_sync_at: string | null;
  last_indexed_file: string | null;
  last_error: string | null;
}

export interface DesktopConfigUpdateRequest {
  folders?: string[];
  auto_watch?: boolean;
  recursive?: boolean;
  category?: string;
  redact_pii?: boolean;
}

export interface DesktopSyncResponse {
  status: "synced" | "no_new_files";
  message: string;
  category: string;
  source_type: string;
  scanned_count: number;
  indexed_count: number;
  duplicate_count: number;
  skipped_count: number;
  redacted_items_count: number;
  chunks_added: number;
}

export interface GoogleDriveSyncRequest {
  limit: number;
  category: string;
  query?: string | null;
  only_owned: boolean;
  redact_pii: boolean;
}

export interface GoogleDriveSyncResponse {
  status: "synced" | "no_new_files";
  message: string;
  category: string;
  source_type: string;
  fetched_count: number;
  indexed_count: number;
  duplicate_count: number;
  skipped_unsupported_count: number;
  skipped_oversized_count: number;
  redacted_items_count: number;
  chunks_added: number;
}

export interface DesktopStatusResponse {
  folders: string[];
  existing_folders: string[];
  auto_watch: boolean;
  watcher_running: boolean;
  recursive: boolean;
  category: string;
  redact_pii: boolean;
  supported_extensions: string[];
  last_sync_at: string | null;
  last_indexed_file: string | null;
  last_error: string | null;
}

export interface DesktopConfigUpdateRequest {
  folders?: string[];
  auto_watch?: boolean;
  recursive?: boolean;
  category?: string;
  redact_pii?: boolean;
}

export interface DesktopSyncResponse {
  status: "synced" | "no_new_files";
  message: string;
  category: string;
  source_type: string;
  scanned_count: number;
  indexed_count: number;
  duplicate_count: number;
  skipped_count: number;
  redacted_items_count: number;
  chunks_added: number;
}


export type SyncJobSource = "gmail" | "outlook" | "google_drive" | "all";
export type SyncJobStatus = "queued" | "running" | "completed" | "cancelled" | "failed";

export interface SyncJobStartRequest {
  source: SyncJobSource;
  limit?: number | null;
  category?: string | null;
  query?: string | null;
  exclude_promotions?: boolean;
  exclude_security_emails?: boolean;
  only_owned?: boolean;
  redact_pii?: boolean;
}

export interface SyncJobState {
  job_id: string;
  source: SyncJobSource;
  status: SyncJobStatus;
  phase: string;
  message: string;
  total_discovered: number;
  processed: number;
  indexed: number;
  duplicates: number;
  skipped: number;
  redacted: number;
  chunks_added: number;
  current_item: string;
  started_at: string;
  finished_at: string | null;
  error: string | null;
}
