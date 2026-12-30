from __future__ import annotations

from pydantic import BaseModel, Field


class Status(BaseModel):
    case_key: str = ""               # a stable id of this case (hash of its path): the UI keeps tabs and drafts per case
    schema_version: int
    sources: int
    persons: int
    messages: int
    audit_entries: int
    owner_recognized: bool = False
    media_key: str = ""
    native_picker: bool = False      # the desktop window can open the system's file/folder picker (POST /pick)              # opens attachments only, for <img>/<video>/<audio> URLs (see security.py)


class PersonOut(BaseModel):
    id: int
    name: str
    is_owner: bool
    messages: int
    first_ts: int | None
    last_ts: int | None


class AttachmentOut(BaseModel):
    id: int
    name: str
    mime: str
    size: int | None
    blob_sha256: str | None
    kind: str = ""                   # image / video / audio / document / missing: how the app shows it
    copies: int = 0                  # how many attachments have this content (filled in the message details only)
    transcript: str | None = None    # what was said in a recording, when it was transcribed (None: not transcribed)
    transcript_status: str | None = None   # '' machine, 'checked', 'corrected' (see core/textreview.py)


class ReactionOut(BaseModel):
    emoji: str
    actor: str                # '' = counted by the export without a name
    ts: int | None            # None: the export gives no time (Messenger)


class ReportIn(BaseModel):
    person_id: int | None = None  # None: the marked messages of the whole case (marked_only must be set)
    person_ids: list[int] = Field([], max_length=6)   # several people: their shared timeline
    from_ts: int | None = None    # UTC ms, inclusive
    to_ts: int | None = None      # UTC ms, exclusive
    platforms: list[str] = []     # the timeline filter bar's settings; empty = every channel
    direction: str | None = Field(None, pattern="^(in|out|system)$")
    attachments_only: bool = False
    marked_only: bool = False     # only the messages the investigator marked
    keyword_list_id: int | None = None   # only the hits of this keyword list (highlighted)
    keyword_term: str | None = None      # ... of this one term of it
    embed_media: bool = True
    include_notes: bool = True    # investigator notes, marked as notes and not evidence


class ReportOut(BaseModel):
    file: str
    sha256: str
    size: int
    created_at: int
    person_id: int | None
    person: str
    messages: int
    from_ts: int | None = None
    to_ts: int | None = None
    exists: bool = True
    filters: dict = {}
    pdf: dict | None = None       # the PDF made of it: {file, sha256, size, created_at, exists}


class MarkIn(BaseModel):
    message_ids: list[int] = Field(..., min_length=1, max_length=5000)
    marked: bool = True


class MarkResult(BaseModel):
    changed: list[int]
    total: int                       # marked messages in the case afterwards


class MarkedOut(BaseModel):
    message_id: int
    marked_at: int
    ts: int | None
    sender: str
    snippet: str
    platform: str
    conversation: str
    person_id: int | None
    person: str
    direction: str


class KeywordListIn(BaseModel):
    name: str = Field(..., max_length=200)
    terms: str = Field(..., max_length=40000)   # one term per line


class KeywordListOut(BaseModel):
    id: int
    name: str
    terms: str
    created_at: int
    updated_at: int
    term_count: int


class KeywordTermOut(BaseModel):
    term: str
    count: int
    error: str = ""


class KeywordPersonOut(BaseModel):
    person_id: int | None
    person: str
    count: int


class KeywordHitOut(BaseModel):
    message_id: int
    ts: int
    direction: str
    sender: str
    body: str
    platform: str
    conversation: str
    person_id: int | None
    person: str
    terms: list[str]
    found_in: list[str] = []          # 'message', 'image' (text on an attached image), 'audio' (voice message transcript)
    attachment_text: str = ""
    attachment_review: str = ""
    marked: bool = False


class KeywordHitsOut(BaseModel):
    messages: int
    filtered: int
    terms: list[KeywordTermOut]
    persons: list[KeywordPersonOut]
    items: list[KeywordHitOut]
    ids: list[int]
    truncated_ids: bool = False


class OccurrenceOut(BaseModel):
    attachment_id: int
    message_id: int
    ts: int
    direction: str
    sender: str
    conversation: str
    platform: str
    is_group: bool
    person_id: int | None
    person: str
    name: str


class DuplicateGroupOut(BaseModel):
    sha256: str
    name: str
    mime: str
    size: int | None
    kind: str
    count: int
    conversations: int
    persons: int
    first: OccurrenceOut
    names: list[str]


class DuplicatePageOut(BaseModel):
    total: int
    counts: dict[str, int]
    items: list[DuplicateGroupOut]


class CallOut(BaseModel):
    message_id: int
    ts: int
    platform: str
    conversation: str
    is_group: bool
    person_id: int | None
    person: str
    caller: str
    outgoing: bool | None
    status: str
    duration_s: int | None


