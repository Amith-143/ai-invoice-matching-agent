"""Pure-Python minimal PDF builders for offline Stage 4 PDF validation and grounding tests."""

from __future__ import annotations

import base64
import hashlib
import time
import zlib
from typing import Optional

_PDF_PADDING = bytes.fromhex(
    "28bf4e5e4e758a4164004e56fffa0108"
    "2e2e00b6d0683e802f0ca9fe6453697a"
)


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) % 256
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = j = 0
    for idx, byte in enumerate(data):
        i = (i + 1) % 256
        j = (j + s[i]) % 256
        s[i], s[j] = s[j], s[i]
        out[idx] = byte ^ s[(s[i] + s[j]) % 256]
    return bytes(out)


def _pdf_hex(data: bytes) -> str:
    return "<" + data.hex() + ">"


def build_text_pdf(
    pages_lines: list[list[str]],
    *,
    extra_catalog_entries: str = "",
    extra_trailer_entries: str = "",
    info_entries: Optional[dict[str, str]] = None,
    page_extra_entries: Optional[dict[int, str]] = None,
    extra_objects: Optional[list[bytes]] = None,
) -> bytes:
    """Construct a valid minimal multi-page text-extractable PDF with exact xref table."""
    objects: list[bytes] = []

    catalog_body = f"<< /Type /Catalog /Pages 2 0 R {extra_catalog_entries} >>".encode("latin1")
    objects.append(catalog_body)

    page_obj_nums: list[int] = []
    font_obj_num = 3 + len(pages_lines) * 2
    next_obj_num = font_obj_num + 1

    page_and_content_objs: list[bytes] = []
    for idx, lines in enumerate(pages_lines):
        page_num = 3 + idx * 2
        content_num = page_num + 1
        page_obj_nums.append(page_num)
        extra_pg = (page_extra_entries or {}).get(idx, "")

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_obj_num} 0 R >> >> "
            f"/Contents {content_num} 0 R {extra_pg} >>"
        ).encode("latin1")
        page_and_content_objs.append(page_dict)

        stream_cmds = ["BT", "/F1 10 Tf", "40 790 Td", "14 TL"]
        for line_idx, ln in enumerate(lines):
            escaped = _pdf_escape(ln)
            if line_idx == 0:
                stream_cmds.append(f"({escaped}) Tj")
            else:
                stream_cmds.append(f"T* ({escaped}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin1", errors="replace")
        content_obj = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin1")
            + stream_bytes
            + b"\nendstream"
        )
        page_and_content_objs.append(content_obj)

    kids_str = " ".join(f"{n} 0 R" for n in page_obj_nums)
    pages_body = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_nums)} >>".encode("latin1")
    objects.append(pages_body)
    objects.extend(page_and_content_objs)

    font_body = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects.append(font_body)

    if extra_objects:
        objects.extend(extra_objects)
        next_obj_num += len(extra_objects)

    info_ref = ""
    if info_entries:
        info_id = len(objects) + 1
        pairs = " ".join(f"/{k} ({_pdf_escape(v)})" for k, v in info_entries.items())
        objects.append(f"<< {pairs} >>".encode("latin1"))
        info_ref = f"/Info {info_id} 0 R"

    chunks: list[bytes] = [b"%PDF-1.4\n"]
    offsets: list[int] = [0]
    for obj_id, body in enumerate(objects, start=1):
        offsets.append(sum(len(c) for c in chunks))
        chunks.append(f"{obj_id} 0 obj\n".encode("latin1") + body + b"\nendobj\n")

    xref_offset = sum(len(c) for c in chunks)
    chunks.append(f"xref\n0 {len(objects) + 1}\n".encode("latin1"))
    chunks.append(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        chunks.append(f"{off:010d} 00000 n \n".encode("latin1"))

    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R {info_ref} {extra_trailer_entries} >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("latin1")
    chunks.append(trailer)
    return b"".join(chunks)


def build_rc4_encrypted_pdf(
    lines: list[str],
    *,
    user_password: str = "secret123",
    owner_password: str = "owner456",
) -> bytes:
    """Build a genuinely RC4 40-bit (Standard V=1, R=2) encrypted PDF file."""
    doc_id = b"DECCANRETAILID16"
    p_perm = -4  # standard flags int32 signed
    p_bytes = int(p_perm).to_bytes(4, "little", signed=True)

    def _pad(pwd: str) -> bytes:
        raw = pwd.encode("latin1")[:32]
        return raw + _PDF_PADDING[: 32 - len(raw)]

    owner_key_hash = hashlib.md5(_pad(owner_password)).digest()[:5]
    o_val = _rc4(owner_key_hash, _pad(user_password))

    enc_key = hashlib.md5(_pad(user_password) + o_val + p_bytes + doc_id).digest()[:5]
    u_val = _rc4(enc_key, _PDF_PADDING)

    def _obj_key(obj_id: int) -> bytes:
        h = hashlib.md5(enc_key + obj_id.to_bytes(3, "little") + b"\x00\x00").digest()
        return h[:10]

    stream_cmds = ["BT", "/F1 10 Tf", "40 790 Td", "14 TL"]
    for idx, ln in enumerate(lines):
        esc = _pdf_escape(ln)
        stream_cmds.append(f"({esc}) Tj" if idx == 0 else f"T* ({esc}) Tj")
    stream_cmds.append("ET")
    plain_stream = "\n".join(stream_cmds).encode("latin1")
    enc_stream = _rc4(_obj_key(4), plain_stream)

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(enc_stream)} >>\nstream\n".encode("latin1") + enc_stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Filter /Standard /V 1 /R 2 /O {_pdf_hex(o_val)} /U {_pdf_hex(u_val)} /P {p_perm} >>".encode("latin1"),
    ]

    chunks: list[bytes] = [b"%PDF-1.4\n"]
    offsets: list[int] = [0]
    for obj_id, body in enumerate(objects, start=1):
        offsets.append(sum(len(c) for c in chunks))
        chunks.append(f"{obj_id} 0 obj\n".encode("latin1") + body + b"\nendobj\n")

    xref_offset = sum(len(c) for c in chunks)
    chunks.append(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin1"))
    for off in offsets[1:]:
        chunks.append(f"{off:010d} 00000 n \n".encode("latin1"))
    chunks.append(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Encrypt 6 0 R /ID [{_pdf_hex(doc_id)} {_pdf_hex(doc_id)}] >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("latin1")
    )
    return b"".join(chunks)


def build_objstm_pdf(hidden_obj_body: bytes = b"<< /S /JavaScript /JS (app.alert(1)) >>") -> bytes:
    """Construct a minimal PDF 1.5 with an indirect object compressed inside an /ObjStm stream."""
    # Object 6 inside ObjStm (obj 5)
    compressed_inner = b"6 0 " + hidden_obj_body
    first_offset = 4
    compressed_bytes = zlib.compress(compressed_inner)

    content_stream = b"BT /F1 10 Tf 40 790 Td (TAX INVOICE Deccan Retail Test Page Text) Tj ET"
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 7 0 R >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        5: (
            f"<< /Type /ObjStm /N 1 /First {first_offset} /Filter /FlateDecode /Length {len(compressed_bytes)} >>\nstream\n".encode("latin1")
            + compressed_bytes
            + b"\nendstream"
        ),
        7: f"<< /Length {len(content_stream)} >>\nstream\n".encode("latin1") + content_stream + b"\nendstream",
    }

    # Note: Cross-reference stream (obj 8) indexes objects 0..8 including compressed type-2 entry for obj 6 in objstm 5 idx 0
    chunks: list[bytes] = [b"%PDF-1.5\n"]
    offsets: dict[int, int] = {}
    for obj_id in sorted(objects.keys()):
        offsets[obj_id] = sum(len(c) for c in chunks)
        chunks.append(f"{obj_id} 0 obj\n".encode("latin1") + objects[obj_id] + b"\nendobj\n")

    xref_stm_offset = sum(len(c) for c in chunks)
    offsets[8] = xref_stm_offset
    # W [1 4 2]: type (1B), field2 (4B), field3 (2B)
    entries = bytearray()
    entries += b"\x00" + (0).to_bytes(4, "big") + (65535).to_bytes(2, "big")  # 0 free
    for oid in (1, 2, 3, 4, 5):
        entries += b"\x01" + offsets[oid].to_bytes(4, "big") + (0).to_bytes(2, "big")
    entries += b"\x02" + (5).to_bytes(4, "big") + (0).to_bytes(2, "big")     # 6 inside ObjStm 5 index 0
    for oid in (7, 8):
        entries += b"\x01" + offsets[oid].to_bytes(4, "big") + (0).to_bytes(2, "big")

    xref_stream = (
        f"8 0 obj\n<< /Type /XRef /Size 9 /W [1 4 2] /Root 1 0 R /Length {len(entries)} >>\nstream\n".encode("latin1")
        + bytes(entries)
        + b"\nendstream\nendobj\n"
    )
    chunks.append(xref_stream)
    chunks.append(f"startxref\n{xref_stm_offset}\n%%EOF\n".encode("latin1"))
    return b"".join(chunks)


