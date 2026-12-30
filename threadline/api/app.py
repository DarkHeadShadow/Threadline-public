from __future__ import annotations

import os
import re
import secrets
import string
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote

import hashlib
import json
import mimetypes
import sqlite3
from collections.abc import Callable, Iterator

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi import Path as Path_
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from ..core.case import Case
from ..core.media import INLINE_TYPES, KINDS, effective_mime, media_key, media_kind
from ..core.identity import (add_identifier, dismiss_suggestion, dismiss_suggestions, group_suggestions, person_identifiers, remove_identifier,
                             shared_conversations, suggestions)
from ..core.backup import backup_case
from ..core.ingest import IngestResult, find_source, ingest
from ..core.owner import apply_owner, candidates, owner_persons
from ..core.people import PersonError, blocked_by, merge_persons, move_accounts, rename_person, split_person, undo_operation
from ..importers.containers import PasswordRequired, WrongPassword
from ..importers.contacts import ContactsImporter
from ..importers.email import EmailImporter
from ..importers.evidence import Evidence
from ..importers.messenger import MessengerImporter
from ..importers.telegram import TelegramImporter
from ..importers.whatsapp import WhatsAppImporter
from .schemas import (
    AddressOut, AttachmentOut, CaseForgetIn, CaseMetaIn, CaseOpenIn, HandoverIn, CallOut, CallPageOut, CallTotalsOut, PersonCallsOut, DuplicateGroupOut, DuplicatePageOut, OccurrenceOut, KeywordHitOut, KeywordHitsOut, KeywordListIn, KeywordListOut, KeywordPersonOut, KeywordTermOut, MarkIn, MarkResult, MarkedOut, MediaItemOut, MediaPage, EmailThreadOut, TimelineStatsOut, NoteIn, NoteEditIn, NoteLinkOut, NoteOut, NoteRevisionOut, ThreadItemOut, OriginalHtmlOut, ReactionOut, ReportIn, ReportOut, ReportVerifyOut, AuditVerify, BrowseEntry, BrowseOut, CandidateOut, ContactOut, DismissIn, DismissManyIn, EmailMetaOut, IdentifierIn,
    IdentifierOut, ImportIn, ImportJobOut, ImportPersonOut, InspectIn, InspectOut, PickIn, PickOut, ImportResultOut, MoveIn,
    ConversationOut, ChronologyEventIn, ChronologyReportIn, ExportIn, ExportOut, OwnerIn, OwnerPerson, OwnerState, SuggestionOut, MergeIn, MessageDetail, MessageOut, OperationDone, OperationOut, PersonDetail,
    PersonOut, ProvenanceOut, RenameIn, SearchFacets, SearchPage, SourceOut, SplitIn, Status, TextReviewIn, TimelineFacets, TimelinePage,
    CaseLayoutIn, DraftGenerateIn, DraftIn, DraftItemEditIn, DraftItemsIn, DraftOrderIn, ReportLayoutIn, SourceRelocateIn, SourceRemoveIn)
from ..core.original_html import SAFE_IMAGE_TYPES, InlineImage
from ..core import report as reports
from ..core import export as exports
from ..core import pdf as pdfs
from ..core import chronology as chrono
from ..core.original_html import prepare as prepare_original
from ..core.threads import email_thread
from ..core.stats import timeline_stats
from ..core.marks import MarkError, list_marks, marked_count, set_marks
from ..core import keywords as kw
from ..core import duplicates as dup
from ..core.calls import call_page
from ..core.overview import audit_export, audit_page, case_overview
from ..core.network import contact_network
from ..core.changes import find_changes
from ..core import backup as backups
from ..core import handover as handovers
from ..core.casemeta import ROLES, STATUSES, CaseMetaError, read_meta, update_meta
from ..core.notes import NoteError, create_note, delete_note, edit_note, list_notes, note_history, resolve_links
from .security import LocalSecurityMiddleware

def _importers(timezone: str) -> list:
    return [WhatsAppImporter(timezone), MessengerImporter(), TelegramImporter(), EmailImporter(timezone), ContactsImporter()]


@dataclass
class ImportJob:
    id: str
    status: str  # "running" | "done" | "error" | "password_required"
    paths: list[str]
    created_at: float
    importer_kind: str = ""
    error: str = ""
    result: IngestResult | None = None
    stage: str = ""
    progress: dict = field(default_factory=dict)
    backup_path: str = ""
    persons: list = field(default_factory=list)
    persons_total: int = 0



# The bundled UI fonts; Windows' registry often does not know these, and a font served as text/plain may be refused.
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")


def _messages(
    db: sqlite3.Connection, where: str, args: list, limit: int, *,
    offset: int = 0, order: str = "m.ts DESC, m.id DESC", extra_join: str = "",
) -> list[MessageOut]:
    rows = db.execute(
        f"""SELECT m.id, m.conversation_id, m.person_id, m.ts, m.direction, m.kind, m.body, m.sender,
                   m.conversation, c.platform, e.subject
            FROM message m JOIN conversation c ON c.id = m.conversation_id
            LEFT JOIN email_meta e ON e.message_id = m.id
            {extra_join}
            {where} ORDER BY {order} LIMIT ? OFFSET ?""", [*args, limit, offset]).fetchall()
    items: list[MessageOut] = []
    for row in rows:
        atts = db.execute(
            """SELECT a.id, a.name, a.mime, a.size, a.blob_sha256, t.text AS transcript, t.review_status AS transcript_status FROM attachment a
               LEFT JOIN audio_text t ON t.blob_sha256 = a.blob_sha256 AND t.error = ''
               WHERE a.message_id = ? ORDER BY a.id""", (row["id"],)).fetchall()
        reactions = db.execute("SELECT emoji, actor, ts FROM reaction WHERE message_id = ? ORDER BY id", (row["id"],)).fetchall()
        notes = db.execute(
            """SELECT COUNT(*) FROM note WHERE deleted_at IS NULL
               AND (message_id = ? OR id IN (SELECT note_id FROM note_link WHERE message_id = ?))""", (row["id"], row["id"])).fetchone()[0]
        marked = db.execute("SELECT 1 FROM message_mark WHERE message_id = ?", (row["id"],)).fetchone() is not None
        items.append(MessageOut(**dict(row), attachments=[_attachment(a) for a in atts],
                                reactions=[ReactionOut(**dict(r)) for r in reactions], notes=notes, marked=marked))
    return items


def _attachment(row: sqlite3.Row) -> AttachmentOut:
    return AttachmentOut(**dict(row), kind=media_kind(row["mime"], row["name"], row["blob_sha256"] is not None))