class CallTotalsOut(BaseModel):
    calls: int
    outgoing: int
    incoming: int
    answered: int
    missed: int
    unknown: int
    duration_s: int
    first_ts: int | None
    last_ts: int | None


class PersonCallsOut(CallTotalsOut):
    person_id: int | None
    person: str


class CallPageOut(BaseModel):
    totals: CallTotalsOut
    persons: list[PersonCallsOut]
    months: list[dict]
    filtered: int
    items: list[CallOut]


class CaseOpenIn(BaseModel):
    create: bool = False
    path: str = Field("", max_length=1000)      # an existing case folder (create=False)
    parent: str = Field("", max_length=1000)    # where to make the new one (create=True)
    name: str = Field("", max_length=200)
    # the new case's description (create=True)
    title: str = Field("", max_length=200)
    reference: str = Field("", max_length=200)
    description: str = Field("", max_length=4000)
    author_name: str = Field("", max_length=200)
    author_role: str = Field("", max_length=40)


class CaseMetaIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    reference: str | None = Field(None, max_length=200)
    status: str | None = Field(None, max_length=40)
    description: str | None = Field(None, max_length=4000)
    author_name: str | None = Field(None, max_length=200)
    author_role: str | None = Field(None, max_length=40)


class CaseForgetIn(BaseModel):
    path: str = Field(..., max_length=1000)


class HandoverIn(BaseModel):
    reports: list[str] = Field([], max_length=200)
    exports: list[str] = Field([], max_length=200)
    include_audit: bool = True
    giver: str = Field("", max_length=200)
    receiver: str = Field("", max_length=200)
    reference: str = Field("", max_length=200)
    note: str = Field("", max_length=4000)


class ReportVerifyOut(BaseModel):
    file: str
    ok: bool
    logged_sha256: str
    current_sha256: str


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)
    message_id: int | None = None
    person_id: int | None = None


class NoteEditIn(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)


class NoteLinkOut(BaseModel):
    message_id: int
    exists: bool = True
    ts: int | None = None
    sender: str = ""
    snippet: str = ""
    platform: str = ""
    conversation: str = ""
    person_id: int | None = None
    person: str = ""


class NoteOut(BaseModel):
    id: int
    message_id: int | None
    person_id: int | None
    body: str
    created_at: int
    updated_at: int
    revisions: int
    person: str
    message_ts: int | None
    message_sender: str
    message_snippet: str
    platform: str
    about_person_id: int | None
    links: list[NoteLinkOut] = []
    relation: str = ""


class NoteRevisionOut(BaseModel):
    revision: int
    action: str
    body: str
    ts: int
    sha256: str


class MonthCountOut(BaseModel):
    month: str                       # YYYY-MM, Budapest time
    counts: dict[str, int]           # per platform


class GapOut(BaseModel):
    days: float
    from_ts: int
    to_ts: int


class TimelineStatsOut(BaseModel):
    total: int
    directions: dict[str, int]
    platforms: dict[str, int]
    months: list[MonthCountOut]
    heatmap: list[list[int]]         # [weekday, Monday first][hour]
    first_ts: int | None
    last_ts: int | None
    active_days: int
    span_days: int
    longest_gap: GapOut | None
    reply_in: float | None           # median minutes
    reply_out: float | None
    replies_in: int
    replies_out: int


class ThreadItemOut(BaseModel):
    header_id: str               # Message-ID; "#<id>" for a mail without one
    depth: int
    message_id: int | None       # None: the headers name this mail, but the case does not hold it
    ts: int | None
    sender: str
    from_addr: str
    direction: str
    subject: str
    snippet: str
    attachments: int
    person_id: int | None
    earlier_than_parent: bool    # dated before the mail it answers


class EmailThreadOut(BaseModel):
    items: list[ThreadItemOut]
    messages: int
    missing: int
    truncated: bool


class OriginalHtmlOut(BaseModel):
    html: str                 # shown only in <iframe sandbox srcdoc>; starts with its own Content-Security-Policy
    inline_images: int
    missing_inline: int
    remote_blocked: int


class MessageOut(BaseModel):
    id: int
    conversation_id: int
    person_id: int | None
    ts: int
    direction: str
    kind: str
    body: str
    sender: str
    conversation: str
    platform: str
    subject: str | None = None
    attachments: list[AttachmentOut]
    reactions: list[ReactionOut] = []
    notes: int = 0                   # live investigator notes on this message
    marked: bool = False             # the investigator marked it as relevant


class MediaItemOut(AttachmentOut):
    message_id: int
    ts: int
    direction: str
    sender: str
    platform: str
    conversation: str


