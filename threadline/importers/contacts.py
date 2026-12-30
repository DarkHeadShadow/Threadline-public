"""Contact files: vCard (.vcf) and Google Contacts CSV, e.g. a Google Takeout "Contacts" folder or a phone's exported address book.

This importer has no conversations: it only fills the address book, which explains phone-number-only accounts and feeds merge
suggestions (see core/identity.py). It never creates people.
"""

from __future__ import annotations

from collections.abc import Iterator

from .base import ContactRec, ConversationRec
from .evidence import Evidence, decode_text
from .vcard import looks_like_google_csv, parse_contacts_file


def contact_records(platform: str, name: str, cards) -> Iterator[ContactRec]:
    for card in cards:
        for phone in card.phones:
            yield ContactRec(platform, card.name, phone)
        for email in card.emails:
            yield ContactRec(platform, card.name, email, kind="email")


class ContactsImporter:
    kind = "contacts"

    @staticmethod
    def _files(evidence: Evidence) -> list[tuple[str, str]]:
        found = []
        for logical in evidence.files:
            lowered = logical.lower()
            if lowered.endswith(".vcf"):
                found.append((logical, "google" if "takeout" in lowered else "vcard"))
            elif lowered.endswith(".csv"):
                with evidence.open(logical) as handle:
                    if looks_like_google_csv(decode_text(handle.read(4096))):
                        found.append((logical, "google"))
        return found

    def detect(self, evidence: Evidence) -> bool:
        return bool(self._files(evidence))

    def iter_conversations(self, evidence: Evidence) -> Iterator[ConversationRec]:
        return iter(())

    def iter_contacts(self, evidence: Evidence) -> Iterator[ContactRec]:
        for logical, platform in self._files(evidence):
            yield from contact_records(platform, logical, parse_contacts_file(evidence.read(logical), logical))
