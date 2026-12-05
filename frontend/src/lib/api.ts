import type { ChatSession } from "./chatHistory";
import type {
  ChatRequest,
  ChatResponse,
  DesktopConfigUpdateRequest,
  DesktopStatusResponse,
  DesktopSyncResponse,
  GmailSyncRequest,
  GmailSyncResponse,
  GoogleAuthStartResponse,
  GoogleDisconnectRequest,
  GoogleDisconnectResponse,
  GoogleDriveSyncRequest,
  GoogleDriveSyncResponse,
  GoogleStatusResponse,
  HealthResponse,
  OutlookAuthStartResponse,
  OutlookStatusResponse,
  OutlookSyncResponse,
  PlannerTask,
  PlannerTasksResponse,
  PlannerView,
  SourceMetadata,
  SourcesResponse,
  TaskScope,
  UploadResponse,
  WeatherResponse,
} from "./types";

export const API_BASE_URL =
  (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8010").replace(
    /\/+$/,
    ""
  );

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parseResponse<T>(response: Response): Promise<T> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const detail =
      payload &&
      typeof payload === "object" &&
      "detail" in payload &&
      typeof (payload as { detail?: unknown }).detail === "string"
        ? (payload as { detail: string }).detail
        : `Sunucu hatası (${response.status})`;
    throw new ApiError(detail, response.status);
  }

  return payload as T;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch(`${API_BASE_URL}/api/health`, {
    method: "GET",
    cache: "no-store",
  });
  return parseResponse<HealthResponse>(response);
}

export async function fetchSources(): Promise<SourcesResponse> {
  const response = await fetch(`${API_BASE_URL}/api/sources`, {
    method: "GET",
    cache: "no-store",
  });
  return parseResponse<SourcesResponse>(response);
}

export async function updateSourceCategory(
  contentHash: string,
  category: string
): Promise<{
  content_hash: string;
  category: string;
  updated_chunks: number;
  message: string;
}> {
  const response = await fetch(
    `${API_BASE_URL}/api/sources/${encodeURIComponent(contentHash)}/category`,
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ category }),
    }
  );
  return parseResponse(response);
}

export async function deleteSource(contentHash: string): Promise<{
  content_hash: string;
  deleted_chunks: number;
  message: string;
}> {
  const response = await fetch(
    `${API_BASE_URL}/api/sources/${encodeURIComponent(contentHash)}`,
    {
      method: "DELETE",
    }
  );
  return parseResponse(response);
}

export async function fetchDesktopStatus(): Promise<DesktopStatusResponse> {
  const response = await fetch(`${API_BASE_URL}/api/connectors/desktop/status`, {
    method: "GET",
    cache: "no-store",
  });
  return parseResponse<DesktopStatusResponse>(response);
}