def build_scanned_image_only_pdf() -> bytes:
    """Construct a valid PDF containing an Image XObject and zero extractable text."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            b"/Resources << /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length 28 >>\nstream\nq 200 0 0 200 0 0 cm /Im1 Do Q\nendstream",
        (
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
            b"/ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\n"
            b"stream\n\xff\nendstream"
        ),
    ]
    chunks: list[bytes] = [b"%PDF-1.4\n"]
    offsets: list[int] = [0]
    for obj_id, body in enumerate(objects, start=1):
        offsets.append(sum(len(c) for c in chunks))
        chunks.append(f"{obj_id} 0 obj\n".encode("latin1") + body + b"\nendobj\n")
    xref_offset = sum(len(c) for c in chunks)
    chunks.append(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin1"))
    for off in offsets[1:]:
        chunks.append(f"{off:010d} 00000 n \n".encode("latin1"))
    chunks.append(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("latin1"))
    return b"".join(chunks)


def build_zero_page_pdf() -> bytes:
    """Construct a syntactically valid PDF with 0 pages."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [] /Count 0 >>",
    ]
    chunks: list[bytes] = [b"%PDF-1.4\n"]
    offsets: list[int] = [0]
    for obj_id, body in enumerate(objects, start=1):
        offsets.append(sum(len(c) for c in chunks))
        chunks.append(f"{obj_id} 0 obj\n".encode("latin1") + body + b"\nendobj\n")
    xref_offset = sum(len(c) for c in chunks)
    chunks.append(b"xref\n0 3\n0000000000 65535 f \n")
    for off in offsets[1:]:
        chunks.append(f"{off:010d} 00000 n \n".encode("latin1"))
    chunks.append(f"trailer\n<< /Size 3 /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("latin1"))
    return b"".join(chunks)


def build_bomb_stream_pdf(uncompressed_bytes: int = 10_000_000, *, ascii85_chain: bool = False) -> bytes:
    """Construct a small PDF wrapper carrying a compressed Flate or ASCII85+Flate bomb stream."""
    raw = b"A" * uncompressed_bytes
    compressed = zlib.compress(raw, level=9)
    if ascii85_chain:
        encoded = base64.a85encode(compressed) + b"~>"
        flt = "/Filter [/ASCII85Decode /FlateDecode]"
    else:
        encoded = compressed
        flt = "/Filter /FlateDecode"
    return (
        b"%PDF-1.4\n"
        + f"1 0 obj\n<< {flt} /Length {len(encoded)} >>\nstream\n".encode("latin1")
        + encoded
        + b"\nendstream\nendobj\n%%EOF\n"
    )


def blocked_pdf_worker(*_args, **_kwargs) -> None:
    """Spawn-safe top-level test worker that blocks indefinitely to exercise timeout termination."""
    time.sleep(30.0)


def crashing_pdf_worker(*_args, **_kwargs) -> None:
    """Spawn-safe top-level test worker that aborts abnormally without writing output."""
    raise RuntimeError("Simulated child PDF parser crash")
