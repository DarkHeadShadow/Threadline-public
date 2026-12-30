"""Prepares a stored HTML e-mail body for the "original formatting" view.

The page shows the result in an <iframe sandbox srcdoc> (no scripts, no forms, no navigation, opaque origin).
This module adds a second, independent wall: a Content-Security-Policy <meta> as the first element, which lets
the document load nothing but inline styles and data: images. Inline "cid:" images are swapped for data: URLs of
the message's own attachments; everything remote stays blocked and is only counted, so tracking pixels never fire.
The stored original is never changed: this works on a copy, for display only.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from urllib.parse import unquote

# Raster images only: an SVG is a document with its own scripting surface.
SAFE_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}
MAX_INLINE_BYTES = 25 * 1024 * 1024    # all inline images of one message together

GUARD = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; '
    'font-src data:; base-uri \'none\'; form-action \'none\'">'
    '<meta name="referrer" content="no-referrer">'
)

_CID = re.compile(r"cid:([^\"'\s)>]+)", re.IGNORECASE)
# Resource references that would load from the network: src/background/poster/srcset/data attributes and CSS url()/@import.
_REMOTE = re.compile(
    r"""(?:\b(?:src|background|poster|srcset|data|lowsrc|dynsrc)\s*=\s*["']?\s*|url\(\s*["']?\s*|@import\s+["']?\s*)(?:https?:)?//""",
    re.IGNORECASE)


@dataclass
class InlineImage:
    content_id: str
    name: str
    mime: str
    data: bytes


@dataclass
class PreparedHtml:
    html: str
    inline_images: int = 0       # cid: references replaced with the attachment's image
    missing_inline: int = 0      # cid: references with no usable attachment (not in the export, not an image, too large)
    remote_blocked: int = 0      # network references left in place and blocked by the policy


def _find(cid: str, images: list[InlineImage]) -> InlineImage | None:
    key = cid.strip().strip("<>").lower()
    for image in images:
        if image.content_id and image.content_id.lower() == key:
            return image
    # Mail imported before Content-IDs were stored: a part without a file name was named "<cid>.<ext>".
    for image in images:
        name = image.name.lower()
        if name == key or name.rsplit(".", 1)[0] == key:
            return image
    return None


def prepare(html: str, images: list[InlineImage]) -> PreparedHtml:
    result = PreparedHtml(html="")
    budget = MAX_INLINE_BYTES
    cache: dict[str, str | None] = {}

    def swap(match: re.Match) -> str:
        nonlocal budget
        cid = unquote(match.group(1))
        if cid not in cache:
            image = _find(cid, images)
            mime = (image.mime.split(";")[0].strip().lower() if image else "")
            if image is None or mime not in SAFE_IMAGE_TYPES or len(image.data) > budget:
                cache[cid] = None
            else:
                budget -= len(image.data)
                cache[cid] = f"data:{mime};base64,{base64.b64encode(image.data).decode('ascii')}"
        if cache[cid] is None:
            result.missing_inline += 1
            return match.group(0)
        result.inline_images += 1
        return cache[cid]

    body = _CID.sub(swap, html)
    result.remote_blocked = len(_REMOTE.findall(body))
    # The guard must come first, but after a doctype: anything before it would switch the page to quirks mode.
    # A <meta> before <html>/<head> is placed into the head by the parser, so it governs everything after it.
    doctype = re.match(r"﻿?\s*<!doctype[^>]*>", body, re.IGNORECASE)
    cut = doctype.end() if doctype else 0
    result.html = body[:cut] + GUARD + body[cut:]
    return result
