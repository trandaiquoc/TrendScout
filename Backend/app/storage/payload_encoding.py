"""Bounded JSON encoding for large, content-addressed source payloads."""

from __future__ import annotations

import zlib

_MAX_UNCOMPRESSED_BYTES = 30_000_000
_MAX_STORED_BYTES = 20_000_000


def encode_payload(raw: bytes) -> tuple[bytes, str | None]:
    if not isinstance(raw, bytes) or len(raw) > _MAX_UNCOMPRESSED_BYTES:
        raise ValueError("source payload exceeds its uncompressed size budget")
    compressed = zlib.compress(raw, level=6)
    if len(compressed) + 16 < len(raw):
        stored, compression = compressed, "zlib"
    else:
        stored, compression = raw, None
    if len(stored) > _MAX_STORED_BYTES:
        raise ValueError("source payload exceeds its stored size budget")
    return stored, compression


def decode_payload(stored: bytes, compression: str | None) -> bytes:
    if not isinstance(stored, bytes) or len(stored) > _MAX_STORED_BYTES:
        raise ValueError("source payload exceeds its stored size budget")
    if compression is None:
        decoded = stored
    elif compression == "zlib":
        try:
            decoder = zlib.decompressobj()
            decoded = decoder.decompress(stored, _MAX_UNCOMPRESSED_BYTES + 1)
            if len(decoded) > _MAX_UNCOMPRESSED_BYTES or decoder.unconsumed_tail:
                raise ValueError("source payload exceeds its uncompressed size budget")
            decoded += decoder.flush(_MAX_UNCOMPRESSED_BYTES + 1 - len(decoded))
            if (len(decoded) > _MAX_UNCOMPRESSED_BYTES or not decoder.eof
                    or decoder.unused_data or decoder.unconsumed_tail):
                raise ValueError("source payload compression envelope is invalid")
        except zlib.error:
            raise ValueError("source payload compression envelope is invalid") from None
    else:
        raise ValueError("source payload compression format is unsupported")
    if len(decoded) > _MAX_UNCOMPRESSED_BYTES:
        raise ValueError("source payload exceeds its uncompressed size budget")
    return decoded
