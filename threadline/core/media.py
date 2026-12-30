"""What kind of media an attachment is, the type it is served with, and the key that lets <img>/<video> load it.

The stored `mime` is evidence and is never changed; these helpers only decide how the app shows the file.
"""

from __future__ import annotations

import hashlib
import hmac
import mimetypes

# Types exporters write that browsers know under another name.
_ALIASES = {
    "audio/vnd.dlna.adts": "audio/aac",
    "audio/x-aac": "audio/aac",
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "audio/opus": "audio/ogg",
    "video/quicktime": "video/mp4",       # most phone .mov files are H.264 and play as mp4
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
}
_EXTRA_EXTENSIONS = {".opus": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".webp": "image/webp", ".heic": "image/heic"}

# Types a browser may show inline. Everything else (SVG, HTML, unknown) is delivered as a download in a sandbox.
INLINE_TYPES = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp",
    "video/mp4", "video/webm", "audio/mpeg", "audio/ogg", "audio/mp4", "audio/aac", "audio/wav", "audio/webm",
    "application/pdf",
}

KINDS = ("image", "video", "audio", "document", "missing")


def effective_mime(mime: str, name: str) -> str:
    """The type to serve and to decide the preview by: the stored one, cleaned, or guessed from the name."""
    mime = (mime or "").split(";")[0].strip().lower()
    if not mime or mime == "application/octet-stream":
        ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        mime = _EXTRA_EXTENSIONS.get(ext) or mimetypes.guess_type(name)[0] or mime or "application/octet-stream"
    return _ALIASES.get(mime, mime)


def media_kind(mime: str, name: str, present: bool = True) -> str:
    """image / video / audio / document (everything else), or missing when the file is not in the evidence."""
    if not present:
        return "missing"
    mime = effective_mime(mime, name)
    # only what the app can actually show counts as an image (HEIC, TIFF, SVG are documents to download)
    if mime in INLINE_TYPES and mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    return "document"


def media_key(token: str) -> str:
    """A key derived from the session token that only opens attachments (GET), for URLs in <img>/<video>/<audio>,
    which cannot send the Authorization header. The session token itself never appears in a URL."""
    return hmac.new(token.encode(), b"threadline-media", hashlib.sha256).hexdigest()[:40]