def _fts_query(q: str) -> str:
    """Turns free text into a safe FTS5 MATCH expression: "quoted phrases" stay together, other words are ANDed
    individually. Every piece is re-quoted, so user input can never be parsed as FTS5 query syntax."""
    pieces = [phrase or word for phrase, word in re.findall(r'"([^"]*)"|(\S+)', q)]
    return " ".join(f'"{p.replace(chr(34), chr(34) * 2)}"' for p in pieces if p)


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def create_app(case: Case, token: str, allowed_hosts: set[str], ui_dir: Path | None = None,
               picker: Callable[[str], list[str]] | None = None, cases=None, warm: bool = False) -> FastAPI:
    app = FastAPI(title="Threadline", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json")
    key = media_key(token)
    app.add_middleware(LocalSecurityMiddleware, token=token, allowed_hosts=allowed_hosts, media_key=key)
    api = APIRouter(prefix="/api/v1")

    def get_db() -> Iterator[sqlite3.Connection]:
        db = case.read_connection()
        try:
            yield db
        finally:
            db.close()

    Db = Depends(get_db)

    def scalar(db: sqlite3.Connection, sql: str) -> int:
        return int(db.execute(sql).fetchone()[0])

    @api.get("/status", response_model=Status)
    def status(db: sqlite3.Connection = Db) -> Status:
        return Status(
            schema_version=scalar(db, "PRAGMA user_version"), sources=scalar(db, "SELECT COUNT(*) FROM source"),
            persons=scalar(db, "SELECT COUNT(*) FROM person"), messages=scalar(db, "SELECT COUNT(*) FROM message"),
            audit_entries=case.audit.verify().entries,
            owner_recognized=scalar(db, "SELECT COUNT(*) FROM person WHERE is_owner = 1 AND merged_into IS NULL") > 0,
            media_key=key, native_picker=picker is not None,
            case_key=hashlib.sha256(str(case.root.resolve()).lower().encode("utf-8")).hexdigest()[:16])

    @api.get("/backups")
    def backup_list() -> list[dict]:
        """The case's backup folders (<case>.mentes-*), read without writing anything into them."""
        return [asdict(b) for b in backups.list_backups(case)]

    @api.post("/backups")
    def backup_now() -> dict:
        made = backups.backup_case(case, "kezi", actor="investigator")
        return {"name": made.path.name, "size": made.size, "schema": made.schema, "messages": made.messages, "db_sha256": made.db_sha256}

    @api.get("/backups/{name}/check")
    def backup_check(name: str) -> dict:
        try:
            return asdict(backups.check_backup(case, name))
        except backups.BackupError as error:
            raise HTTPException(404, str(error)) from error

    @api.post("/backups/{name}/delete")
    def backup_delete(name: str) -> dict:
        try:
            return asdict(backups.delete_backup(case, name))
        except backups.BackupError as error:
            raise HTTPException(409, str(error)) from error

    changes_cache: dict = {}

    @api.get("/changes")
    def changes(silence_days: int = Query(30, ge=7, le=365), min_before: int = Query(50, ge=1, le=10000),
                factor: float = Query(5.0, ge=1.5, le=50), min_surge: int = Query(50, ge=1, le=10000),
                min_messages: int = Query(100, ge=10, le=100000), night_factor: float = Query(4.0, ge=1.5, le=50),
                min_night: int = Query(20, ge=1, le=10000), min_channel: int = Query(20, ge=1, le=100000),
                channel_after_days: int = Query(30, ge=1, le=3650), db: sqlite3.Connection = Db) -> dict:
        """Sudden silences, surges, unusual night activity and channel changes per person (see core/changes.py for the rules).
        Kept per setting until the messages or the people change (moving the thresholds back and forth is then instant)."""
        settings = (silence_days, min_before, factor, min_surge, min_messages, night_factor, min_night, min_channel, channel_after_days)
        key = (settings, *db.execute("""SELECT (SELECT COUNT(*) FROM message), (SELECT MAX(id) FROM message),
                                               (SELECT COUNT(*) FROM person WHERE merged_into IS NOT NULL),
                                               (SELECT COALESCE(SUM(person_id), 0) FROM message)""").fetchone())
        if key not in changes_cache:
            if len(changes_cache) > 20:
                changes_cache.clear()
            changes_cache[key] = asdict(find_changes(db, silence_days=silence_days, min_before=min_before, factor=factor,
                                                     min_surge=min_surge, min_messages=min_messages, night_factor=night_factor,
                                                     min_night=min_night, min_channel=min_channel, channel_after_days=channel_after_days))
        return changes_cache[key]

    entity_cache: dict = {}
    terms_cache: dict = {}

    def _terms_total(db: sqlite3.Connection):
        """The case's word counts (core/terms.py), kept until the messages change."""
        from ..core.terms import case_counts
        key = tuple(db.execute("SELECT (SELECT COUNT(*) FROM message), (SELECT MAX(id) FROM message)").fetchone())
        if terms_cache.get("key") != key:
            terms_cache["total"] = case_counts(db)
            terms_cache["key"] = key
        return terms_cache["total"]

    @api.get("/terms")
    def terms(person_id: int | None = None, conversation_id: int | None = None, db: sqlite3.Connection = Db) -> dict:
        """The words a person writes (or a conversation holds) notably more often than the rest of the case."""
        from dataclasses import asdict as as_dict
        from ..core.terms import characteristic, person_scope, scope_counts
        if (person_id is None) == (conversation_id is None):
            raise HTTPException(400, "person_id vagy conversation_id")
        where, args = person_scope(person_id) if person_id is not None else ("m.conversation_id = ?", [conversation_id])
        count, in_messages = scope_counts(db, where, args)
        return {"tokens": sum(count.values()), "terms": [as_dict(t) for t in characteristic(count, in_messages, _terms_total(db))]}

    @api.get("/terms/emerging")
    def terms_emerging(db: sqlite3.Connection = Db) -> dict:
        """Words that appeared during the case and were taken up by persons who had been writing before (core/terms.py)."""
        from ..core.terms import emerging
        key = tuple(db.execute("SELECT (SELECT COUNT(*) FROM message), (SELECT MAX(id) FROM message), "
                               "(SELECT COUNT(*) FROM person WHERE merged_into IS NOT NULL)").fetchone())
        if terms_cache.get("emerging_key") != key:
            terms_cache["emerging"] = emerging(db)
            terms_cache["emerging_key"] = key
        return terms_cache["emerging"]

    @api.get("/terms/path")
    def terms_path(word: str = Query(min_length=3, max_length=60), db: sqlite3.Connection = Db) -> dict:
        """One word in time: per month and by its main users, and the order it spread in."""
        from ..core.terms import word_path
        if not re.fullmatch(r"[^\W\d_]{3,60}", word.strip()):
            raise HTTPException(422, "Egy szó kell: legalább három betű, szám és jel nélkül.")
        return word_path(db, word)

    @api.get("/terms/users")
    def term_users(word: str = Query(min_length=3, max_length=60), db: sqlite3.Connection = Db) -> list[dict]:
        """Who writes this word, how often, from when to when."""
        from ..core.terms import users
        if not re.fullmatch(r"[^\W\d_]{3,60}", word.strip()):
            raise HTTPException(422, "Egy szó kell: legalább három betű, szám és jel nélkül.")
        return users(db, word)

    def _entities(db: sqlite3.Connection) -> list:
        """The scan result, kept until the messages, the people or their identifiers change."""
        from ..core.entities import scan
        key = db.execute(
            """SELECT (SELECT COUNT(*) FROM message), (SELECT MAX(id) FROM message),
                      (SELECT COUNT(*) FROM person WHERE merged_into IS NOT NULL), (SELECT COUNT(*) FROM person_identifier),
                      (SELECT COUNT(*) FROM contact WHERE person_id IS NOT NULL), (SELECT COALESCE(SUM(person_id), 0) FROM message),
                      (SELECT COUNT(*) || ':' || COALESCE(MAX(created_at), 0) FROM image_text),
                      (SELECT COUNT(*) || ':' || COALESCE(MAX(created_at), 0) FROM audio_text)""").fetchone()
        if entity_cache.get("key") != tuple(key):
            entity_cache["items"] = scan(db)
            entity_cache["key"] = tuple(key)
        return entity_cache["items"]

    def _filter_entities(found: list, q: str, person_id: int | None) -> list:
        if person_id is not None:
            found = [e for e in found if any(o.person_id == person_id for o in e.occurrences)]
        needle = q.strip().lower()
        if needle:
            digits = re.sub(r"\D", "", needle)
            found = [e for e in found if needle in e.value.lower() or needle in e.shown.lower() or needle in e.known.lower() or needle in e.detail.lower()
                     or (digits and e.kind == "phone" and digits.lstrip("0") in e.value)]
        return found

    @api.get("/entities")
    def entities(kind: str | None = None, q: str = "", person_id: int | None = None, currency: str | None = None, offset: int = Query(0, ge=0),
                 limit: int = Query(200, ge=1, le=1000), db: sqlite3.Connection = Db) -> dict:
        """Phone numbers, addresses, accounts, crypto addresses found in the message texts (see core/entities.py)."""
        from ..core.entities import KINDS
        if kind is not None and kind not in KINDS:
            raise HTTPException(400, f"kind: {', '.join(KINDS)}")
        found = _filter_entities(_entities(db), q, person_id)
        counts: dict[str, int] = {}
        for e in found:
            counts[e.kind] = counts.get(e.kind, 0) + 1
        currencies: dict[str, int] = {}
        for e in found:
            if e.kind == "crypto":
                currencies[e.detail] = currencies.get(e.detail, 0) + 1
        shown = [e for e in found if (kind is None or e.kind == kind) and (currency is None or e.detail == currency)]
        items = []
        for e in shown[offset:offset + limit]:
            item = asdict(e)
            item.pop("occurrences")
            items.append(item)
        return {"labels": KINDS, "counts": counts, "currencies": currencies, "total": len(shown), "items": items}

    @api.get("/entities/shared")
    def entities_shared(include_urls: bool = False, kind: str | None = None, person_id: int | None = None,
                        db: sqlite3.Connection = Db) -> dict:
        """The items found with more than one person, per person; and the pairs of persons sharing the most (core/shared_ids.py)."""
        from ..core.entities import KINDS
        from ..core.shared_ids import pairs, shared
        items = shared(db, _entities(db), include_urls=include_urls)
        top_pairs = pairs(items)
        counts: dict[str, int] = {}
        for s in items:
            counts[s["kind"]] = counts.get(s["kind"], 0) + 1
        persons = {p["person_id"] for s in items for p in s["persons"]}
        if person_id is not None:
            items = [s for s in items if any(p["person_id"] == person_id for p in s["persons"])]
        if kind is not None:
            items = [s for s in items if s["kind"] == kind]
        return {"labels": KINDS, "counts": counts, "persons": len(persons), "pairs": top_pairs, "items": items}

    @api.get("/entities/{kind}/{value:path}")
    def entity_detail(kind: str, value: str, db: sqlite3.Connection = Db) -> dict:
        found = next((e for e in _entities(db) if e.kind == kind and e.value == value), None)
        if found is None:
            raise HTTPException(404, "Nincs ilyen adat az ügyben.")
        return asdict(found)

    image_cache: dict = {}
    entity_lock = threading.Lock()                       # one scan at a time; a second request waits for the first result

    def _images(db: sqlite3.Connection) -> list:
        """Image metadata of the case, kept until the attachments or the people change (the first read takes seconds)."""
        from ..core.exif import scan as scan_images
        key = tuple(db.execute(
            """SELECT (SELECT COUNT(*) FROM attachment), (SELECT MAX(id) FROM attachment),
                      (SELECT COUNT(*) FROM person WHERE merged_into IS NOT NULL), (SELECT COALESCE(SUM(person_id), 0) FROM message)""").fetchone())
        with entity_lock:
            if image_cache.get("key") != key:
                image_cache["items"] = scan_images(db, case.blobs.root)
                image_cache["key"] = key
            return image_cache["items"]

    def _filter_images(found: list, q: str, person_id: int | None) -> list:
        if person_id is not None:
            found = [i for i in found if i.person_id == person_id]
        needle = q.strip().lower()
        if needle:
            found = [i for i in found if any(needle in str(v).lower() for v in (
                i.name, i.sender, i.person, i.conversation, i.exif.make, i.exif.model, i.exif.software, i.exif.serial, i.exif.artist, i.exif.lens,
                " ".join(x for x in (i.exif.make, i.exif.model) if x)))]
        return found

    @api.get("/images/meta")
    def images_meta(flag: str | None = None, q: str = "", person_id: int | None = None, offset: int = Query(0, ge=0),
                    limit: int = Query(200, ge=1, le=1000), db: sqlite3.Connection = Db) -> dict:
        """Images with metadata (EXIF): device, time taken vs sent, GPS (see core/exif.py)."""
        found = _filter_images(_images(db), q, person_id)
        counts = {"all": len(found)}
        for i in found:
            for f in i.flags:
                counts[f] = counts.get(f, 0) + 1
        shown = [i for i in found if flag is None or flag in i.flags]
        devices: dict[str, int] = {}
        for i in found:
            device = " ".join(x for x in (i.exif.make, i.exif.model) if x)
            if device:
                devices[device] = devices.get(device, 0) + 1
        checked = db.execute(
            """SELECT COUNT(*) FROM attachment WHERE blob_sha256 IS NOT NULL AND (lower(mime) LIKE 'image/%'
               OR lower(name) LIKE '%.jpg' OR lower(name) LIKE '%.jpeg' OR lower(name) LIKE '%.heic' OR lower(name) LIKE '%.png' OR lower(name) LIKE '%.webp')""").fetchone()[0]
        return {"checked": checked, "counts": counts, "devices": sorted(devices.items(), key=lambda d: -d[1]),
                "total": len(shown), "items": [asdict(i) for i in shown[offset:offset + limit]]}

    from ..core.similar import HashStore, images_to_hash, similar_groups
    hash_store = HashStore(case.root)
    hash_lock = threading.Lock()

    @api.get("/images/to-hash")
    def images_without_hash(hide_small: bool = True, db: sqlite3.Connection = Db) -> dict:
        """The images the window still has to fingerprint for the similar-image search (see core/similar.py)."""
        with hash_lock:
            return {"items": images_to_hash(db, hash_store, hide_small=hide_small)}

    @api.post("/images/hashes")
    def add_image_hashes(body: dict) -> dict:
        items = body.get("items") if isinstance(body, dict) else None
        if not isinstance(items, dict) or len(items) > 2000:
            raise HTTPException(400, "items: {sha256: hash}, legfeljebb 2000")
        with hash_lock:
            return {"added": hash_store.add({str(k): str(v) for k, v in items.items()})}

    @api.get("/images/similar")
    def similar_images(max_distance: int = Query(8, ge=0, le=12), hide_small: bool = True, person_id: int | None = None, same_colour: bool = True,
                       offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: sqlite3.Connection = Db) -> dict:
        """Groups of images that look alike (resized, recompressed, cropped copies), the largest first."""
        with hash_lock:
            groups, stats = similar_groups(db, hash_store, max_distance=max_distance, hide_small=hide_small, person_id=person_id,
                                           same_colour=same_colour)
        return {"stats": stats, "total": len(groups), "groups": [asdict(g) for g in groups[offset:offset + limit]]}

    @api.get("/images/exif/{sha256}")
    def image_exif(sha256: str, db: sqlite3.Connection = Db) -> dict:
        """The metadata of one stored image (for the message details)."""
        from ..core.exif import read_exif
        if len(sha256) != 64 or db.execute("SELECT 1 FROM attachment WHERE blob_sha256 = ? LIMIT 1", (sha256,)).fetchone() is None \
                or not case.blobs.exists(sha256):
            raise HTTPException(404, "Nincs ilyen melléklet.")
        found = read_exif(case.blobs.path_for(sha256))
        return {"exif": asdict(found) if found else None}

    from ..core import ocr as ocr_core
    ocr_state: dict = {"job": None, "engines": None}
    ocr_lock = threading.Lock()

    def ocr_engines(refresh: bool = False) -> list:
        if ocr_state["engines"] is None or refresh:
            ocr_state["engines"] = ocr_core.available_engines()
        return ocr_state["engines"]

    def ocr_job_out() -> dict | None:
        job = ocr_state["job"]
        if job is None:
            return None
        return {k: getattr(job, k) for k in ("engine", "language", "total", "done", "with_text", "errors", "status", "error",
                                              "started_at", "finished_at")}

    @api.get("/ocr")
    def ocr_overview(include_small: bool = False, refresh: bool = False, db: sqlite3.Connection = Db) -> dict:
        """The OCR engines usable on this machine, how far the reading got, and the running job."""
        from ..core.textreview import counts
        return {"engines": [asdict(e) for e in ocr_engines(refresh)], "status": ocr_core.status(db, include_small=include_small),
                "review": counts(db)["image"], "job": ocr_job_out()}

    def run_ocr_job(job, engine, shas: list[str]) -> None:
        db = case.write_connection()
        try:
            ocr_core.run(db, case.blobs, engine, job.language, shas, job)
        finally:
            db.close()
            case.audit.append("ocr.run", {"engine": engine.key, "engine_version": engine.version, "language": job.language,
                                          "images": job.done, "with_text": job.with_text, "errors": job.errors,
                                          "status": job.status, "error": job.error}, actor="system")

    @api.post("/ocr/run")
    def ocr_run(body: dict, db: sqlite3.Connection = Db) -> dict:
        """Starts reading the images in the background (one run at a time)."""
        body = body if isinstance(body, dict) else {}
        key = str(body.get("engine") or "")
        engine = next((e for e in ocr_engines() if e.key == key), None)
        if engine is None:
            raise HTTPException(400, "Ez a szövegfelismerő ezen a gépen nem érhető el.")
        language = str(body.get("language") or engine.default_language)
        if language not in engine.languages:
            raise HTTPException(400, f"A(z) {engine.name} nem ismeri ezt a nyelvet: {language}")
        with ocr_lock:
            running = ocr_state["job"]
            if running is not None and running.status == "running":
                raise HTTPException(409, "Már fut egy szövegfelismerés.")
            shas = ocr_core.to_read(db, include_small=bool(body.get("include_small")), redo=bool(body.get("redo")))
            job = ocr_core.OcrJob(engine=engine.key, language=language, total=len(shas))
            if not shas:
                job.status = "done"
                job.finished_at = job.started_at
            ocr_state["job"] = job
        if shas:
            threading.Thread(target=run_ocr_job, args=(job, engine, shas), daemon=True).start()
        return ocr_job_out()

    @api.post("/ocr/stop")
    def ocr_stop() -> dict:
        job = ocr_state["job"]
        if job is not None and job.status == "running":
            job.stop.set()
        return {"job": ocr_job_out()}

    def image_places(db: sqlite3.Connection, shas: list[str]) -> dict[str, list[dict]]:
        from ..core.notes import _final_person
        if not shas:
            return {}
        marks = ",".join("?" * len(shas))
        out: dict[str, list[dict]] = {}
        people: dict = {}
        for sha, name, mid, ts, sender, direction, platform, conversation, pid in db.execute(
                f"""SELECT a.blob_sha256, a.name, m.id, m.ts, m.sender, m.direction, c.platform, m.conversation,
                          COALESCE(m.person_id, (SELECT mp.person_id FROM message_participant mp WHERE mp.message_id = m.id ORDER BY mp.rowid LIMIT 1))
                   FROM attachment a JOIN message m ON m.id = a.message_id JOIN conversation c ON c.id = m.conversation_id
                   WHERE a.blob_sha256 IN ({marks}) ORDER BY m.ts, m.id""", shas):
            if pid not in people:
                people[pid] = _final_person(db, pid)
            person_id, person = people[pid]
            out.setdefault(sha, []).append({"message_id": mid, "ts": ts, "sender": sender or "", "direction": direction, "platform": platform,
                                            "conversation": conversation or "", "person_id": person_id, "person": person, "name": name or ""})
        return out

    @api.get("/ocr/search")
    def ocr_search(q: str = "", person_id: int | None = None, only_text: bool = True, offset: int = Query(0, ge=0),
                   limit: int = Query(30, ge=1, le=100), review: str | None = Query(None, pattern="^(unchecked|checked|corrected|reviewed)$"),
                   db: sqlite3.Connection = Db) -> dict:
        """Images by the text recognised in them (accents do not matter), the newest first; without a query every image
        with text. Each with the messages it was sent in."""
        match = _fts_query(q) if q.strip() else None
        clauses, args = ["t.error = ''"], []
        if match:
            clauses.append("t.id IN (SELECT rowid FROM image_text_fts WHERE image_text_fts MATCH ?)")
            args.append(match)
        elif only_text:
            clauses.append("t.text <> ''")
        if person_id is not None:
            clauses.append("""EXISTS (SELECT 1 FROM attachment a JOIN message m ON m.id = a.message_id
                              WHERE a.blob_sha256 = t.blob_sha256 AND (m.person_id = ? OR EXISTS (
                                  SELECT 1 FROM message_participant mp WHERE mp.message_id = m.id AND mp.person_id = ?)))""")
            args += [person_id, person_id]
        if review is not None:
            clauses.append({"unchecked": "t.review_status = ''", "checked": "t.review_status = 'checked'",
                            "corrected": "t.review_status = 'corrected'", "reviewed": "t.review_status <> ''"}[review])
        where = " AND ".join(clauses)
        total = db.execute(f"SELECT COUNT(*) FROM image_text t WHERE {where}", args).fetchone()[0]
        rows = db.execute(
            f"""SELECT t.blob_sha256, t.text, t.engine, t.language, t.width, t.height, t.review_status,
                       (SELECT MAX(m.ts) FROM attachment a JOIN message m ON m.id = a.message_id WHERE a.blob_sha256 = t.blob_sha256) AS last_ts
                FROM image_text t WHERE {where} ORDER BY last_ts DESC, t.id DESC LIMIT ? OFFSET ?""", [*args, limit, offset]).fetchall()
        places = image_places(db, [r["blob_sha256"] for r in rows])
        return {"total": total, "items": [{"sha256": r["blob_sha256"], "text": r["text"], "engine": r["engine"], "language": r["language"],
                                           "width": r["width"], "height": r["height"], "review_status": r["review_status"],
                                           "places": places.get(r["blob_sha256"], [])}
                                          for r in rows]}

    @api.get("/ocr/text/{sha256}")
    def ocr_text(sha256: str, db: sqlite3.Connection = Db) -> dict:
        """The text read from one stored image, if it was read."""
        row = db.execute("""SELECT text, machine_text, review_status, reviewed_by, reviewed_at, error, engine, engine_version, language,
                                created_at FROM image_text WHERE blob_sha256 = ?""", (sha256,)).fetchone()
        return {"reading": dict(row) if row else None}

    from ..core import speech as speech_core
    speech_state: dict = {"job": None, "engine": None, "download": None}
    speech_lock = threading.Lock()

    def speech_engine(refresh: bool = False):
        if speech_state["engine"] is None or refresh:
            speech_state["engine"] = speech_core.whisper_engine() or False
        return speech_state["engine"] or None

    def speech_job_out() -> dict | None:
        job = speech_state["job"]
        if job is None:
            return None
        out = {k: getattr(job, k) for k in ("engine", "model", "language", "total", "done", "with_text", "errors", "status", "error",
                                             "started_at", "finished_at")}
        out["seconds"] = round(job.seconds)
        return out

    def download_out() -> dict | None:
        d = speech_state["download"]
        return None if d is None else {k: getattr(d, k) for k in ("model", "size_mb", "done_mb", "status", "error", "started_at", "finished_at")}

    @api.get("/speech")
    def speech_overview(include_video: bool = False, refresh: bool = False, db: sqlite3.Connection = Db) -> dict:
        """The speech recogniser and its models on this machine, the models that can be downloaded, how far the
        transcription got, and the running job and download."""
        engine = speech_engine(refresh)
        return {"engine": asdict(engine) if engine else None,
                "catalog": [{"name": k, "size_mb": v[1], "note": v[2]} for k, v in speech_core.MODELS.items()],
                "models_dir": str(speech_core.models_dir()),
                "status": speech_core.status(db, include_video=include_video), "review": text_review_counts(db)["audio"],
                "job": speech_job_out(), "download": download_out()}

    def run_speech_job(job, engine, model: dict, shas: list[str]) -> None:
        db = case.write_connection()
        try:
            speech_core.run(db, case.blobs, engine, model, job.language, shas, job)
        finally:
            db.close()
            case.audit.append("speech.run", {"engine": engine.key, "engine_version": engine.version, "model": model["name"],
                                             "language": job.language, "recordings": job.done, "with_text": job.with_text,
                                             "errors": job.errors, "seconds": round(job.seconds), "status": job.status,
                                             "error": job.error}, actor="system")

    @api.post("/speech/run")
    def speech_run(body: dict, db: sqlite3.Connection = Db) -> dict:
        """Starts transcribing the recordings in the background (one run at a time)."""
        body = body if isinstance(body, dict) else {}
        engine = speech_engine()
        if engine is None:
            raise HTTPException(400, "A beszédfelismerő (faster-whisper) ezen a gépen nem érhető el.")
        model = next((m for m in engine.models if m["name"] == str(body.get("model") or "")), None) \
            or (engine.models[0] if engine.models and not body.get("model") else None)
        if model is None:
            raise HTTPException(400, "Ez a beszédfelismerő modell nincs letöltve.")
        language = str(body.get("language") or engine.default_language)
        if language not in engine.languages:
            raise HTTPException(400, f"Ismeretlen nyelv: {language}")
        with speech_lock:
            running = speech_state["job"]
            if running is not None and running.status in ("loading", "running"):
                raise HTTPException(409, "Már fut egy átírás.")
            shas = speech_core.to_transcribe(db, include_video=bool(body.get("include_video")), redo=bool(body.get("redo")))
            job = speech_core.SpeechJob(engine=engine.key, model=model["name"], language=language, total=len(shas))
            if not shas:
                job.status = "done"
                job.finished_at = job.started_at
            speech_state["job"] = job
        if shas:
            threading.Thread(target=run_speech_job, args=(job, engine, model, shas), daemon=True).start()
        return speech_job_out()

    @api.post("/speech/stop")
    def speech_stop() -> dict:
        job = speech_state["job"]
        if job is not None and job.status in ("loading", "running"):
            job.stop.set()
        return {"job": speech_job_out()}

    @api.post("/speech/download")
    def speech_download(body: dict) -> dict:
        """Downloads a speech model from Hugging Face (the only network use; the case data is not sent anywhere)."""
        name = str((body if isinstance(body, dict) else {}).get("model") or "")
        if name not in speech_core.MODELS:
            raise HTTPException(400, "Ismeretlen modell.")
        if speech_core.whisper_engine() is None:
            raise HTTPException(400, "A beszédfelismerő (faster-whisper) ezen a gépen nem érhető el.")
        with speech_lock:
            current = speech_state["download"]
            if current is not None and current.status == "running":
                raise HTTPException(409, "Már folyik egy letöltés.")
            job = speech_core.Download(model=name, size_mb=speech_core.MODELS[name][1])
            speech_state["download"] = job

        def work() -> None:
            speech_core.download_model(name, job)
            speech_engine(refresh=True)
        threading.Thread(target=work, daemon=True).start()
        return {"download": download_out()}

    def _transcript_out(r, places: dict) -> dict:
        return {"sha256": r["blob_sha256"], "text": r["text"], "segments": json.loads(r["segments"] or "[]"), "model": r["model"],
                "language": r["language"], "detected_language": r["detected_language"], "duration_ms": r["duration_ms"],
                "review_status": r["review_status"], "places": places.get(r["blob_sha256"], [])}

    @api.get("/speech/search")
    def speech_search(q: str = "", person_id: int | None = None, only_text: bool = True, offset: int = Query(0, ge=0),
                      limit: int = Query(30, ge=1, le=100), review: str | None = Query(None, pattern="^(unchecked|checked|corrected|reviewed)$"),
                      db: sqlite3.Connection = Db) -> dict:
        """Recordings by what was said in them (accents do not matter), the newest first; without a query every
        recording with speech. Each with the messages it was sent in."""
        match = _fts_query(q) if q.strip() else None
        clauses, args = ["t.error = ''"], []
        if match:
            clauses.append("t.id IN (SELECT rowid FROM audio_text_fts WHERE audio_text_fts MATCH ?)")
            args.append(match)
        elif only_text:
            clauses.append("t.text <> ''")
        if person_id is not None:
            clauses.append("""EXISTS (SELECT 1 FROM attachment a JOIN message m ON m.id = a.message_id
                              WHERE a.blob_sha256 = t.blob_sha256 AND (m.person_id = ? OR EXISTS (
                                  SELECT 1 FROM message_participant mp WHERE mp.message_id = m.id AND mp.person_id = ?)))""")
            args += [person_id, person_id]
        if review is not None:
            clauses.append({"unchecked": "t.review_status = ''", "checked": "t.review_status = 'checked'",
                            "corrected": "t.review_status = 'corrected'", "reviewed": "t.review_status <> ''"}[review])
        where = " AND ".join(clauses)
        total = db.execute(f"SELECT COUNT(*) FROM audio_text t WHERE {where}", args).fetchone()[0]
        rows = db.execute(
            f"""SELECT t.*, (SELECT MAX(m.ts) FROM attachment a JOIN message m ON m.id = a.message_id WHERE a.blob_sha256 = t.blob_sha256) AS last_ts
                FROM audio_text t WHERE {where} ORDER BY last_ts DESC, t.id DESC LIMIT ? OFFSET ?""", [*args, limit, offset]).fetchall()
        places = image_places(db, [r["blob_sha256"] for r in rows])
        return {"total": total, "items": [_transcript_out(r, places) for r in rows]}

    @api.get("/speech/text/{sha256}")
    def speech_text(sha256: str, db: sqlite3.Connection = Db) -> dict:
        """The transcript of one stored recording, if it was transcribed."""
        row = db.execute("SELECT * FROM audio_text WHERE blob_sha256 = ?", (sha256,)).fetchone()
        if row is None:
            return {"transcript": None}
        out = _transcript_out(row, {})
        out.update(error=row["error"], engine=row["engine"], engine_version=row["engine_version"], created_at=row["created_at"],
                   machine_text=row["machine_text"], reviewed_by=row["reviewed_by"], reviewed_at=row["reviewed_at"])
        del out["places"]
        return {"transcript": out}

    from ..core import textreview
    text_review_counts = textreview.counts

    @api.post("/read-text/{kind}/{sha256}/review")
    def review_text(kind: str, sha256: str, body: TextReviewIn) -> dict:
        """Checks a machine-read text against the file: 'check' (it is right), 'correct' (with text), 'revert' (back to the
        machine text). Logged, with the text before and after (see core/textreview.py)."""
        db = case.write_connection()
        try:
            return textreview.review(db, case.audit, kind, sha256, body.action, body.text)
        except textreview.ReviewError as error:
            raise HTTPException(400, str(error)) from error
        finally:
            db.close()

    @api.get("/read-text/worklist")
    def review_worklist(scope: str = Query("marked", pattern="^(marked|keyword|all)$"), keyword_list_id: int | None = None,
                        term: str | None = None, db: sqlite3.Connection = Db) -> dict:
        """The machine-read texts to check, in message order (see core/textreview.py worklist)."""
        try:
            return textreview.worklist(db, scope, keyword_list_id, term)
        except textreview.ReviewError as error:
            raise HTTPException(400, str(error)) from error

    @api.get("/read-text/{kind}/{sha256}/history")
    def review_history(kind: str, sha256: str, db: sqlite3.Connection = Db) -> dict:
        try:
            return {"state": textreview.state(db, kind, sha256), "steps": [asdict(x) for x in textreview.history(db, kind, sha256)]}
        except textreview.ReviewError as error:
            raise HTTPException(404, str(error)) from error

    @api.get("/persons/{person_id}/profile")
    def person_profile(person_id: int, db: sqlite3.Connection = Db) -> dict:
        """Everything the case knows about one person, from every part of the program (see core/profile.py)."""
        from ..core.profile import profile
        found = profile(db, person_id, _entities(db), _unsent(db), _terms_total(db))
        if found is None:
            raise HTTPException(404, "Nincs ilyen személy.")
        return found

    @api.get("/compare")
    def compare_persons(a: int, b: int, db: sqlite3.Connection = Db) -> dict:
        """Two persons side by side (core/compare.py)."""
        from ..core.compare import CompareError, compare
        try:
            return compare(db, a, b, _entities(db), _terms_total(db))
        except CompareError as error:
            raise HTTPException(409, str(error)) from error

    @api.get("/groups")
    def group_list(db: sqlite3.Connection = Db) -> list[dict]:
        """The group conversations: members, how much each is used, whether the owner writes in it (see core/groups.py)."""
        from ..core.groups import groups
        return [asdict(g) for g in groups(db)]

    @api.post("/groups/members/backfill")
    def group_members_backfill() -> dict:
        """Re-reads the Messenger / Instagram evidence of the case for the chats' member lists (imported before they were
        kept) and adds them; nothing else changes (see core/ingest.py backfill_members). One audit entry per source."""
        from ..core.ingest import backfill_members
        db = case.write_connection()
        out = []
        try:
            from ..core.sources import roots_of
            for row in db.execute("SELECT id, path FROM source WHERE kind = 'messenger' ORDER BY id").fetchall():
                roots = roots_of(row["path"])           # a source read from several files records them joined with "; "
                item = {"source_id": row["id"], "path": row["path"], "status": "", "conversations": 0, "members_added": 0}
                if not roots or not all(r.exists() for r in roots):
                    item["status"] = "missing"
                else:
                    evidence = Evidence(*roots)
                    try:
                        importer = MessengerImporter()
                        if not importer.detect(evidence):
                            item["status"] = "not_recognised"
                        else:
                            result = backfill_members(db, case.audit, importer, evidence)
                            if result.source_id != row["id"]:
                                item["status"] = "changed"        # the file at that path is not the one imported (SHA-256 differs)
                            else:
                                item.update(status="done", conversations=result.conversations, members_added=result.members_added)
                    finally:
                        evidence.close()
                out.append(item)
        finally:
            db.close()
        return {"sources": out}

    @api.get("/groups/{conversation_id}")
    def group_detail(conversation_id: int, db: sqlite3.Connection = Db) -> dict:
        from ..core.groups import detail
        found = detail(db, conversation_id)
        if found is None:
            raise HTTPException(404, "Nincs ilyen csoportos beszélgetés.")
        return asdict(found)

    unsent_cache: dict = {}

    def _unsent(db: sqlite3.Connection):
        """The take-backs of the case, kept until the messages or the people change (see core/unsent.py)."""
        from ..core.unsent import scan
        key = tuple(db.execute(
            """SELECT (SELECT COUNT(*) FROM message), (SELECT MAX(id) FROM message),
                      (SELECT COUNT(*) FROM person WHERE merged_into IS NOT NULL), (SELECT COUNT(*) FROM person WHERE is_owner = 1),
                      (SELECT COALESCE(SUM(person_id), 0) FROM message)""").fetchone())
        if unsent_cache.get("key") != key:
            unsent_cache["report"] = scan(db)
            unsent_cache["key"] = key
        return unsent_cache["report"]

    @api.get("/unsent")
    def unsent_view(person_id: int | None = None, by: str | None = Query(None, pattern="^(owner|others)$"),
                    offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), db: sqlite3.Connection = Db) -> dict:
        """Unsent / deleted messages: the counts of the whole case, the bursts, and one page of the (filtered) list."""
        from ..core.unsent import summary
        report = _unsent(db)
        items = [x for x in report.items if (person_id is None or x.person_id == person_id)
                 and (by is None or x.by_owner == (by == "owner"))]
        bursts = [b for b in report.bursts if (person_id is None or b.person_id == person_id) and (by is None or b.by_owner == (by == "owner"))]
        marked = {r[0] for r in db.execute("SELECT message_id FROM message_mark")}
        page = list(reversed(items))[offset:offset + limit]                   # the newest first
        return {**summary(report), "filtered": len(items), "ids": [x.message_id for x in items][:5000],
                "burst_list": [asdict(b) for b in bursts[:100]],
                "items": [{**asdict(x), "marked": x.message_id in marked} for x in page]}

    @api.get("/unsent/{message_id}/context")
    def unsent_context(message_id: int, db: sqlite3.Connection = Db) -> dict:
        from ..core.unsent import context
        return context(db, message_id)

    @api.get("/activity")
    def activity_grid(person_ids: list[int] = Query([]), direction: str | None = Query(None, pattern="^(in|out)$"),
                      from_ts: int | None = None, to_ts: int | None = None, db: sqlite3.Connection = Db) -> dict:
        """Messages by weekday × hour (Europe/Budapest): the whole case, and each chosen person (see core/activity.py)."""
        from ..core.activity import DAYS, activity
        if len(person_ids) > MAX_SHARED:
            raise HTTPException(400, f"Legfeljebb {MAX_SHARED} személy hasonlítható össze.")

        def grid(people: list[int]) -> dict:
            clauses, args = _timeline_filters(None, None, [], direction, False, False, people)
            if from_ts is not None:
                clauses.append("m.ts >= ?")
                args.append(from_ts)
            if to_ts is not None:
                clauses.append("m.ts < ?")
                args.append(to_ts)
            return asdict(activity(db, " AND ".join(clauses), args))

        names = dict(db.execute(f"SELECT id, name FROM person WHERE id IN ({','.join('?' * len(person_ids))})", person_ids).fetchall()) if person_ids else {}
        return {"days": DAYS, "case": grid([]),
                "persons": [{"person_id": pid, "name": names.get(pid, f"#{pid}"), **grid([pid])} for pid in person_ids]}

    @api.get("/network")
    def network(limit: int = Query(30, ge=3, le=120), from_ts: int | None = None, to_ts: int | None = None, db: sqlite3.Connection = Db) -> dict:
        """The owner's contacts by message count and the group conversations they share (see core/network.py)."""
        return asdict(contact_network(db, limit, from_ts=from_ts, to_ts=to_ts))

    @api.get("/cases")
    def case_list() -> dict:
        """This computer's recent cases (read without writing into them) and whether switching is possible here."""
        from ..cases import to_dict
        listed = [to_dict(c) for c in cases.recent()] if cases is not None else []
        return {"current": str(case.root.resolve()), "name": case.root.name, "can_switch": bool(cases and cases.switch), "cases": listed}

    def _default_title() -> str:
        from ..cases import default_title
        return default_title(case.root)

    @api.get("/case")
    def case_info(db: sqlite3.Connection = Db) -> dict:
        """This case's description (title, reference, status, the name and role on the reports) and the choices."""
        return {"path": str(case.root.resolve()), "folder": case.root.name, **read_meta(db, _default_title()).as_dict(),
                "statuses": STATUSES, "roles": ROLES}

    @api.post("/case")
    def case_update(body: CaseMetaIn) -> dict:
        db = case.write_connection()
        try:
            changes = {k: v for k, v in body.model_dump().items() if v is not None}
            update_meta(db, case.audit, changes, default_title=_default_title())
            meta = read_meta(db, _default_title())
        except CaseMetaError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()
        return {"path": str(case.root.resolve()), "folder": case.root.name, **meta.as_dict(), "statuses": STATUSES, "roles": ROLES}

    @api.post("/cases/open")
    def case_open(body: CaseOpenIn) -> dict:
        from ..cases import CaseError
        if cases is None:
            raise HTTPException(409, "Ügyváltás itt nem lehetséges.")
        try:
            if body.create:
                if body.author_role and body.author_role not in ROLES:
                    raise CaseError(f"Ismeretlen szerepkör: {body.author_role}")
                if not cases.switch:
                    raise CaseError("Ügyváltás csak a program saját ablakából vagy indításából lehetséges.")
                folder = cases.create(body.parent, body.name, {
                    "title": body.title, "reference": body.reference, "description": body.description,
                    "author_name": body.author_name, "author_role": body.author_role})
            else:
                folder = cases.check_open(body.path)
            cases.open(folder)
        except (CaseError, CaseMetaError) as error:
            raise HTTPException(409, str(error)) from error
        return {"path": str(folder), "name": folder.name}

    @api.post("/cases/forget", status_code=204)
    def case_forget(body: CaseForgetIn) -> None:
        from ..cases import CaseError
        if cases is None:
            raise HTTPException(409, "Itt nincs ügylista.")
        try:
            cases.forget(body.path)
        except CaseError as error:
            raise HTTPException(409, str(error)) from error

    overview_cache: dict = {}

    @api.get("/overview")
    def overview(db: sqlite3.Connection = Db) -> dict:
        """The case at a glance (see core/overview.py): contents, the most active contacts, the investigator's work so far.
        Kept until the case changes: every change of the case is an audit entry (the log grows), and machine-read texts
        arrive during a run before its entry (their counts), so the start page does not count everything again on each visit."""
        try:
            log = (case.root / "audit.log").stat()
            log_key = (log.st_size, log.st_mtime_ns)
        except OSError:
            log_key = None
        key = (log_key, *db.execute("""SELECT (SELECT COUNT(*) FROM message), (SELECT MAX(id) FROM message),
                                              (SELECT COUNT(*) FROM image_text), (SELECT COUNT(*) FROM audio_text)""").fetchone())
        if log_key is None or overview_cache.get("key") != key:
            overview_cache["value"] = asdict(case_overview(db, case.audit, case_root=case.root))
            overview_cache["key"] = key
        return overview_cache["value"]

    @api.get("/persons", response_model=list[PersonOut])
    def persons(db: sqlite3.Connection = Db) -> list[PersonOut]:
        rows = db.execute(
            """SELECT p.id, p.name, p.is_owner, COUNT(x.id) AS messages, MIN(x.ts) AS first_ts, MAX(x.ts) AS last_ts
               FROM person p LEFT JOIN (
                   SELECT person_id AS pid, id, ts FROM message WHERE person_id IS NOT NULL
                   UNION
                   SELECT mp.person_id, m.id, m.ts FROM message_participant mp JOIN message m ON m.id = mp.message_id
               ) x ON x.pid = p.id
               WHERE p.merged_into IS NULL
               GROUP BY p.id ORDER BY messages DESC, p.name""").fetchall()
        return [PersonOut(**{**dict(r), "is_owner": bool(r["is_owner"])}) for r in rows]

    @api.get("/persons/{person_id}", response_model=PersonDetail)
    def person_detail(person_id: int, db: sqlite3.Connection = Db) -> PersonDetail:
        row = db.execute(
            """SELECT p.id, p.name, p.is_owner, COUNT(x.id) AS messages, MIN(x.ts) AS first_ts, MAX(x.ts) AS last_ts
               FROM person p LEFT JOIN (
                   SELECT person_id AS pid, id, ts FROM message WHERE person_id IS NOT NULL
                   UNION
                   SELECT mp.person_id, m.id, m.ts FROM message_participant mp JOIN message m ON m.id = mp.message_id
               ) x ON x.pid = p.id WHERE p.id = ? AND p.merged_into IS NULL GROUP BY p.id""", (person_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Person not found")
        contacts = db.execute(
            """SELECT c.id, a.platform, a.identifier, a.display_name,
                      (SELECT COUNT(*) FROM message m WHERE m.sender_account_id = a.id) AS messages
               FROM contact c JOIN account a ON a.id = c.account_id WHERE c.person_id = ? ORDER BY a.platform, a.display_name""", (person_id,)).fetchall()
        return PersonDetail(**{**dict(row), "is_owner": bool(row["is_owner"])}, contacts=[ContactOut(**dict(c)) for c in contacts],
                            identifiers=[IdentifierOut(**i) for i in person_identifiers(db, person_id)])

    def write(action):
        """Run a person operation on its own writable connection and map rule violations to HTTP 409."""
        db = case.write_connection()
        try:
            result = action(db)
            return OperationDone(operation_id=result.operation_id, person_id=result.person_id)
        except PersonError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    @api.post("/persons/merge", response_model=OperationDone)
    def merge(body: MergeIn) -> OperationDone:
        return write(lambda db: merge_persons(db, case.audit, body.keep_id, body.drop_id, note=body.note))

    @api.post("/persons/{person_id}/split", response_model=OperationDone)
    def split(person_id: int, body: SplitIn) -> OperationDone:
        return write(lambda db: split_person(db, case.audit, person_id, body.contact_ids, body.new_name, note=body.note))

    @api.post("/persons/{person_id}/rename", response_model=OperationDone)
    def rename(person_id: int, body: RenameIn) -> OperationDone:
        return write(lambda db: rename_person(db, case.audit, person_id, body.name))

    @api.post("/persons/{person_id}/identifiers", response_model=OperationDone)
    def add_person_identifier(person_id: int, body: IdentifierIn) -> OperationDone:
        return write(lambda db: add_identifier(db, case.audit, person_id, body.kind, body.value, note=body.note))

    @api.post("/identifiers/{identifier_id}/remove", response_model=OperationDone)
    def remove_person_identifier(identifier_id: int) -> OperationDone:
        return write(lambda db: remove_identifier(db, case.audit, identifier_id))

    @api.post("/persons/{person_id}/move", response_model=OperationDone)
    def move(person_id: int, body: MoveIn) -> OperationDone:
        return write(lambda db: move_accounts(db, case.audit, person_id, body.contact_ids, body.to_person_id, note=body.note))

    @api.get("/suggestions", response_model=list[SuggestionOut])
    def merge_suggestions(db: sqlite3.Connection = Db) -> list[SuggestionOut]:
        found = suggestions(db)
        wanted = {i for s in found for i in (s.a_id, s.b_id)}
        briefs = {p.id: p for p in persons(db) if p.id in wanted}
        return [SuggestionOut(a=briefs[s.a_id], b=briefs[s.b_id], strength=s.strength, kind=s.kind, reasons=s.reasons) for s in found]

    @api.get("/suggestions/groups")
    def merge_suggestion_groups(db: sqlite3.Connection = Db) -> list[dict]:
        """The pairs gathered around the person they share, each candidate with how much it talks, when, and the
        conversations it shares with that person (see core/identity.py group_suggestions)."""
        groups = group_suggestions(suggestions(db))
        wanted = {i for g in groups for x in g.items for i in (x.a_id, x.b_id)}
        briefs = {p.id: p.model_dump() for p in persons(db) if p.id in wanted}
        convs = shared_conversations(db, wanted)
        return [{"hub": briefs[g.hub], "strength": g.strength, "ambiguous": g.ambiguous,
                 "items": [{"other": briefs[x.b_id], "strength": x.strength, "kind": x.kind, "reasons": x.reasons,
                            "shared_conversations": len(convs[g.hub] & convs[x.b_id])} for x in g.items]}
                for g in groups]

    @api.post("/suggestions/dismiss-many", status_code=204)
    def dismiss_many(body: DismissManyIn) -> None:
        db = case.write_connection()
        try:
            dismiss_suggestions(db, case.audit, [(x.a, x.b) for x in body.pairs])
        except PersonError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    @api.post("/suggestions/dismiss", status_code=204)
    def dismiss(body: DismissIn) -> None:
        db = case.write_connection()
        try:
            dismiss_suggestion(db, case.audit, body.a, body.b)
        except PersonError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    @api.get("/operations", response_model=list[OperationOut])
    def operations(db: sqlite3.Connection = Db) -> list[OperationOut]:
        rows = db.execute("SELECT * FROM person_operation ORDER BY id DESC").fetchall()
        live = [(r["id"], json.loads(r["payload"])) for r in rows if r["undone_ts"] is None]
        out = []
        for r in rows:
            payload = json.loads(r["payload"])
            blocked = any(i > r["id"] and blocked_by(payload, other) for i, other in live)
            summary = {
                "merge": f"{payload.get('drop_name')} → {payload.get('keep_name')}",
                "split": f"{payload.get('from_name')} ⇢ {payload.get('new_name')}",
                "rename": f"{payload.get('old')} → {payload.get('new')}",
                "owner": "Tulajdonos: " + ", ".join(payload.get("names", [])),
                "move": f"{payload.get('from_name')} → {payload.get('to_name')} ({len(payload.get('contacts', []))} fiók)",
                "identifier": f"{'+' if payload.get('action') == 'add' else '−'} {payload.get('kind')}: {payload.get('value')} ({payload.get('name')})",
            }[r["kind"]]
            out.append(OperationOut(id=r["id"], kind=r["kind"], ts=r["ts"], actor=r["actor"], note=r["note"], summary=summary,
                                    undone=r["undone_ts"] is not None, undoable=r["undone_ts"] is None and not blocked))
        return out

    @api.get("/owner", response_model=OwnerState)
    def owner(db: sqlite3.Connection = Db) -> OwnerState:
        return OwnerState(
            owners=[OwnerPerson(id=r["id"], name=r["name"]) for r in owner_persons(db)],
            candidates=[CandidateOut(person_id=c.person_id, name=c.name, score=round(c.score, 2), reasons=c.reasons, is_owner=c.is_owner)
                        for c in candidates(db)[:12]])

    @api.post("/owner", response_model=OperationDone)
    def set_owner(body: OwnerIn) -> OperationDone:
        return write(lambda db: apply_owner(db, case.audit, body.person_ids, note=body.note))

    @api.post("/operations/{operation_id}/undo", response_model=OperationDone)
    def undo(operation_id: int) -> OperationDone:
        return write(lambda db: undo_operation(db, case.audit, operation_id))

    def _timeline_filters(person_id: int | None, conversation_id: int | None, platforms: list[str], direction: str | None,
                          attachments_only: bool, marked_only: bool = False, person_ids: list[int] | None = None) -> tuple[list[str], list]:
        clauses: list[str] = []
        args: list = []
        people = list(dict.fromkeys(([person_id] if person_id is not None else []) + list(person_ids or [])))
        if len(people) > MAX_SHARED:
            raise HTTPException(400, f"Legfeljebb {MAX_SHARED} személy közös idővonala kérhető.")
        if people:
            # a mail belongs to everyone on it (sender, To, Cc), not only to its primary counterpart;
            # several people: their timelines together (a shared group message shows once)
            marks = ",".join("?" * len(people))
            clauses.append(f"(m.person_id IN ({marks}) OR m.id IN (SELECT message_id FROM message_participant WHERE person_id IN ({marks})))")
            args += people * 2
        if conversation_id is not None:
            clauses.append("m.conversation_id = ?")
            args.append(conversation_id)
        if platforms:
            clauses.append(f"m.conversation_id IN (SELECT id FROM conversation WHERE platform IN ({','.join('?' * len(platforms))}))")
            args += platforms
        if direction:
            clauses.append("m.direction = ?")
            args.append(direction)
        if attachments_only:
            # the stored HTML original of an e-mail is not an attachment the sender added
            clauses.append("EXISTS (SELECT 1 FROM attachment a WHERE a.message_id = m.id AND a.name <> 'eredeti.html')")
        if marked_only:
            clauses.append("m.id IN (SELECT message_id FROM message_mark)")
        return clauses, args

    CURSOR = r"^\d+,\d+$"
    MAX_SHARED = 6

    @api.get("/timeline", response_model=TimelinePage)
    def timeline(person_id: int | None = None, person_ids: list[int] = Query([]), conversation_id: int | None = None,
                 before: str | None = Query(None, pattern=CURSOR), after: str | None = Query(None, pattern=CURSOR),
                 platform: list[str] = Query([]), direction: str | None = Query(None, pattern="^(in|out|system)$"),
                 attachments_only: bool = False, marked_only: bool = False, limit: int = Query(100, ge=1, le=500),
                 db: sqlite3.Connection = Db) -> TimelinePage:
        """Newest first, paging back with `before`; or, with `after`, oldest first from that point (jump to a date)."""
        # Keyset pagination: stable while rows arrive, and as fast on page 1000 as on page 1.
        if before and after:
            raise HTTPException(400, "Use either before or after")
        clauses, args = _timeline_filters(person_id, conversation_id, platform, direction, attachments_only, marked_only, person_ids)
        if before:
            ts, last_id = (int(part) for part in before.split(","))
            clauses.append("(m.ts < ? OR (m.ts = ? AND m.id < ?))")
            args += [ts, ts, last_id]
        if after:
            ts, last_id = (int(part) for part in after.split(","))
            clauses.append("(m.ts > ? OR (m.ts = ? AND m.id > ?))")
            args += [ts, ts, last_id]
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        items = _messages(db, where, args, limit + 1, order="m.ts ASC, m.id ASC" if after else "m.ts DESC, m.id DESC")
        more = len(items) > limit
        items = items[:limit]
        cursor = f"{items[-1].ts},{items[-1].id}" if more and items else None
        return TimelinePage(items=items, next_before=None if after else cursor, next_after=cursor if after else None)

    @api.get("/media", response_model=MediaPage)
    def media(person_id: int | None = None, person_ids: list[int] = Query([]), conversation_id: int | None = None, platform: list[str] = Query([]),
              direction: str | None = Query(None, pattern="^(in|out|system)$"), kind: list[str] = Query([]),
              before: str | None = Query(None, pattern=CURSOR), limit: int = Query(120, ge=1, le=500),
              marked_only: bool = False, db: sqlite3.Connection = Db) -> MediaPage:
        """The attachments of the filtered messages, newest first, with counts per kind (image, video, audio,
        document, missing). The kind is decided in Python, the same way the timeline decides it."""
        if any(k not in KINDS for k in kind):
            raise HTTPException(400, f"kind: {', '.join(KINDS)}")
        clauses, args = _timeline_filters(person_id, conversation_id, platform, direction, False, marked_only, person_ids)
        clauses.append("a.name <> 'eredeti.html'")    # the stored HTML original of an e-mail is not a sent file
        rows = db.execute(
            f"""SELECT a.id, a.name, a.mime, a.size, a.blob_sha256, m.id AS message_id, m.ts, m.direction, m.sender,
                       c.platform, m.conversation
                FROM attachment a JOIN message m ON m.id = a.message_id JOIN conversation c ON c.id = m.conversation_id
                WHERE {' AND '.join(clauses)} ORDER BY m.ts DESC, a.id DESC""", args).fetchall()
        counts = dict.fromkeys(KINDS, 0)
        wanted = set(kind)
        cursor = tuple(int(part) for part in before.split(",")) if before else None
        items: list[MediaItemOut] = []
        more = False
        for row in rows:
            k = media_kind(row["mime"], row["name"], row["blob_sha256"] is not None)
            counts[k] += 1
            if wanted and k not in wanted:
                continue
            if cursor and (row["ts"], row["id"]) >= cursor:
                continue
            if len(items) < limit:
                items.append(MediaItemOut(**dict(row), kind=k))
            else:
                more = True
        last = items[-1] if items else None
        return MediaPage(items=items, next_before=f"{last.ts},{last.id}" if more and last else None, counts=counts)

    @api.get("/timeline/facets", response_model=TimelineFacets)
    def timeline_facets(person_id: int | None = None, person_ids: list[int] = Query([]), conversation_id: int | None = None,
                        direction: str | None = Query(None, pattern="^(in|out|system)$"), attachments_only: bool = False,
                        marked_only: bool = False, db: sqlite3.Connection = Db) -> TimelineFacets:
        """Counts for the filter bar: per channel under the other active filters, plus the overall time span."""
        clauses, args = _timeline_filters(person_id, conversation_id, [], direction, attachments_only, marked_only, person_ids)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = db.execute(
            f"SELECT c.platform, COUNT(*) AS n, MIN(m.ts) AS first, MAX(m.ts) AS last FROM message m "
            f"JOIN conversation c ON c.id = m.conversation_id {where} GROUP BY c.platform", args).fetchall()
        return TimelineFacets(
            total=sum(r["n"] for r in rows), platforms={r["platform"]: r["n"] for r in rows},
            first_ts=min((r["first"] for r in rows), default=None), last_ts=max((r["last"] for r in rows), default=None))

    def note_write(action) -> NoteOut:
        db = case.write_connection()
        try:
            note_id = action(db)
            return NoteOut(**asdict(next(n for n in list_notes(db) if n.id == note_id))) if note_id else None
        except NoteError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    def _keyword_list_out(k: kw.KeywordList) -> KeywordListOut:
        return KeywordListOut(id=k.id, name=k.name, terms=k.terms, created_at=k.created_at, updated_at=k.updated_at, term_count=len(k.term_list))

    def keyword_write(action) -> KeywordListOut | None:
        db = case.write_connection()
        try:
            list_id = action(db)
            return _keyword_list_out(kw.get_list(db, list_id)) if list_id else None
        except kw.KeywordError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    @api.get("/keyword-lists", response_model=list[KeywordListOut])
    def keyword_lists(db: sqlite3.Connection = Db) -> list[KeywordListOut]:
        return [_keyword_list_out(k) for k in kw.list_lists(db)]

    @api.post("/keyword-lists", response_model=KeywordListOut)
    def add_keyword_list(body: KeywordListIn) -> KeywordListOut:
        return keyword_write(lambda db: kw.create_list(db, case.audit, body.name, body.terms))

    @api.post("/keyword-lists/{list_id}/edit", response_model=KeywordListOut)
    def change_keyword_list(list_id: int, body: KeywordListIn) -> KeywordListOut:
        return keyword_write(lambda db: kw.edit_list(db, case.audit, list_id, body.name, body.terms))

    @api.post("/keyword-lists/{list_id}/delete", status_code=204)
    def remove_keyword_list(list_id: int) -> None:
        keyword_write(lambda db: kw.delete_list(db, case.audit, list_id))

    @api.get("/keyword-lists/{list_id}/hits", response_model=KeywordHitsOut)
    def keyword_hits(list_id: int, term: str | None = None, person_id: int | None = None, offset: int = Query(0, ge=0),
                     limit: int = Query(100, ge=1, le=500), db: sqlite3.Connection = Db) -> KeywordHitsOut:
        """Every term of the list searched in every message body of the case (see core/keywords.py)."""
        try:
            found = kw.run_list(db, list_id, term=term, person_id=person_id, offset=offset, limit=limit)
        except kw.KeywordError as error:
            raise HTTPException(404, str(error)) from error
        marked = {r[0] for r in db.execute(
            f"SELECT message_id FROM message_mark WHERE message_id IN ({','.join('?' * len(found.items))})",
            [h.message_id for h in found.items])} if found.items else set()
        return KeywordHitsOut(
            messages=found.messages, filtered=found.filtered, terms=[KeywordTermOut(**asdict(t)) for t in found.terms],
            persons=[KeywordPersonOut(**asdict(p)) for p in found.persons],
            items=[KeywordHitOut(**asdict(h), marked=h.message_id in marked) for h in found.items],
            ids=found.ids, truncated_ids=found.truncated_ids)

    @api.get("/calls", response_model=CallPageOut)
    def calls(person_id: int | None = None, person_ids: list[int] = Query([]), direction: str | None = Query(None, pattern="^(in|out)$"),
              status: str | None = Query(None, pattern="^(answered|missed|unknown)$"), offset: int = Query(0, ge=0),
              limit: int = Query(100, ge=1, le=500), db: sqlite3.Connection = Db) -> CallPageOut:
        """Call records, counted per person and month, and listed (see core/calls.py for what is known about each)."""
        people = list(dict.fromkeys(([person_id] if person_id is not None else []) + person_ids))
        page = call_page(db, person_ids=people or None, direction=direction, status=status, offset=offset, limit=limit)
        return CallPageOut(totals=CallTotalsOut(**asdict(page.totals)), persons=[PersonCallsOut(**asdict(p)) for p in page.persons],
                           months=page.months, filtered=page.filtered, items=[CallOut(**asdict(c)) for c in page.items])

    @api.get("/duplicates", response_model=DuplicatePageOut)
    def duplicate_files(kind: str | None = Query(None, pattern="^(image|video|audio|document)$"), min_conversations: int = Query(1, ge=1),
                        hide_small: bool = True, person_id: int | None = None, offset: int = Query(0, ge=0),
                        limit: int = Query(50, ge=1, le=200), db: sqlite3.Connection = Db) -> DuplicatePageOut:
        """Files present more than once (same SHA-256), the most widely spread first (see core/duplicates.py)."""
        page = dup.duplicate_groups(db, kind=kind, min_conversations=min_conversations, hide_small=hide_small,
                                    person_id=person_id, offset=offset, limit=limit)
        return DuplicatePageOut(total=page.total, counts=page.counts, items=[DuplicateGroupOut(**asdict(g)) for g in page.items])

    @api.get("/duplicates/{sha256}", response_model=list[OccurrenceOut])
    def file_occurrences(sha256: str = Path_(..., pattern="^[0-9a-f]{64}$"), db: sqlite3.Connection = Db) -> list[OccurrenceOut]:
        found = dup.occurrences(db, sha256)
        if not found:
            raise HTTPException(404, "Nincs ilyen fájl az ügyben.")
        return [OccurrenceOut(**asdict(o)) for o in found]

    @api.get("/marks", response_model=list[MarkedOut])
    def marked_messages(db: sqlite3.Connection = Db) -> list[MarkedOut]:
        """The investigator's selection, in time order, across people."""
        return [MarkedOut(**asdict(m)) for m in list_marks(db)]

    @api.get("/marks/ids")
    def marked_ids(person_id: int | None = None, person_ids: list[int] = Query([]), conversation_id: int | None = None,
                   platform: list[str] = Query([]), direction: str | None = Query(None, pattern="^(in|out|system)$"),
                   attachments_only: bool = False, db: sqlite3.Connection = Db) -> dict:
        """The marked messages of one timeline view (same filters as the timeline), in time order: to put them in a report."""
        clauses, args = _timeline_filters(person_id, conversation_id, platform, direction, attachments_only, True, person_ids)
        ids = [r[0] for r in db.execute(f"SELECT m.id FROM message m WHERE {' AND '.join(clauses) or '1'} ORDER BY m.ts, m.id LIMIT 1001", args)]
        return {"ids": ids[:1000], "more": len(ids) > 1000}

    @api.post("/marks", response_model=MarkResult)
    def mark_messages(body: MarkIn) -> MarkResult:
        db = case.write_connection()
        try:
            changed = set_marks(db, case.audit, body.message_ids, body.marked)
            return MarkResult(changed=changed, total=marked_count(db))
        except MarkError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    @api.get("/notes", response_model=list[NoteOut])
    def notes(person_id: int | None = None, message_id: int | None = None, db: sqlite3.Connection = Db) -> list[NoteOut]:
        """Investigator notes; for a person also the notes on the messages of the person's timeline."""
        return [NoteOut(**asdict(n)) for n in list_notes(db, person_id=person_id, message_id=message_id)]

    @api.get("/notes/links", response_model=list[NoteLinkOut])
    def note_links(ids: list[int] = Query([], max_length=50), db: sqlite3.Connection = Db) -> list[NoteLinkOut]:
        """What the [[üzenet:<id>]] links of a note being written point to (for the preview under the editor)."""
        found = resolve_links(db, list(dict.fromkeys(ids)))
        return [NoteLinkOut(**asdict(found[i])) for i in dict.fromkeys(ids)]

    @api.post("/notes", response_model=NoteOut)
    def add_note(body: NoteIn) -> NoteOut:
        return note_write(lambda db: create_note(db, case.audit, body.body, message_id=body.message_id, person_id=body.person_id))

    @api.post("/notes/{note_id}/edit", response_model=NoteOut)
    def change_note(note_id: int, body: NoteEditIn) -> NoteOut:
        return note_write(lambda db: edit_note(db, case.audit, note_id, body.body))

    @api.post("/notes/{note_id}/delete", status_code=204)
    def remove_note(note_id: int) -> None:
        db = case.write_connection()
        try:
            delete_note(db, case.audit, note_id)
        except NoteError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    @api.get("/notes/{note_id}/history", response_model=list[NoteRevisionOut])
    def note_revisions(note_id: int, db: sqlite3.Connection = Db) -> list[NoteRevisionOut]:
        try:
            return [NoteRevisionOut(**vars(r)) for r in note_history(db, note_id)]
        except NoteError as error:
            raise HTTPException(404, str(error)) from error

    @api.get("/timeline/stats", response_model=TimelineStatsOut)
    def timeline_statistics(person_id: int | None = None, person_ids: list[int] = Query([]), conversation_id: int | None = None, platform: list[str] = Query([]),
                            direction: str | None = Query(None, pattern="^(in|out|system)$"), attachments_only: bool = False,
                            marked_only: bool = False, db: sqlite3.Connection = Db) -> TimelineStatsOut:
        """The timeline view under the same filters, counted (see core/stats.py)."""
        if person_id is None and not person_ids and conversation_id is None:
            raise HTTPException(400, "person_id or conversation_id is required")
        clauses, args = _timeline_filters(person_id, conversation_id, platform, direction, attachments_only, marked_only, person_ids)
        stats = timeline_stats(db, "WHERE " + " AND ".join(clauses), args)
        return TimelineStatsOut.model_validate(stats, from_attributes=True)

    def _search_clauses(q, person_id, conversation_id, platform, direction, kind, ts_from, ts_to, has_attachment,
                        attachment_name, attachment_mime, in_images: bool = False,
                        in_audio: bool = False) -> tuple[list[str], list, str, str | None]:
        """The search filters as SQL (shared by the search and its export). `in_images` / `in_audio`: a message also
        matches when the text recognised in one of its pictures, or the transcript of one of its recordings, does (then
        there is no relevance order: the indexes cannot be ranked together)."""
        clauses: list[str] = []
        args: list = []
        extra_join = ""
        match = _fts_query(q) if q and q.strip() else None
        if match and (in_images or in_audio):
            alternatives = ["m.id IN (SELECT rowid FROM message_fts WHERE message_fts MATCH ?)"]
            for wanted, table in ((in_images, "image_text"), (in_audio, "audio_text")):
                if wanted:
                    alternatives.append(f"""EXISTS (SELECT 1 FROM attachment a JOIN {table} t ON t.blob_sha256 = a.blob_sha256
                        WHERE a.message_id = m.id AND t.id IN (SELECT rowid FROM {table}_fts WHERE {table}_fts MATCH ?))""")
            clauses.append("(" + " OR ".join(alternatives) + ")")
            args += [match] * len(alternatives)
            match = None
        elif match:
            # bm25() only works against the table that carried the MATCH in this same query, hence the join
            # instead of the usual "id IN (SELECT rowid FROM message_fts WHERE ... MATCH ...)" subquery.
            extra_join = "JOIN message_fts ON message_fts.rowid = m.id"
            clauses.append("message_fts MATCH ?")
            args.append(match)
        if person_id is not None:
            clauses.append("m.person_id = ?")
            args.append(person_id)
        if conversation_id is not None:
            clauses.append("m.conversation_id = ?")
            args.append(conversation_id)
        if platform:
            clauses.append("c.platform = ?")
            args.append(platform)
        if direction:
            clauses.append("m.direction = ?")
            args.append(direction)
        if kind:
            clauses.append("m.kind = ?")
            args.append(kind)
        if ts_from is not None:
            clauses.append("m.ts >= ?")
            args.append(ts_from)
        if ts_to is not None:
            clauses.append("m.ts <= ?")
            args.append(ts_to)
        if has_attachment:
            clauses.append("EXISTS (SELECT 1 FROM attachment a WHERE a.message_id = m.id)")
        if attachment_name:
            clauses.append("EXISTS (SELECT 1 FROM attachment a WHERE a.message_id = m.id AND a.name LIKE ? ESCAPE '\\')")
            args.append(f"%{_like_escape(attachment_name)}%")
        if attachment_mime:
            clauses.append("EXISTS (SELECT 1 FROM attachment a WHERE a.message_id = m.id AND a.mime LIKE ? ESCAPE '\\')")
            args.append(f"%{_like_escape(attachment_mime)}%")
        return clauses, args, extra_join, match

    @api.get("/search", response_model=SearchPage)
    def search(
        q: str | None = Query(None, max_length=200),
        person_id: int | None = Query(None),
        conversation_id: int | None = Query(None),
        platform: str | None = Query(None),
        direction: str | None = Query(None, pattern="^(in|out|system)$"),
        kind: str | None = Query(None, max_length=50),
        ts_from: int | None = Query(None),
        ts_to: int | None = Query(None),
        has_attachment: bool | None = Query(None),
        attachment_name: str | None = Query(None, max_length=200),
        attachment_mime: str | None = Query(None, max_length=100),
        sort: str = Query("relevance", pattern="^(relevance|time)$"),
        in_images: bool = Query(False),
        in_audio: bool = Query(False),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        db: sqlite3.Connection = Db,
    ) -> SearchPage:
        clauses, args, extra_join, match = _search_clauses(q, person_id, conversation_id, platform, direction, kind, ts_from, ts_to,
                                                           has_attachment, attachment_name, attachment_mime, in_images, in_audio)
        if not clauses:
            return SearchPage(items=[], has_more=False)

        order = "bm25(message_fts), m.ts DESC" if match and sort == "relevance" else "m.ts DESC, m.id DESC"
        where = "WHERE " + " AND ".join(clauses)
        items = _messages(db, where, args, limit + 1, offset=offset, order=order, extra_join=extra_join)
        more = len(items) > limit
        return SearchPage(items=items[:limit], has_more=more)

    @api.get("/search/facets", response_model=SearchFacets)
    def search_facets(db: sqlite3.Connection = Db) -> SearchFacets:
        kinds = [r["kind"] for r in db.execute("SELECT DISTINCT kind FROM message ORDER BY kind")]
        convs = db.execute("SELECT id, title, platform FROM conversation ORDER BY title COLLATE NOCASE").fetchall()
        return SearchFacets(kinds=kinds, conversations=[ConversationOut(**dict(c)) for c in convs])

    @api.get("/messages/{message_id}", response_model=MessageDetail)
    def message_detail(message_id: int, db: sqlite3.Connection = Db) -> MessageDetail:
        found = _messages(db, "WHERE m.id = ?", [message_id], 1)
        row = db.execute(
            """SELECT s.kind AS source_kind, s.path AS source_path, s.sha256 AS source_sha256,
                      p.file_path, p.record_id, p.raw_ts, p.raw_tz, p.sha256 AS file_sha256
               FROM message m JOIN provenance p ON p.id = m.provenance_id JOIN source s ON s.id = p.source_id
               WHERE m.id = ?""", (message_id,)).fetchone()
        if not found or row is None:
            raise HTTPException(404, "Message not found")
        meta = db.execute("SELECT * FROM email_meta WHERE message_id = ?", (message_id,)).fetchone()
        email = EmailMetaOut(
            subject=meta["subject"], message_id=meta["message_id_hdr"], in_reply_to=meta["in_reply_to"], labels=meta["labels"],
            to=[AddressOut(**a) for a in json.loads(meta["to_json"])], cc=[AddressOut(**a) for a in json.loads(meta["cc_json"])]) if meta else None
        detail = MessageDetail(**found[0].model_dump(), provenance=ProvenanceOut(**dict(row)), email=email)
        for a in detail.attachments:
            if a.blob_sha256 and a.name != "eredeti.html":
                a.copies = dup.copies(db, a.blob_sha256)
        return detail

    @api.get("/browse", response_model=BrowseOut)
    def browse(path: str = Query("")) -> BrowseOut:
        """Lists a folder on this machine so evidence can be picked without typing its path. Read-only; never follows into an archive."""
        if not path:
            if os.name == "nt":
                drives = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
                return BrowseOut(path="", parent=None, entries=[BrowseEntry(name=d, path=d, is_dir=True) for d in drives])
            path = "/"
        folder = Path(path)
        if not folder.is_dir():
            raise HTTPException(400, "A megadott mappa nem létezik.")
        try:
            children = sorted(folder.iterdir(), key=lambda c: (not c.is_dir(), c.name.casefold()))
        except PermissionError:
            children = []
        entries = []
        for child in children:
            try:
                entries.append(BrowseEntry(name=child.name, path=str(child), is_dir=child.is_dir()))
            except OSError:
                continue  # a broken link or similar: skip rather than fail the whole listing
        parent = str(folder.parent) if folder.parent != folder else ("" if os.name == "nt" else None)
        return BrowseOut(path=str(folder), parent=parent, entries=entries)

    jobs: dict[str, ImportJob] = {}

    def job_out(job: ImportJob) -> ImportJobOut:
        result = None
        if job.result is not None:
            r = job.result
            result = ImportResultOut(
                importer=job.importer_kind, duplicate=r.duplicate, conversations=r.conversations, messages=r.messages,
                messages_skipped=r.messages_skipped, attachments_stored=r.attachments_stored,
                attachments_missing=r.attachments_missing, attachments_omitted=r.attachments_omitted, contacts=r.contacts, attachments_added=r.attachments_added,
                reactions=r.reactions)
        return ImportJobOut(id=job.id, status=job.status, paths=job.paths, error=job.error, result=result, stage=job.stage,
                            progress=dict(job.progress), backup_path=job.backup_path, persons=job.persons, persons_total=job.persons_total)

    def stage(job: ImportJob, name: str, counters: dict) -> None:
        job.stage = name
        if counters:
            job.progress = counters

    def run_import_job(job: ImportJob, importer, evidence: Evidence, owner_names: tuple[str, ...], backup: bool) -> None:
        """Runs on its own thread with its own write connection: sqlite connections may only be used by the thread that opened them."""
        try:
            local_case = Case(root=case.root, db=case.write_connection(), blobs=case.blobs, audit=case.audit)
            try:
                if backup:
                    stage(job, "hash", {})
                    if find_source(local_case.db, importer, evidence) is None:   # nothing will be written for a repeat
                        stage(job, "backup", {})
                        job.backup_path = str(backup_case(local_case, "import-elott", actor="import").path)
                job.result = ingest(local_case, importer, evidence, owner_names, progress=lambda n, c: stage(job, n, c))
                if not job.result.duplicate:
                    rows = local_case.db.execute(
                        """SELECT p.id, p.name, p.is_owner, COUNT(*) AS messages FROM message m
                           JOIN provenance pv ON pv.id = m.provenance_id JOIN person p ON p.id = m.person_id
                           WHERE pv.source_id = ? AND p.merged_into IS NULL GROUP BY p.id ORDER BY p.is_owner, messages DESC""",
                        (job.result.source_id,)).fetchall()
                    job.persons_total = len(rows)
                    job.persons = [ImportPersonOut(id=r["id"], name=r["name"], messages=r["messages"], is_owner=bool(r["is_owner"]))
                                   for r in rows[:30]]
            finally:
                local_case.db.close()
        except (PasswordRequired, WrongPassword):
            job.status = "password_required"
            return
        except Exception as error:  # noqa: BLE001 - reported to the UI, not a crash
            job.status = "error"
            job.error = str(error)
            return
        finally:
            evidence.close()
        job.status = "done"

    @api.post("/imports", response_model=ImportJobOut)
    def start_import(body: ImportIn) -> ImportJobOut:
        paths = [Path(p) for p in body.paths]
        missing = [str(p) for p in paths if not p.exists()]
        if missing:
            raise HTTPException(400, f"Nem található: {', '.join(missing)}")
        try:
            evidence = Evidence(*paths, password=body.password)
        except NotImplementedError as error:
            raise HTTPException(400, str(error)) from error
        if evidence.requires_password:
            evidence.close()
            return ImportJobOut(id="", status="password_required", paths=[str(p) for p in paths])
        try:
            importer = next((i for i in _importers(body.timezone) if i.detect(evidence)), None)
        except (PasswordRequired, WrongPassword):
            evidence.close()
            return ImportJobOut(id="", status="password_required", paths=[str(p) for p in paths])
        if importer is None:
            evidence.close()
            raise HTTPException(400, "Semelyik importáló sem ismeri fel ezt a mentést.")
        job = ImportJob(id=secrets.token_hex(8), status="running", paths=[str(p) for p in paths],
                         created_at=time.time(), importer_kind=importer.kind)
        jobs[job.id] = job
        threading.Thread(target=run_import_job, args=(job, importer, evidence, tuple(body.owner_names), body.backup), daemon=True).start()
        return job_out(job)

    @api.post("/imports/inspect", response_model=InspectOut)
    def inspect_import(body: InspectIn, db: sqlite3.Connection = Db) -> InspectOut:
        """What the chosen evidence is, before importing: read-only, and cheap (no hashing)."""
        paths = [Path(p) for p in body.paths if p.strip()]
        missing = [str(p) for p in paths if not p.exists()]
        if not paths or missing:
            return InspectOut(importer=None, files=0, size=0,
                              error=f"Nem található: {', '.join(missing)}" if missing else "Nincs megadott útvonal.")
        size = 0
        for p in paths:
            if p.is_file():
                size += p.stat().st_size
                continue
            for folder, _dirs, files in os.walk(p):
                for name in files:
                    try:
                        size += (Path(folder) / name).stat().st_size
                    except OSError:
                        pass
        try:
            evidence = Evidence(*paths, password=body.password)
        except (PasswordRequired, WrongPassword):
            return InspectOut(importer=None, files=0, size=size, requires_password=True)
        except (NotImplementedError, ValueError, OSError) as error:
            return InspectOut(importer=None, files=0, size=size, error=str(error))
        try:
            if evidence.requires_password:
                return InspectOut(importer=None, files=len(evidence.files), size=size, requires_password=True)
            try:
                importer = next((i for i in _importers("Europe/Budapest") if i.detect(evidence)), None)
            except (PasswordRequired, WrongPassword):
                return InspectOut(importer=None, files=len(evidence.files), size=size, requires_password=True)
            previously = importer is not None and db.execute(
                "SELECT 1 FROM source WHERE path = ? AND kind = ?", (evidence.label, importer.kind)).fetchone() is not None
            return InspectOut(importer=importer.kind if importer else None, files=len(evidence.files), size=size,
                              previously_imported=previously,
                              error="" if importer else "Semelyik importáló sem ismeri fel ezt a mentést.")
        finally:
            evidence.close()

    @api.post("/pick", response_model=PickOut)
    def pick(body: PickIn) -> PickOut:
        """Opens the system's file or folder picker (desktop window only) and returns what was chosen."""
        if picker is None:
            raise HTTPException(404, "A rendszer fájlválasztója csak az asztali ablakban érhető el.")
        return PickOut(paths=[str(p) for p in picker(body.mode)])

    @api.get("/imports", response_model=list[ImportJobOut])
    def list_imports() -> list[ImportJobOut]:
        return [job_out(j) for j in sorted(jobs.values(), key=lambda j: j.created_at, reverse=True)]

    @api.get("/imports/{job_id}", response_model=ImportJobOut)
    def get_import(job_id: str) -> ImportJobOut:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "Import job not found")
        return job_out(job)

    @api.get("/messages/{message_id}/original", response_model=OriginalHtmlOut)
    def message_original(message_id: int, db: sqlite3.Connection = Db) -> OriginalHtmlOut:
        """The HTML body of an e-mail, prepared for the sandboxed original view (see core/original_html.py)."""
        rows = db.execute(
            "SELECT name, mime, blob_sha256, content_id FROM attachment WHERE message_id = ? AND blob_sha256 IS NOT NULL ORDER BY id",
            (message_id,)).fetchall()
        parts = [r for r in rows if r["name"] == "eredeti.html" and r["mime"].startswith("text/html")]
        if not parts:
            raise HTTPException(404, "This message has no HTML original")
        images = [
            InlineImage(content_id=r["content_id"], name=r["name"], mime=r["mime"], data=case.blobs.path_for(r["blob_sha256"]).read_bytes())
            for r in rows if r["mime"].split(";")[0].strip().lower() in SAFE_IMAGE_TYPES and case.blobs.exists(r["blob_sha256"])]
        html = "<hr>".join(case.blobs.path_for(p["blob_sha256"]).read_bytes().decode("utf-8", "replace") for p in parts)
        prepared = prepare_original(html, images)
        return OriginalHtmlOut(html=prepared.html, inline_images=prepared.inline_images,
                               missing_inline=prepared.missing_inline, remote_blocked=prepared.remote_blocked)

    @api.get("/messages/{message_id}/thread", response_model=EmailThreadOut)
    def message_thread(message_id: int, db: sqlite3.Connection = Db) -> EmailThreadOut:
        """The reply tree of an e-mail from its headers only, with the missing links shown (see core/threads.py)."""
        thread = email_thread(db, message_id)
        if thread is None:
            raise HTTPException(404, "This message is not an e-mail")
        items = [ThreadItemOut(**{k: getattr(n, k) for k in ThreadItemOut.model_fields}) for n in thread.nodes]
        return EmailThreadOut(items=items, messages=thread.messages, missing=thread.missing, truncated=thread.truncated)

    @api.post("/reports", response_model=ReportOut)
    def create_report(body: ReportIn) -> ReportOut:
        db = case.read_connection()  # the report only reads the case; its own record goes to the audit log
        try:
            made = reports.create_report(case, db, body.person_id, from_ts=body.from_ts, to_ts=body.to_ts, platforms=body.platforms,
                                         direction=body.direction, attachments_only=body.attachments_only, marked_only=body.marked_only,
                                         embed_media=body.embed_media, include_notes=body.include_notes, person_ids=body.person_ids,
                                         keyword_list_id=body.keyword_list_id, keyword_term=body.keyword_term)
        except reports.ReportError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()
        logged = next(e for e in reversed(list(case.audit.entries())) if e.get("action") == "report.create")["details"]
        return ReportOut(file=made.path.name, sha256=made.sha256, size=made.size, created_at=made.created_at,
                         person_id=made.person_id, person=made.person_name, messages=made.messages,
                         from_ts=body.from_ts, to_ts=body.to_ts, filters=logged.get("filters", {}))

    @api.post("/exports", response_model=ExportOut)
    def create_export(body: ExportIn) -> ExportOut:
        """A view as a spreadsheet (CSV / Excel), with the same filters; saved in the case and logged (see core/export.py)."""
        db = case.read_connection()
        try:
            table, filters = _export_table(db, body)
            made = exports.create_export(case, db, table, body.format, kind=body.kind, filters=filters)
        except exports.ExportError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()
        return ExportOut(file=made.path.name, sha256=made.sha256, size=made.size, rows=made.rows, created_at=made.created_at,
                         kind=body.kind, title=table.title, format=body.format, filters=filters)

    def _person_names(db: sqlite3.Connection, ids: list[int]) -> str:
        return ", ".join(r[0] for r in db.execute(
            f"SELECT name FROM person WHERE id IN ({','.join('?' * len(ids))}) ORDER BY name", ids)) if ids else ""

    def _export_table(db: sqlite3.Connection, b: ExportIn) -> tuple:
        people = list(dict.fromkeys(([b.person_id] if b.person_id is not None else []) + b.person_ids))
        who = _person_names(db, people)
        if b.kind in ("timeline", "marks"):
            if b.kind == "timeline" and not people:
                raise exports.ExportError("Válassz személyt.")
            clauses, args = _timeline_filters(None, None, b.platforms, b.direction, b.attachments_only,
                                              b.marked_only or b.kind == "marks", people)
            if b.from_ts is not None:
                clauses.append("m.ts >= ?")
                args.append(b.from_ts)
            if b.to_ts is not None:
                clauses.append("m.ts < ?")
                args.append(b.to_ts)
            title = f"Idővonal – {who}" if b.kind == "timeline" else "Megjelölt üzenetek" + (f" – {who}" if who else "")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            filters = {"persons": who, "platforms": b.platforms, "direction": b.direction, "attachments_only": b.attachments_only,
                       "marked_only": b.marked_only, "from_ts": b.from_ts, "to_ts": b.to_ts}
            return exports.message_table(db, title, where, args), filters
        if b.kind == "search":
            clauses, args, extra_join, _ = _search_clauses(
                b.q, b.person_id, b.conversation_id, b.platform, b.direction, b.message_kind, b.from_ts, b.to_ts, b.has_attachment,
                b.attachment_name, b.attachment_mime, b.in_images, b.in_audio)
            if not clauses:
                raise exports.ExportError("Adj meg keresőszót vagy szűrőt.")
            filters = {"q": b.q, "in_images": b.in_images, "in_audio": b.in_audio, "person": who, "conversation_id": b.conversation_id, "platforms": b.platform, "direction": b.direction,
                       "message_kind": b.message_kind, "from_ts": b.from_ts, "to_ts": b.to_ts, "has_attachment": b.has_attachment,
                       "attachment_name": b.attachment_name, "attachment_mime": b.attachment_mime}
            title = f"Keresés – {b.q}" if b.q else "Keresési találatok"
            return exports.message_table(db, title, "WHERE " + " AND ".join(clauses), args, extra_join=extra_join), filters
        if b.kind == "keyword":
            if b.keyword_list_id is None:
                raise exports.ExportError("Válassz kulcsszólistát.")
            try:
                found = kw.run_list(db, b.keyword_list_id, term=b.term, person_id=b.person_id, limit=exports.MAX_ROWS)
                listed = kw.get_list(db, b.keyword_list_id)
            except kw.KeywordError as error:
                raise exports.ExportError(str(error)) from error
            ids = [h.message_id for h in found.items]
            extra, columns = exports.keyword_extra(found.items)
            where = f"WHERE m.id IN ({','.join(str(int(i)) for i in ids) or 'NULL'})"
            filters = {"keyword_list": listed.name, "term": b.term, "person": who, "terms": listed.term_list}
            return exports.message_table(db, f"Kulcsszavak – {listed.name}" + (f" – {b.term}" if b.term else ""), where, [],
                                         extra=extra, extra_columns=columns), filters
        if b.kind == "calls":
            page = call_page(db, person_ids=people or None, direction=b.call_direction, status=b.status, offset=0, limit=exports.MAX_ROWS)
            filters = {"persons": who, "direction": b.call_direction, "status": b.status}
            return exports.call_table(page.items, "Hívások" + (f" – {who}" if who else "")), filters
        if b.kind == "entities":
            from ..core.entities import KINDS
            found = _filter_entities(_entities(db), b.search, b.person_id)
            found = [e for e in found if (b.entity_kind is None or e.kind == b.entity_kind) and (b.currency is None or e.detail == b.currency)]
            filters = {"kind": KINDS.get(b.entity_kind or "", b.entity_kind), "currency": b.currency, "q": b.search, "person": who}
            title = "Kinyert adatok" + (f" – {KINDS.get(b.entity_kind, b.entity_kind)}" if b.entity_kind else "")
            return exports.entity_table(found, KINDS, title), filters
        if b.kind == "chronology":
            events = chrono.list_events(db, person_id=b.person_id, category=b.search or None)
            filters = {"person": who, "category": b.search}
            return exports.chronology_table(events, "Kronológia" + (f" – {who}" if who else "")), filters
        found = _filter_images(_images(db), b.search, b.person_id)
        found = [i for i in found if b.flag is None or b.flag in i.flags]
        filters = {"flag": b.flag, "q": b.search, "person": who}
        return exports.image_table(found, "Képek metaadatai"), filters

    @api.get("/chronology")
    def chronology(person_id: int | None = None, category: str | None = None, db: sqlite3.Connection = Db) -> dict:
        """The investigator's events in time order, with their messages and people (see core/chronology.py)."""
        return {"events": [asdict(e) for e in chrono.list_events(db, person_id=person_id, category=category)],
                "categories": chrono.categories(db), "total": db.execute("SELECT COUNT(*) FROM chronology_event WHERE deleted_at IS NULL").fetchone()[0]}

    def _chrono_write(work):
        db = case.write_connection()
        try:
            return work(db)
        except chrono.ChronologyError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    def _event_out(db: sqlite3.Connection, event_id: int) -> dict:
        found = chrono.list_events(db, event_ids=[event_id])
        if not found:
            raise HTTPException(404, "Nincs ilyen esemény.")
        return asdict(found[0])

    @api.post("/chronology")
    def add_event(body: ChronologyEventIn) -> dict:
        return _chrono_write(lambda db: _event_out(db, chrono.create_event(db, case.audit, chrono.EventIn(**body.model_dump()))))

    @api.post("/chronology/{event_id}/edit")
    def edit_event(event_id: int, body: ChronologyEventIn) -> dict:
        return _chrono_write(lambda db: _event_out(db, chrono.edit_event(db, case.audit, event_id, chrono.EventIn(**body.model_dump()))))

    @api.post("/chronology/{event_id}/delete", status_code=204)
    def delete_event(event_id: int) -> None:
        _chrono_write(lambda db: chrono.delete_event(db, case.audit, event_id))

    @api.get("/chronology/{event_id}/history")
    def event_history(event_id: int, db: sqlite3.Connection = Db) -> list[dict]:
        try:
            return chrono.event_history(db, event_id)
        except chrono.ChronologyError as error:
            raise HTTPException(404, str(error)) from error

    @api.get("/chronology/by-message/{message_id}")
    def events_of_message(message_id: int, db: sqlite3.Connection = Db) -> list[dict]:
        ids = chrono.events_of_messages(db, [message_id]).get(message_id, [])
        return [{"id": e.id, "title": e.title, "ts": e.ts, "precision": e.precision, "end_ts": e.end_ts}
                for e in chrono.list_events(db, event_ids=ids)] if ids else []

    @api.post("/chronology/report", response_model=ReportOut)
    def chronology_report(body: ChronologyReportIn) -> ReportOut:
        from ..core.chronology_report import create_chronology_report
        db = case.read_connection()
        try:
            made = create_chronology_report(case, db, person_id=body.person_id, category=body.category, event_ids=body.event_ids)
        except reports.ReportError as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()
        logged = next(e for e in reversed(list(case.audit.entries())) if e.get("action") == "report.create")["details"]
        return ReportOut(file=made.path.name, sha256=made.sha256, size=made.size, created_at=made.created_at, person_id=None,
                         person=logged.get("person", "Kronológia"), messages=made.messages, from_ts=None, to_ts=None, filters=logged.get("filters", {}))

    @api.get("/exports", response_model=list[ExportOut])
    def list_exports() -> list[ExportOut]:
        return [ExportOut(**vars(e)) for e in exports.list_exports(case)]

    def _export_file(name: str):
        try:
            return exports.export_path(case, name)
        except exports.ExportError as error:
            raise HTTPException(400, str(error)) from error
        except FileNotFoundError as error:
            raise HTTPException(404, "Nincs ilyen export.") from error

    @api.get("/exports/{name}/verify", response_model=ReportVerifyOut)
    def verify_export(name: str) -> ReportVerifyOut:
        _export_file(name)
        ok, logged, current = exports.verify_export(case, name)
        return ReportVerifyOut(file=name, ok=ok, logged_sha256=logged, current_sha256=current)

    @api.get("/exports/{name}")
    def download_export(name: str):
        return FileResponse(_export_file(name), media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})

    @api.get("/reports", response_model=list[ReportOut])
    def list_reports() -> list[ReportOut]:
        made = pdfs.logged_pdfs(case)
        out = []
        for r in reports.list_reports(case):
            pdf = made.get(r.file)
            if pdf is not None:
                pdf = {**pdf, "exists": (case.root / "reports" / pdf["file"]).is_file()}
            out.append(ReportOut(**vars(r), pdf=pdf))
        return out

    # the report builder: header and footer, drafts, the material picked for them (core/report_builder.py) ----------------
    def _layout_folder() -> Path:
        from ..paths import data_dir
        return data_dir()

    def _layout_out(db: sqlite3.Connection) -> dict:
        from ..core import report_layout as rl
        own = rl.read_case(db)
        title_default = case.root.name[:-len(".threadline")] if case.root.name.lower().endswith(".threadline") else case.root.name
        from ..core.casemeta import read_meta
        meta = read_meta(db, title_default)
        program = rl.read_global(_layout_folder())
        used = own if own is not None else program
        return {"program": program, "case": own, "fields": list(rl.FIELDS), "unknown": rl.unknown_fields(used),
                "sample": rl.values(used, meta, "Összefoglaló jelentés", int(time.time() * 1000))}

    @api.get("/report-layout")
    def report_layout_get(db: sqlite3.Connection = Db) -> dict:
        return _layout_out(db)

    @api.put("/report-layout")
    def report_layout_put(body: ReportLayoutIn, db: sqlite3.Connection = Db) -> dict:
        """The program's own header and footer (the user's folder, not the case): every case uses it unless it has its own."""
        from ..core import report_layout as rl
        rl.write_global(_layout_folder(), body.model_dump())
        return _layout_out(db)

    @api.put("/report-layout/case")
    def report_layout_case(body: CaseLayoutIn) -> dict:
        from ..core import report_layout as rl
        db = case.write_connection()
        rl.write_case(db, case.audit, body.layout.model_dump() if body.layout is not None else None)
        return _layout_out(db)

    def _builder(work):
        from ..core.report_builder import BuilderError
        db = case.write_connection()
        try:
            return work(db)
        except BuilderError as error:
            raise HTTPException(409, str(error)) from error

    @api.get("/report-drafts")
    def report_drafts(db: sqlite3.Connection = Db) -> dict:
        from ..core.report_builder import KINDS as ITEM_KINDS, catalog, list_drafts
        return {"drafts": list_drafts(db), "catalog": catalog(), "kinds": ITEM_KINDS}

    @api.post("/report-drafts")
    def report_draft_create(body: DraftIn) -> dict:
        from ..core.report_builder import DEFAULT_TITLE, create_draft, get_draft
        return _builder(lambda db: get_draft(db, create_draft(db, case.audit, body.title or DEFAULT_TITLE)))

    @api.get("/report-drafts/{draft_id}")
    def report_draft_get(draft_id: int) -> dict:
        from ..core.report_builder import get_draft
        return _builder(lambda db: get_draft(db, draft_id))

    @api.put("/report-drafts/{draft_id}")
    def report_draft_put(draft_id: int, body: DraftIn) -> dict:
        from ..core.report_builder import get_draft, update_draft
        return _builder(lambda db: (update_draft(db, case.audit, draft_id, title=body.title, sections=body.sections), get_draft(db, draft_id))[1])

    @api.delete("/report-drafts/{draft_id}")
    def report_draft_delete(draft_id: int) -> None:
        from ..core.report_builder import delete_draft
        _builder(lambda db: delete_draft(db, case.audit, draft_id))

    @api.post("/report-drafts/{draft_id}/items")
    def report_draft_add(draft_id: int, body: DraftItemsIn) -> dict:
        from ..core.report_builder import add_items
        return {"added": _builder(lambda db: add_items(db, case.audit, draft_id, [i.model_dump() for i in body.items]))}

    @api.patch("/report-drafts/{draft_id}/items/{item_id}")
    def report_draft_item_edit(draft_id: int, item_id: int, body: DraftItemEditIn) -> None:
        from ..core.report_builder import edit_item
        _builder(lambda db: edit_item(db, case.audit, draft_id, item_id, body.comment))

    @api.delete("/report-drafts/{draft_id}/items/{item_id}")
    def report_draft_item_remove(draft_id: int, item_id: int) -> None:
        from ..core.report_builder import remove_item
        _builder(lambda db: remove_item(db, case.audit, draft_id, item_id))

    @api.post("/report-drafts/{draft_id}/order")
    def report_draft_order(draft_id: int, body: DraftOrderIn) -> None:
        from ..core.report_builder import order_items
        _builder(lambda db: order_items(db, case.audit, draft_id, body.item_ids))

    @api.post("/report-drafts/{draft_id}/preview")
    def report_draft_preview(draft_id: int, body: DraftGenerateIn) -> dict:
        """The report as it would be made now – not saved, not logged; shown in a sandboxed frame (no scripts either way)."""
        import tempfile
        from ..core.report_builder import BuilderError, generate
        db = case.read_connection()
        try:
            with tempfile.TemporaryDirectory(prefix="threadline-preview-") as folder:
                made = generate(case, db, draft_id, _layout_folder(), embed_media=body.embed_media, entities=_entities(db),
                                preview_dir=Path(folder))
                return {"html": made.path.read_text(encoding="utf-8"), "size": made.size}
        except (reports.ReportError, BuilderError) as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()

    @api.post("/report-drafts/{draft_id}/generate", response_model=ReportOut)
    def report_draft_generate(draft_id: int, body: DraftGenerateIn) -> ReportOut:
        """The draft as one report file (logged like every report; PDF and checking as for the others)."""
        from ..core.report_builder import BuilderError, generate
        db = case.read_connection()
        try:
            made = generate(case, db, draft_id, _layout_folder(), embed_media=body.embed_media, entities=_entities(db))
        except (reports.ReportError, BuilderError) as error:
            raise HTTPException(409, str(error)) from error
        finally:
            db.close()
        return ReportOut(file=made.path.name, sha256=made.sha256, size=made.size, created_at=made.created_at, person_id=None,
                         person=made.person_name, messages=made.messages, from_ts=None, to_ts=None, filters={"composite": True})

    @api.get("/pdf/available")
    def pdf_available() -> dict:
        browser = pdfs.find_browser()
        return {"available": browser is not None, "browser": browser.name if browser else ""}

    @api.post("/reports/{name}/pdf")
    def make_pdf(name: str) -> dict:
        _report_file(name)
        try:
            made = pdfs.create_pdf(case, name)
        except reports.ReportError as error:
            raise HTTPException(409, str(error)) from error
        return {"file": made.file, "sha256": made.sha256, "size": made.size, "created_at": made.created_at, "exists": True}

    def _pdf_file(name: str):
        _report_file(name)
        try:
            return pdfs.pdf_path(case, name)
        except FileNotFoundError as error:
            raise HTTPException(404, "Ebből a jelentésből még nem készült PDF.") from error

    @api.get("/reports/{name}/pdf/verify", response_model=ReportVerifyOut)
    def verify_pdf(name: str) -> ReportVerifyOut:
        path = _pdf_file(name)
        ok, logged, current = pdfs.verify_pdf(case, name)
        return ReportVerifyOut(file=path.name, ok=ok, logged_sha256=logged, current_sha256=current)

    @api.get("/reports/{name}/pdf")
    def download_pdf(name: str):
        path = _pdf_file(name)
        return FileResponse(path, media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{path.name}"', "X-Content-Type-Options": "nosniff"})

    def _report_file(name: str):
        try:
            return reports.report_path(case, name)
        except reports.ReportError as error:
            raise HTTPException(400, str(error)) from error
        except FileNotFoundError as error:
            raise HTTPException(404, "Report not found") from error

    @api.get("/reports/{name}/verify", response_model=ReportVerifyOut)
    def verify_report(name: str) -> ReportVerifyOut:
        _report_file(name)
        ok, logged, current = reports.verify_report(case, name)
        return ReportVerifyOut(file=name, ok=ok, logged_sha256=logged, current_sha256=current)

    @api.get("/reports/{name}")
    def download_report(name: str):
        # Always a download, never rendered inside the app's origin.
        return FileResponse(_report_file(name), media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Security-Policy": "sandbox; default-src 'none'", "X-Content-Type-Options": "nosniff"})

    @api.post("/handovers")
    def handover_create(body: HandoverIn) -> dict:
        try:
            made = handovers.create_handover(case, body.reports, exports=body.exports, include_audit=body.include_audit, giver=body.giver,
                                             receiver=body.receiver, reference=body.reference, note=body.note)
        except handovers.HandoverError as error:
            raise HTTPException(409, str(error)) from error
        return asdict(made)

    @api.get("/handovers")
    def handover_list() -> list[dict]:
        return [asdict(h) for h in handovers.list_handovers(case)]

    def _handover_file(name: str) -> Path:
        try:
            return handovers.handover_path(case, name)
        except handovers.HandoverError as error:
            raise HTTPException(400, str(error)) from error
        except FileNotFoundError as error:
            raise HTTPException(404, "Nincs ilyen csomag.") from error

    @api.get("/handovers/{name}/verify")
    def handover_verify(name: str) -> dict:
        _handover_file(name)
        ok, logged, current = handovers.verify_handover(case, name)
        return {"file": name, "ok": ok, "logged_sha256": logged, "current_sha256": current}

    @api.get("/handovers/{name}")
    def handover_download(name: str):
        return FileResponse(_handover_file(name), media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})

    @api.get("/sources", response_model=list[SourceOut])
    def sources(db: sqlite3.Connection = Db) -> list[SourceOut]:
        from ..core.sources import last_checks
        checks = last_checks(case.audit)
        return [SourceOut(**dict(r), last_check=checks.get(r["id"])) for r in db.execute("SELECT * FROM source ORDER BY id")]

    @api.get("/sources/{source_id}/removal")
    def source_removal_preview(source_id: int, db: sqlite3.Connection = Db) -> dict:
        """What taking this source out of the case would remove (nothing changes)."""
        from ..core.source_removal import RemovalError, preview
        try:
            return asdict(preview(db, source_id))
        except RemovalError as error:
            raise HTTPException(404, str(error)) from error

    @api.post("/sources/{source_id}/remove")
    def source_remove(source_id: int, body: SourceRemoveIn) -> dict:
        """Takes a source that got into the case by mistake out of it – after a backup, in one transaction, logged
        (source.remove, with the reason). The evidence file itself is never touched."""
        from ..core.source_removal import RemovalError, remove_source
        if body.confirm != source_id:
            raise HTTPException(409, "A megerősítéshez a forrás számát kell megadni.")
        db = case.write_connection()
        try:
            if db.execute("SELECT 1 FROM source WHERE id = ?", (source_id,)).fetchone() is None:
                raise HTTPException(404, f"Nincs ilyen forrás: #{source_id}")
            made = backup_case(case, f"forras-{source_id}-torles-elott", actor="investigator")
            removed = remove_source(db, case.audit, source_id, body.reason)
        except RemovalError as error:
            raise HTTPException(409, str(error)) from error
        return {**asdict(removed), "backup": str(made.path)}

    @api.post("/sources/{source_id}/relocate")
    def source_relocate(source_id: int, body: SourceRelocateIn) -> dict:
        """The evidence's new place, accepted only for the very same evidence (its recorded SHA-256); logged."""
        from ..core.sources import RelocateError, relocate_source
        try:
            return relocate_source(case.write_connection(), case.audit, source_id, body.path)
        except RelocateError as error:
            raise HTTPException(409, str(error)) from error

    @api.post("/sources/{source_id}/verify")
    def verify_source(source_id: int) -> dict:
        """Hashes the evidence again and compares it with what the import recorded (see core/sources.py)."""
        from ..core.sources import verify_source as check
        db = case.read_connection()
        try:
            return asdict(check(db, case.audit, source_id))
        except ValueError as error:
            raise HTTPException(404, str(error)) from error
        finally:
            db.close()

    @api.get("/audit/verify", response_model=AuditVerify)
    def audit_verify() -> AuditVerify:
        result = case.audit.verify()
        raw = case.audit.path.read_bytes()
        return AuditVerify(ok=result.ok, entries=result.entries, error=result.error, bad_entry=result.bad_entry,
                           last_hash=result.last_hash, sha256=hashlib.sha256(raw).hexdigest(), size=len(raw))

    @api.get("/audit/entries")
    def audit_entries(action: str | None = None, from_ts: int | None = None, to_ts: int | None = None, q: str = "",
                      offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)) -> dict:
        """The log's entries, newest first, with Hungarian labels; filtered by action, time and words."""
        return asdict(audit_page(case.audit, action=action or None, from_ts=from_ts, to_ts=to_ts, q=q, offset=offset, limit=limit))

    @api.get("/audit/export")
    def audit_download():
        """The log unchanged plus a check sheet, zipped; the export itself is logged afterwards."""
        data, name, facts = audit_export(case.audit, case.root.name)
        case.audit.append("audit.export", {"file": name, **facts}, "investigator")
        return Response(data, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})

    @api.get("/attachments/{sha256}")
    def attachment(sha256: str, db: sqlite3.Connection = Db):
        row = db.execute("SELECT name, mime FROM attachment WHERE blob_sha256 = ? LIMIT 1", (sha256,)).fetchone()
        if row is None or len(sha256) != 64 or not case.blobs.exists(sha256):
            raise HTTPException(404, "Attachment not found")
        mime = effective_mime(row["mime"], row["name"])
        inline = mime in INLINE_TYPES
        name = (row["name"] or sha256).replace('"', "").replace("\r", "").replace("\n", "")
        ascii_name = name.encode("ascii", "replace").decode()
        disposition = f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
        return FileResponse(
            case.blobs.path_for(sha256), media_type=mime if inline else "application/octet-stream",
            headers={
                "Content-Disposition": disposition,
                "Content-Security-Policy": "sandbox; default-src 'none'",
                "X-Content-Type-Options": "nosniff",
            })

    app.include_router(api)
    if ui_dir and ui_dir.is_dir():
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")
    if warm:
        def warm_up() -> None:
            """After start, in the background: the slow first counts (extracted data, words, take-backs, image metadata, the
            start page), so the first visit of those pages is quick. Read-only; a failure here only means a slower first visit."""
            db = case.read_connection()
            try:
                steps = (overview, _entities, _terms_total, _unsent, terms_emerging, _images,
                         lambda d: ocr_overview(False, False, d), lambda d: speech_overview(False, False, d))
                for step in steps:
                    try:
                        step(db)
                    except Exception:  # noqa: BLE001 – a warm-up must never stop the program
                        pass
            finally:
                db.close()
        threading.Thread(target=warm_up, name="threadline-warm-up", daemon=True).start()
    return app


def new_token() -> str:
    return secrets.token_urlsafe(32)
