// Talks to the local Threadline backend. The access token arrives in the URL fragment (#t=...), which the
// browser never sends to a server; it is read once, kept in memory only and then removed from the address bar.

export type MediaKind = 'image' | 'video' | 'audio' | 'document' | 'missing';
export interface Attachment { id: number; name: string; mime: string; size: number | null; blob_sha256: string | null; kind?: MediaKind; copies?: number; transcript?: string | null; transcript_status?: '' | 'checked' | 'corrected' | null }
/** An attachment in the media gallery, with the message it came with. */
export interface MediaItem extends Attachment { message_id: number; ts: number; direction: 'in' | 'out' | 'system'; sender: string; platform: string; conversation: string }
export interface MediaPage { items: MediaItem[]; next_before: string | null; counts: Record<MediaKind, number> }
/** ts is null when the export gives no time (Messenger); actor '' = counted by the export without a name. */
export interface Reaction { emoji: string; actor: string; ts: number | null }
export interface Message {
  id: number; conversation_id: number; person_id: number | null; ts: number; direction: 'in' | 'out' | 'system';
  kind: string; body: string; sender: string; conversation: string; platform: string; subject?: string | null; attachments: Attachment[];
  reactions: Reaction[];
  notes?: number;
  marked?: boolean;
}
export interface MarkedMessage {
  message_id: number; marked_at: number; ts: number | null; sender: string; snippet: string; platform: string; conversation: string;
  person_id: number | null; person: string; direction: string;
}
export interface Provenance { source_kind: string; source_path: string; source_sha256: string | null; file_path: string; record_id: string; raw_ts: string; raw_tz: string; file_sha256: string }
export interface Address { name: string; addr: string }
export interface EmailMeta { subject: string; message_id: string; in_reply_to: string; labels: string; to: Address[]; cc: Address[] }
export interface MessageDetail extends Message { provenance: Provenance; email?: EmailMeta | null }
export interface Contact { id: number; platform: string; identifier: string; display_name: string; messages: number }
export interface Identifier { id: number | null; kind: 'phone' | 'email' | 'username'; value: string; raw: string; origin: string; names: string[] }
export interface PersonDetail extends Person { contacts: Contact[]; identifiers: Identifier[] }
export type SuggestionKind = 'strong' | 'same' | 'similar' | 'part';
export interface Suggestion { a: Person; b: Person; strength: 'strong' | 'weak'; kind: SuggestionKind; reasons: string[] }
export interface Operation { id: number; kind: 'merge' | 'split' | 'rename' | 'owner' | 'move' | 'identifier'; ts: number; actor: string; note: string; summary: string; undone: boolean; undoable: boolean }
export interface OperationDone { operation_id: number; person_id: number }
export interface Person { id: number; name: string; is_owner: boolean; messages: number; first_ts: number | null; last_ts: number | null }
export interface Status { case_key?: string; schema_version: number; sources: number; persons: number; messages: number; audit_entries: number; owner_recognized: boolean; media_key?: string; native_picker?: boolean }
export interface OwnerCandidate { person_id: number; name: string; score: number; reasons: string[]; is_owner: boolean }
export interface OwnerState { owners: { id: number; name: string }[]; candidates: OwnerCandidate[] }
export interface SourceCheck {
  source_id: number; kind: string; path: string; status: 'ok' | 'changed' | 'missing' | 'partial'; method: 'file' | 'files-in-folder';
  recorded: string; current: string; checked_files: number; changed_files: string[]; missing_files: string[]; seconds: number; checked_at: number;
}
export interface Source { id: number; kind: string; path: string; sha256: string | null; imported_at: number; note: string; last_check?: SourceCheck | null }
export interface TimelinePage { items: Message[]; next_before: string | null; next_after?: string | null }
export interface TimelineFacets { total: number; platforms: Record<string, number>; first_ts: number | null; last_ts: number | null }
export interface SearchPage { items: Message[]; has_more: boolean }
export interface Conversation { id: number; title: string; platform: string }
export interface SearchFacets { kinds: string[]; conversations: Conversation[] }
export interface AuditVerify { ok: boolean; entries: number; error: string; bad_entry?: number | null; last_hash?: string; sha256?: string; size?: number }
export interface ImportResult { importer: string; duplicate: boolean; conversations: number; messages: number; messages_skipped: number; attachments_stored: number; attachments_missing: number; attachments_omitted: number; contacts: number; reactions?: number; attachments_added?: number }
export interface ImportProgress { conversations?: number; total?: number | null; messages?: number; skipped?: number; attachments?: number; current?: string }
export interface ImportPerson { id: number; name: string; messages: number; is_owner: boolean }
export interface ImportJob {
  id: string; status: 'running' | 'done' | 'error' | 'password_required'; paths: string[]; error: string; result: ImportResult | null;
  stage?: '' | 'hash' | 'backup' | 'read' | 'store' | 'finish'; progress?: ImportProgress; backup_path?: string;
  persons?: ImportPerson[]; persons_total?: number;
}
/** What the chosen evidence is, before importing. */
export interface ImportInspect { importer: string | null; files: number; size: number; requires_password: boolean; previously_imported: boolean; error: string }
export interface BrowseEntry { name: string; path: string; is_dir: boolean }
export interface BrowseListing { path: string; parent: string | null; entries: BrowseEntry[] }

