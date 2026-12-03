"""
Utilidades transversales: generación de UUIDv7 (RFC 9562), normalización,
cálculo de ETag, extractos, tiempo de lectura e idempotencia persistente.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from api.models import Idempotencia, Idea, Publicacion

SERVICE_HEADER_VALUE = "cms-core-api/2.0"
IDEMPOTENCY_TTL_SECONDS = 86400


def now_iso() -> str:
    """Devuelve timestamp UTC ISO-8601."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_uuid7() -> str:
    """
    Genera un identificador UUIDv7 conforme a RFC 9562 (ordenable por tiempo).
    Usa uuid.uuid7() nativo si está disponible (Python 3.14+), o implementación
    compatible para Python 3.11-3.13.
    """
    if hasattr(uuid, "uuid7"):
        return str(uuid.uuid7())

    unix_ts_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    rand_bytes = os.urandom(10)
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & ((1 << 62) - 1)

    value = (unix_ts_ms << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    return str(uuid.UUID(int=value))


def generate_id(prefix: str = "p") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFD", str(value or ""))
    ascii_text = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug or f"item-{uuid.uuid4().hex[:6]}"


def clean_tags(tags: Optional[List[str]]) -> List[str]:
    if not tags:
        return []
    seen = set()
    result = []
    for t in tags:
        clean = str(t).strip().lstrip("#")
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            result.append(clean)
    return result


def compute_read_time(content: str) -> str:
    words = [w for w in str(content or "").strip().split() if w]
    minutes = max(1, round(len(words) / 180))
    return f"{minutes} min de lectura"


def compute_excerpt(content: str, max_len: int = 175) -> str:
    text = str(content or "").replace("\r\n", "\n")
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
    blocks = [
        b.strip()
        for b in re.split(r"\n{2,}", text)
        if b.strip() and not re.match(r"^(#{1,3}\s|>|[-*]\s|\d+\.\s)", b.strip())
    ]
    first = blocks[0] if blocks else ""
    first = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", first)
    first = re.sub(r"[*_`]", "", first)
    first = re.sub(r"\s+", " ", first).strip()
    if len(first) <= max_len:
        return first
    cut = first.rfind(" ", 0, max_len)
    if cut == -1:
        cut = max_len
    return first[:cut].rstrip(",.;:") + "…"


def compute_etag(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:16]
    return f'"{digest}"'


def post_to_dict(row: Publicacion) -> Dict[str, Any]:
    tags = clean_tags(json.loads(row.tags_json or "[]"))
    content = row.content or ""
    kind = row.kind or "Proyecto"
    return {
        "id": row.id,
        "title": row.title,
        "kind": kind,
        "layout": row.layout or "side",
        "content": content,
        "tags": tags,
        "category": tags[0] if tags else "General",
        "image": row.image or "",
        "status": row.status or "publicado",
        "date": row.date,
        "updatedAt": row.updated_at,
        "views": int(row.views or 0),
        "likes": int(row.likes or 0),
        "excerpt": compute_excerpt(content),
        "readTime": compute_read_time(content),
        "autor_interno": "erick@devblog.com",
    }


def idea_to_dict(row: Idea) -> Dict[str, Any]:
    tags = clean_tags(json.loads(row.tags_json or "[]"))
    return {
        "id": row.id,
        "title": row.title,
        "content": row.content,
        "tags": tags,
        "status": row.status or "borrador",
        "date": row.date,
        "updatedAt": row.updated_at,
    }


def check_idempotency(
    db: Session,
    idem_key: Optional[str],
    method: str,
    path: str,
) -> Optional[JSONResponse]:
    """Recupera respuesta previa si existe una Idempotency-Key vigente."""
    if not idem_key:
        return None
    record = db.get(Idempotencia, idem_key)
    if not record:
        return None
    if (time.time() - record.created_at) >= IDEMPOTENCY_TTL_SECONDS:
        db.delete(record)
        db.commit()
        return None
    if record.method != method or record.path != path:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "La cabecera Idempotency-Key ya fue utilizada para otra operación.",
            },
        )
    return JSONResponse(
        status_code=record.status_code,
        content=json.loads(record.response_json),
        headers={
            "X-Idempotent-Replay": "true",
            "X-CMS-Service": "DevBlog-API-v1",
        },
    )


def save_idempotency(
    db: Session,
    idem_key: Optional[str],
    method: str,
    path: str,
    status_code: int,
    payload: Any,
) -> None:
    if not idem_key:
        return
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    existing = db.get(Idempotencia, idem_key)
    if existing:
        existing.method = method
        existing.path = path
        existing.status_code = status_code
        existing.response_json = serialized
        existing.created_at = time.time()
    else:
        db.add(
            Idempotencia(
                idem_key=idem_key,
                method=method,
                path=path,
                status_code=status_code,
                response_json=serialized,
                created_at=time.time(),
            )
        )
    db.commit()
