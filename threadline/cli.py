"""python -m threadline.cli import <case folder> <evidence> [--owner NAME ...] [--timezone Europe/Budapest]
python -m threadline.cli backfill-reactions <case folder> <evidence>   (reactions of evidence imported before they were stored)
python -m threadline.cli report <case folder> --person ID [--from 2024-01-01] [--to 2024-07-01] [--no-media]
python -m threadline.cli verify-report <case folder> <report file name>"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from .core.case import open_case
from .core.ingest import backfill_reactions, ingest
from .importers.contacts import ContactsImporter
from .importers.email import EmailImporter
from .importers.evidence import Evidence
from .importers.messenger import MessengerImporter
from .importers.telegram import TelegramImporter
from .importers.whatsapp import WhatsAppImporter


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="threadline.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="import evidence into a case (the evidence is only read)")
    imp.add_argument("case", type=Path)
    imp.add_argument("evidence", type=Path, nargs="+", help="one or more files/folders (e.g. every part of a split takeout)")
    imp.add_argument("--owner", action="append", default=[], help="a display name of the evidence owner; repeatable")
    imp.add_argument("--password", help="password of an encrypted container (Oxygen). Prefer the THREADLINE_PASSWORD variable or the prompt: arguments end up in the shell history")
    imp.add_argument("--timezone", default="Europe/Budapest", help="zone assumed for exports that carry none")
    fill = sub.add_parser("backfill-reactions", help="add the reactions of evidence that was imported before reactions were stored")
    fill.add_argument("case", type=Path)
    fill.add_argument("evidence", type=Path, nargs="+", help="the same file(s)/folder given to the original import")
    fill.add_argument("--password", help="password of an encrypted container; prefer THREADLINE_PASSWORD")
    fill.add_argument("--timezone", default="Europe/Budapest", help="the zone given to the original import")
    rep = sub.add_parser("report", help="write an investigation report (self-contained HTML) of one person's timeline")
    rep.add_argument("case", type=Path)
    rep.add_argument("--person", type=int, action="append", default=[],
                     help="person id (see the app, or the persons API); repeat it for a shared timeline; without it, --marked covers the whole case")
    rep.add_argument("--from", dest="date_from", help="first day included, YYYY-MM-DD, Europe/Budapest")
    rep.add_argument("--to", dest="date_to", help="last day included, YYYY-MM-DD, Europe/Budapest (as in the app)")
    rep.add_argument("--no-media", action="store_true", help="list attachments with their hashes only, do not embed them")
    rep.add_argument("--no-notes", action="store_true", help="leave the investigator notes out")
    rep.add_argument("--platform", action="append", default=[], help="only this channel (messenger, whatsapp, telegram, email, ...); repeatable")
    rep.add_argument("--direction", choices=["in", "out", "system"], help="only received / sent / system messages")
    rep.add_argument("--attachments-only", action="store_true", help="only messages with an attachment")
    rep.add_argument("--marked", action="store_true", help="only the messages marked in the app (all people when --person is not given)")
    rep.add_argument("--keywords", type=int, metavar="LIST_ID", help="only the hits of this keyword list, highlighted (all people when --person is not given)")
    rep.add_argument("--term", help="with --keywords: only this term of the list")
    ver = sub.add_parser("verify-report", help="check a report file against the SHA-256 the audit log recorded")
    ver.add_argument("case", type=Path)
    ver.add_argument("name", help="file name inside <case>/reports/")
    args = parser.parse_args(argv)

    if args.command in ("report", "verify-report"):
        return _report(args) if args.command == "report" else _verify_report(args)
    opened = _open_evidence(args)
    if isinstance(opened, int):
        return opened
    evidence, importer = opened
    if args.command == "backfill-reactions":
        return _backfill(args, evidence, importer)
    case = open_case(args.case, create=not args.case.exists())
    try:
        result = ingest(case, importer, evidence, tuple(args.owner))
    finally:
        case.close()
        evidence.close()
    if result.duplicate:
        print(f"Already imported (source #{result.source_id}); nothing changed.")
    else:
        print(f"{importer.kind}: {result.conversations} conversation(s), {result.messages} new message(s) "
              f"({result.messages_skipped} already present); attachments stored "
              f"{result.attachments_stored}, missing {result.attachments_missing}, omitted by the export {result.attachments_omitted}."
              + (f" Files added to earlier messages: {result.attachments_added}." if result.attachments_added else "")
              + (f" Reactions: {result.reactions}." if result.reactions else "")
              + (f" Address book: {result.contacts} new entr{'y' if result.contacts == 1 else 'ies'}." if result.contacts else ""))
    return 0


def _open_evidence(args):
    """(evidence, importer), or an exit code after printing why not."""
    password = args.password or os.environ.get("THREADLINE_PASSWORD")
    evidence = Evidence(*args.evidence, password=password)  # closed by the caller: spooled archive members are deleted
    if evidence.requires_password:
        if sys.stdin.isatty():
            evidence.close()
            evidence = Evidence(*args.evidence, password=getpass.getpass("A mentés titkosított. Jelszó: "))
        else:
            evidence.close()
            print("The container is encrypted. Give the password with --password, the THREADLINE_PASSWORD variable, or run interactively.")
            return 3
    importers = [WhatsAppImporter(args.timezone), MessengerImporter(), TelegramImporter(), EmailImporter(args.timezone), ContactsImporter()]
    importer = next((i for i in importers if i.detect(evidence)), None)
    if importer is None:
        evidence.close()
        print("No importer recognises this evidence.")
        return 2
    return evidence, importer


def _backfill(args, evidence, importer) -> int:
    if not (args.case / "threadline.db").exists():
        evidence.close()
        print(f"No case at {args.case}.")
        return 2
    case = open_case(args.case)
    try:
        result = backfill_reactions(case, importer, evidence)
    finally:
        case.close()
        evidence.close()
    if result.source_id is None:
        print("This evidence was not imported into the case (no source with the same SHA-256 / folder path). "
              "Import it first with: python -m threadline.cli import")
        return 4
    print(f"{importer.kind} (source #{result.source_id}): {result.reactions_added} reaction(s) added, "
          f"{result.reactions_present} already present; {result.messages_matched} message(s) matched"
          + (f", {result.messages_unmatched} not found in the case" if result.messages_unmatched else "") + ".")
    return 0


def _day_ms(value: str | None, next_day: bool = False) -> int | None:
    """Start of the day in Europe/Budapest as UTC ms; with next_day, the start of the following day (an exclusive end
    that includes the given day, also across a DST change)."""
    if not value:
        return None
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    day = datetime.strptime(value, "%Y-%m-%d") + (timedelta(days=1) if next_day else timedelta())
    return int(day.replace(tzinfo=ZoneInfo("Europe/Budapest")).timestamp() * 1000)


def _report(args) -> int:
    from .core.report import ReportError, create_report
    if not (args.case / "threadline.db").exists():
        print(f"No case at {args.case}.")
        return 2
    case = open_case(args.case)
    reader = case.read_connection()
    try:
        made = create_report(case, reader, None, person_ids=args.person, from_ts=_day_ms(args.date_from), to_ts=_day_ms(args.date_to, next_day=True),
                             platforms=args.platform, direction=args.direction, attachments_only=args.attachments_only,
                             marked_only=args.marked, keyword_list_id=args.keywords, keyword_term=args.term, embed_media=not args.no_media, include_notes=not args.no_notes, actor="cli")
    except ReportError as error:
        print(f"Nem készült jelentés: {error}")
        return 4
    finally:
        reader.close()
        case.close()
    print(f"Report: {made.path}")
    print(f"  {made.messages} message(s), {made.attachments} attachment(s) ({made.attachments_embedded} embedded), {made.size:,} bytes")
    print(f"  SHA-256 {made.sha256} (logged in the audit log)")
    return 0


def _verify_report(args) -> int:
    from .core.report import ReportError, verify_report
    case = open_case(args.case)
    try:
        ok, logged, current = verify_report(case, args.name)
    except (ReportError, FileNotFoundError) as error:
        print(f"Cannot verify: {error}")
        return 2
    finally:
        case.close()
    print("MATCH" if ok else "MISMATCH")
    print(f"  logged  {logged or '(not in the audit log)'}")
    print(f"  current {current}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