class MediaPage(BaseModel):
    items: list[MediaItemOut]
    next_before: str | None          # "<ts>,<attachment id>" cursor for the next older page
    counts: dict[str, int]           # per kind, under the same filters


class TimelinePage(BaseModel):
    items: list[MessageOut]
    next_before: str | None  # "<ts>,<id>" cursor for the next older page
    next_after: str | None = None   # "<ts>,<id>" cursor for the next newer page (only when paging forward with `after`)


class TimelineFacets(BaseModel):
    total: int                      # messages matching every filter except the channel filter
    platforms: dict[str, int]       # per channel, under the same filters
    first_ts: int | None
    last_ts: int | None


class SearchPage(BaseModel):
    items: list[MessageOut]
    has_more: bool


class ConversationOut(BaseModel):
    id: int
    title: str
    platform: str


class SearchFacets(BaseModel):
    kinds: list[str]
    conversations: list[ConversationOut]


class SourceOut(BaseModel):
    id: int
    kind: str
    path: str
    sha256: str | None
    imported_at: int
    note: str
    last_check: dict | None = None   # the latest re-check (source.verify), as logged


class AuditVerify(BaseModel):
    ok: bool
    entries: int
    error: str
    bad_entry: int | None = None
    last_hash: str = ""
    sha256: str = ""
    size: int = 0


class ProvenanceOut(BaseModel):
    source_kind: str
    source_path: str
    source_sha256: str | None
    file_path: str
    record_id: str
    raw_ts: str
    raw_tz: str
    file_sha256: str


class AddressOut(BaseModel):
    name: str
    addr: str


class EmailMetaOut(BaseModel):
    subject: str
    message_id: str
    in_reply_to: str
    labels: str
    to: list[AddressOut]
    cc: list[AddressOut]


class MessageDetail(MessageOut):
    provenance: ProvenanceOut
    email: EmailMetaOut | None = None


class ContactOut(BaseModel):
    id: int
    platform: str
    identifier: str
    display_name: str
    messages: int


class IdentifierOut(BaseModel):
    id: int | None            # None: it comes from an imported account and cannot be edited here
    kind: str
    value: str
    raw: str
    origin: str               # a platform name, "<platform> névjegyzék", or "manual"
    names: list[str] = []     # what the owner's address book calls this phone number


class PersonDetail(PersonOut):
    contacts: list[ContactOut]
    identifiers: list[IdentifierOut] = []


class OperationOut(BaseModel):
    id: int
    kind: str
    ts: int
    actor: str
    note: str
    summary: str
    undone: bool
    undoable: bool


class MergeIn(BaseModel):
    keep_id: int
    drop_id: int
    note: str = ""


class SplitIn(BaseModel):
    contact_ids: list[int]
    new_name: str
    note: str = ""


class RenameIn(BaseModel):
    name: str


class OperationDone(BaseModel):
    operation_id: int
    person_id: int


class OwnerPerson(BaseModel):
    id: int
    name: str


class CandidateOut(BaseModel):
    person_id: int
    name: str
    score: float
    reasons: list[str]
    is_owner: bool


class OwnerState(BaseModel):
    owners: list[OwnerPerson]
    candidates: list[CandidateOut]


class OwnerIn(BaseModel):
    person_ids: list[int]
    note: str = ""


class IdentifierIn(BaseModel):
    kind: str
    value: str
    note: str = ""


class MoveIn(BaseModel):
    contact_ids: list[int]
    to_person_id: int
    note: str = ""


class SuggestionOut(BaseModel):
    a: PersonOut
    b: PersonOut
    strength: str
    kind: str = "part"                  # strong | same | similar | part
    reasons: list[str]


class DismissIn(BaseModel):
    a: int
    b: int


class DismissManyIn(BaseModel):
    pairs: list[DismissIn] = Field(..., min_length=1, max_length=200)


class ImportIn(BaseModel):
    paths: list[str]
    owner_names: list[str] = []
    timezone: str = "Europe/Budapest"
    password: str | None = None
    backup: bool = True              # copy the case's database and audit log first (skipped for evidence already imported)


class InspectIn(BaseModel):
    paths: list[str]
    password: str | None = None


class InspectOut(BaseModel):
    """What the program sees in the chosen evidence, before anything is written."""
    importer: str | None             # the importer that recognises it, None: none does
    files: int                       # files inside (archives counted by their members)
    size: int                        # bytes on disk
    requires_password: bool = False
    previously_imported: bool = False   # a source with the same path is already in the case (the hash decides at import)
    error: str = ""


class PickIn(BaseModel):
    mode: str = Field("files", pattern="^(files|folder)$")


class PickOut(BaseModel):
    paths: list[str]


class ImportPersonOut(BaseModel):
    id: int
    name: str
    messages: int
    is_owner: bool = False