export async function updateDesktopConfig(
  payload: DesktopConfigUpdateRequest
): Promise<DesktopStatusResponse> {
  const response = await fetch(`${API_BASE_URL}/api/connectors/desktop/config`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseResponse<DesktopStatusResponse>(response);
}

export async function syncDesktopFolder(payload?: {
  category?: string;
  redact_pii?: boolean;
}): Promise<DesktopSyncResponse> {
  const response = await fetch(`${API_BASE_URL}/api/connectors/desktop/sync`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  return parseResponse<DesktopSyncResponse>(response);
}

export async function fetchChatSessions(): Promise<ChatSession[]> {
  const response = await fetch(`${API_BASE_URL}/api/chats`, {
    method: "GET",
    cache: "no-store",
  });
  return parseResponse<ChatSession[]>(response);
}

export async function saveChatSessionApi(
  session: ChatSession
): Promise<ChatSession> {
  const response = await fetch(
    `${API_BASE_URL}/api/chats/${encodeURIComponent(session.id)}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(session),
    }
  );
  return parseResponse<ChatSession>(response);
}

export async function renameChatSessionApi(
  sessionId: string,
  title: string
): Promise<ChatSession> {
  const response = await fetch(
    `${API_BASE_URL}/api/chats/${encodeURIComponent(sessionId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    }
  );
  return parseResponse<ChatSession>(response);
}

export async function deleteChatSessionApi(sessionId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}/api/chats/${encodeURIComponent(sessionId)}`,
    {
      method: "DELETE",
    }
  );
  if (!response.ok) {
    throw new ApiError(`Sohbet silinemedi (${response.status})`, response.status);
  }
}

export async function uploadDocument(
  file: File,
  category: string
): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("category", category);

  const response = await fetch(`${API_BASE_URL}/api/upload`, {
    method: "POST",
    body: formData,
  });
  return parseResponse<UploadResponse>(response);
}

export async function uploadLinkedInArchive(
  file: File,
  category: string = "iş"
): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("category", category);

  const response = await fetch(`${API_BASE_URL}/api/connectors/linkedin/upload`, {
    method: "POST",
    body: formData,
  });
  return parseResponse<UploadResponse>(response);
}

export async function sendChatQuery(
  payload: ChatRequest
): Promise<ChatResponse> {
  const response = await fetch(`${API_BASE_URL}/api/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parseResponse<ChatResponse>(response);
}

export interface StreamChatMeta {
  sources: SourceMetadata[];
  retrieved_chunks: number;
  filters_applied: Record<string, string>;
  planner_updated: boolean;
  kind: "rag" | "planner" | "weather";
}

export async function streamChatQuery(
  payload: ChatRequest,
  callbacks: {
    onMeta?: (meta: StreamChatMeta) => void;
    onToken: (token: string) => void;
  }
): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok || !response.body) {
    await parseResponse<ChatResponse>(response);
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    let event: Record<string, unknown>;
    try {
      event = JSON.parse(trimmed) as Record<string, unknown>;
    } catch {
      return;
    }

    if (event.type === "meta") {
      callbacks.onMeta?.({
        sources: (event.sources as SourceMetadata[]) ?? [],
        retrieved_chunks: Number(event.retrieved_chunks ?? 0),
        filters_applied: (event.filters_applied as Record<string, string>) ?? {},
        planner_updated: Boolean(event.planner_updated),
        kind: (event.kind as "rag" | "planner" | "weather") ?? "rag",
      });
    } else if (event.type === "token" && typeof event.content === "string") {
      callbacks.onToken(event.content);
    } else if (event.type === "error") {
      const detail =
        typeof event.detail === "string" ? event.detail : "Yanıt üretilemedi.";
      throw new ApiError(detail, 503);
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let nlIdx = buffer.indexOf("\n");
    while (nlIdx !== -1) {
      const line = buffer.slice(0, nlIdx);
      buffer = buffer.slice(nlIdx + 1);
      processLine(line);
      nlIdx = buffer.indexOf("\n");
    }
  }

  buffer += decoder.decode();
  if (buffer.trim()) {
    processLine(buffer);
  }
}

export async function fetchOutlookStatus(): Promise<OutlookStatusResponse> {
  const response = await fetch(`${API_BASE_URL}/api/connectors/outlook/status`, {
    method: "GET",
    cache: "no-store",
  });
  return parseResponse<OutlookStatusResponse>(response);
}

export async function startOutlookAuth(
  clientId?: string
): Promise<OutlookAuthStartResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/connectors/outlook/auth/start`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        client_id: clientId?.trim() || null,
      }),
    }
  );
  return parseResponse<OutlookAuthStartResponse>(response);
}

export async function syncOutlookEmails(
  limit: number = 25,
  category: string = "iş"
): Promise<OutlookSyncResponse> {
  const response = await fetch(`${API_BASE_URL}/api/connectors/outlook/sync`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ limit, category }),
  });
  return parseResponse<OutlookSyncResponse>(response);
}

export async function fetchGoogleStatus(): Promise<GoogleStatusResponse> {
  const response = await fetch(`${API_BASE_URL}/api/connectors/google/status`, {
    method: "GET",
    cache: "no-store",
  });
  return parseResponse<GoogleStatusResponse>(response);
}

export async function startGoogleAuth(
  includeGmail: boolean = true,
  includeDrive: boolean = true
): Promise<GoogleAuthStartResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/connectors/google/auth/start`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        include_gmail: includeGmail,
        include_drive: includeDrive,
      }),
    }
  );
  return parseResponse<GoogleAuthStartResponse>(response);
}

export async function disconnectGoogle(
  payload: GoogleDisconnectRequest = {}
): Promise<GoogleDisconnectResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/connectors/google/disconnect`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        revoke_remote: payload.revoke_remote ?? true,
        purge_gmail_data: payload.purge_gmail_data ?? false,
        purge_drive_data: payload.purge_drive_data ?? false,
      }),
    }
  );
  return parseResponse<GoogleDisconnectResponse>(response);
}

export async function syncGmailEmails(
  payload: GmailSyncRequest
): Promise<GmailSyncResponse> {
  const response = await fetch(`${API_BASE_URL}/api/connectors/gmail/sync`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
  return parseResponse<GmailSyncResponse>(response);
}

export async function syncGoogleDriveFiles(
  payload: GoogleDriveSyncRequest
): Promise<GoogleDriveSyncResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/connectors/google-drive/sync`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    }
  );
  return parseResponse<GoogleDriveSyncResponse>(response);
}

// ---------------------------------------------------------------------------
// Planlayıcı: yapılacaklar ve hava durumu
// ---------------------------------------------------------------------------

export async function fetchPlannerTasks(
  view: PlannerView
): Promise<PlannerTasksResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/planner/tasks?view=${view}`,
    { method: "GET", cache: "no-store" }
  );
  return parseResponse<PlannerTasksResponse>(response);
}

export async function createPlannerTask(
  title: string,
  scope: TaskScope
): Promise<{ task: PlannerTask; created: boolean; message: string }> {
  const response = await fetch(`${API_BASE_URL}/api/planner/tasks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, scope, parse: true }),
  });
  return parseResponse(response);
}

export async function setPlannerTaskDone(
  id: string,
  done: boolean
): Promise<PlannerTask> {
  const response = await fetch(`${API_BASE_URL}/api/planner/tasks/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ done }),
  });
  return parseResponse<PlannerTask>(response);
}

export async function deletePlannerTask(id: string): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/api/planner/tasks/${id}`, {
    method: "DELETE",
  });
  if (!response.ok) {
    throw new ApiError(`Görev silinemedi (${response.status})`, response.status);
  }
}

export async function fetchWeather(): Promise<WeatherResponse> {
  const response = await fetch(`${API_BASE_URL}/api/planner/weather`, {
    method: "GET",
    cache: "no-store",
  });
  return parseResponse<WeatherResponse>(response);
}

export async function saveWeatherCity(city: string): Promise<{ city: string }> {
  const response = await fetch(`${API_BASE_URL}/api/planner/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ city }),
  });
  return parseResponse<{ city: string }>(response);
}