export function takeToken(hash: string): string {
  return hash.match(/(?:^#|&)t=([A-Za-z0-9_-]+)/)?.[1] ?? '';
}

let token = '';
if (typeof location !== 'undefined') {
  token = takeToken(location.hash);
  if (token) history.replaceState(null, '', location.pathname + location.search);
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export type QueryValue = string | number | boolean | undefined | readonly string[];

export async function apiGet<T>(path: string, params: Record<string, QueryValue> = {}, signal?: AbortSignal): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (Array.isArray(value)) for (const item of value) query.append(key, item);   // repeated: ?platform=a&platform=b
    else if (value !== undefined) query.set(key, String(value));
  }
  const suffix = query.size ? `?${query}` : '';
  const response = await fetch(`/api/v1${path}${suffix}`, { headers: { Authorization: `Bearer ${token}` }, signal });
  if (!response.ok) throw new ApiError(response.status, response.status === 401 ? 'Hiányzó vagy érvénytelen hozzáférési kulcs. Nyisd meg újra a programot.' : `Hiba (${response.status})`);
  return response.json() as Promise<T>;
}

/** Attachments are fetched with the token header and shown through a blob: URL (allowed by the CSP). */
export async function fetchAttachmentBlob(sha256: string): Promise<Blob> {
  const response = await fetch(`/api/v1/attachments/${sha256}`, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) throw new ApiError(response.status, 'A melléklet nem tölthető be.');
  return response.blob();
}

/** <img>/<video>/<audio> cannot send the token header: they load through a URL carrying the media key, which the
 *  server derives from the token and accepts for attachments only (GET). Video then streams with Range requests. */
let mediaKey = '';
let mediaKeyRequest: Promise<string> | null = null;
export function loadMediaKey(): Promise<string> {
  mediaKeyRequest ??= apiGet<Status>('/status').then((s) => (mediaKey = s.media_key ?? ''));
  return mediaKeyRequest;
}
export const attachmentUrl = (sha256: string): string | null =>
  mediaKey ? `/api/v1/attachments/${sha256}?k=${encodeURIComponent(mediaKey)}` : null;

export const hasToken = (): boolean => token.length > 0;

export interface Report {
  file: string; sha256: string; size: number; created_at: number; person_id: number | null; person: string; messages: number;
  from_ts: number | null; to_ts: number | null; exists: boolean;
  pdf?: { file: string; sha256: string; size: number; created_at: number; exists: boolean } | null;
  filters: { composite?: boolean; platforms?: string[]; direction?: string | null; attachments_only?: boolean; marked_only?: boolean; keyword_list?: { id: number; name: string; term: string | null } };
}
export interface ReportVerify { file: string; ok: boolean; logged_sha256: string; current_sha256: string }

/** Saves a report through a blob: URL: the file is fetched with the token header and never opened inside the app. */
export async function downloadReport(name: string): Promise<void> {
  const response = await fetch(`/api/v1/reports/${encodeURIComponent(name)}`, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) throw new ApiError(response.status, 'A jelentés nem tölthető le.');
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Downloads a file the API serves as an attachment; the name comes from Content-Disposition. */
export async function downloadFile(path: string, fallbackName: string): Promise<string> {
  const response = await fetch(`/api/v1${path}`, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) throw new ApiError(response.status, 'A fájl nem tölthető le.');
  const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}

export async function apiPost<T>(path: string, body: unknown = {}): Promise<T> {
  return apiSend<T>('POST', path, body);
}

/** A write with another method (PUT, PATCH, DELETE); same answers and errors as apiPost. */
export async function apiSend<T>(method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', path: string, body: unknown = undefined): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? (method === 'POST' ? '{}' : undefined) : JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({} as { detail?: unknown }));
    throw new ApiError(response.status, typeof detail.detail === 'string' ? detail.detail : `Hiba (${response.status})`);
  }
  // Some actions answer "204 No Content" (dismissing a suggestion, deleting a note, …): there is no JSON to read.
  const text = response.status === 204 ? '' : await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}