class ImportResultOut(BaseModel):
    importer: str
    duplicate: bool
    conversations: int
    messages: int
    messages_skipped: int
    attachments_stored: int
    attachments_missing: int
    attachments_omitted: int
    contacts: int
    reactions: int = 0
    attachments_added: int = 0


class ImportJobOut(BaseModel):
    id: str
    status: str                  # "running" | "done" | "error" | "password_required"
    paths: list[str] = []
    error: str = ""
    result: ImportResultOut | None = None
    stage: str = ""                  # hash / backup / read / store / finish
    progress: dict = {}              # the importer's running counts (see core.ingest.ingest)
    backup_path: str = ""
    persons: list[ImportPersonOut] = []   # who the imported messages are with, most messages first
    persons_total: int = 0


class BrowseEntry(BaseModel):
    name: str
    path: str
    is_dir: bool


class BrowseOut(BaseModel):
    path: str
    parent: str | None          # None: nothing higher to go to (a filesystem root on a platform with one root)
    entries: list[BrowseEntry]


class ExportIn(BaseModel):
    """What to export (the same filters as the view it comes from) and as what."""
    kind: str = Field(..., pattern="^(timeline|search|marks|keyword|calls|entities|images|chronology)$")
    format: str = Field("xlsx", pattern="^(csv|xlsx)$")
    # timeline / calls
    person_id: int | None = None
    person_ids: list[int] = Field([], max_length=6)
    platforms: list[str] = []
    direction: str | None = Field(None, pattern="^(in|out|system)$")
    attachments_only: bool = False
    marked_only: bool = False
    from_ts: int | None = None
    to_ts: int | None = None
    # search
    q: str | None = Field(None, max_length=200)
    conversation_id: int | None = None
    platform: str | None = None
    message_kind: str | None = Field(None, max_length=50)
    has_attachment: bool | None = None
    attachment_name: str | None = Field(None, max_length=200)
    attachment_mime: str | None = Field(None, max_length=100)
    in_images: bool = False
    in_audio: bool = False
    # keyword hits
    keyword_list_id: int | None = None
    term: str | None = None
    # calls
    call_direction: str | None = Field(None, pattern="^(in|out)$")
    status: str | None = Field(None, pattern="^(answered|missed|unknown)$")
    # extracted data / image metadata
    entity_kind: str | None = None
    currency: str | None = None
    flag: str | None = Field(None, pattern="^(gps|later|old|edited)$")
    search: str = Field("", max_length=200)      # the text filter of those two views


class ExportOut(BaseModel):
    file: str
    sha256: str
    size: int
    rows: int
    created_at: int
    kind: str = ""
    title: str = ""
    format: str = ""
    filters: dict = {}
    exists: bool = True


class ChronologyEventIn(BaseModel):
    ts: int
    end_ts: int | None = None
    precision: str = Field("time", pattern="^(time|day|month|approx)$")
    title: str = Field(..., max_length=200)
    body: str = Field("", max_length=10_000)
    category: str = Field("", max_length=60)
    message_ids: list[int] = Field([], max_length=200)
    person_ids: list[int] = Field([], max_length=50)


class ChronologyReportIn(BaseModel):
    person_id: int | None = None
    category: str | None = None
    event_ids: list[int] | None = None


class TextReviewIn(BaseModel):
    action: str = Field(..., pattern="^(check|correct|revert)$")
    text: str | None = Field(None, max_length=20000)


class LayoutPartsIn(BaseModel):
    left: str = Field("", max_length=200)
    center: str = Field("", max_length=200)
    right: str = Field("", max_length=200)


class ReportLayoutIn(BaseModel):
    organization: str = Field("", max_length=200)
    header: LayoutPartsIn
    footer: LayoutPartsIn


class CaseLayoutIn(BaseModel):
    layout: ReportLayoutIn | None = None   # None: back to the program's own


class DraftIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    sections: list[dict] | None = None


class DraftItemRef(BaseModel):
    kind: str = Field(max_length=20)
    ref: str = Field(max_length=500)
    comment: str = Field("", max_length=200)      # a subheading's text


class DraftItemsIn(BaseModel):
    items: list[DraftItemRef] = Field(max_length=1000)


class DraftItemEditIn(BaseModel):
    comment: str = Field("", max_length=20000)


class DraftOrderIn(BaseModel):
    item_ids: list[int] = Field(max_length=2000)


class DraftGenerateIn(BaseModel):
    embed_media: bool = False


class SourceRemoveIn(BaseModel):
    reason: str = Field(max_length=500)
    confirm: int                      # the source's number typed again: a removal is never a misclick


class SourceRelocateIn(BaseModel):
    path: str = Field(min_length=1, max_length=2000)
