"""The actual 'work': checksum, optional thumbnail, signed result document."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
from dataclasses import dataclass
from typing import Any


@dataclass
class Result:
    checksum: str
    document: dict[str, Any]
    thumbnail_png: bytes | None


def process(data: bytes, content_type: str, signing_key: str) -> Result:
    checksum = hashlib.sha256(data).hexdigest()
    doc: dict[str, Any] = {"sha256": checksum, "size_bytes": len(data), "content_type": content_type}

    thumb = None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            doc["image"] = {"width": im.width, "height": im.height, "format": im.format}
            im.thumbnail((128, 128))
            buf = io.BytesIO()
            im.convert("RGBA").save(buf, format="PNG")
            thumb = buf.getvalue()
    except Exception:
        pass  # not an image: checksum only

    # Signed with the app secret so the worker proves it can read the secret store too.
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    doc["signature_hmac_sha256"] = hmac.new(signing_key.encode(), payload, hashlib.sha256).hexdigest()
    return Result(checksum=checksum, document=doc, thumbnail_png=thumb)
