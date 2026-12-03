"""
Router DevBlog (compatibilidad total con panel/dashboard.html y el blog estático),
migrado a SQLAlchemy para operar sobre PostgreSQL en producción.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import Configuracion, Idea, Publicacion
from api.schemas import (
    ConfiguracionSitioIn,
    ConfiguracionSitioOut,
    IdeaIn,
    IdeaOut,
    LikeRequest,
    PublicacionIn,
    PublicacionInterna,
    PublicacionOut,
    PublicacionPatch,
)
from api.seed import DEFAULT_SITE_CONFIG
from api.utils import (
    check_idempotency,
    clean_tags,
    compute_etag,
    generate_id,
    idea_to_dict,
    now_iso,
    post_to_dict,
    save_idempotency,
)

router = APIRouter()


@router.get("/saludo", tags=["Estado del Servicio"])
def saludar_servicio(response: Response):
    """Comprueba que el servidor ASGI y la API del Blog están activos."""
    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return {
        "servicio": "cms-blog-api",
        "estado": "activo",
        "mensaje": "API de {EG} DevBlog lista",
    }


@router.get("/verificar-cliente", tags=["Estado del Servicio"])
def verificar_cliente(
    x_cms_cliente: str = Header(default="Consola-Web-DevBlog"),
    user_agent: str = Header(default="Desconocido"),
):
    """Inspecciona y normaliza las cabeceras HTTP enviadas por el cliente o CMS."""
    return {
        "cliente_cms": x_cms_cliente,
        "agente_usuario": user_agent,
        "servicio": "DevBlog-API-v1",
    }


# ---------------------------------------------------------------------------
# Publicaciones / Proyectos
# ---------------------------------------------------------------------------
@router.get("/proyectos", response_model=List[PublicacionOut], tags=["Proyectos y Publicaciones"])
@router.get("/publicaciones", response_model=List[PublicacionOut], tags=["Proyectos y Publicaciones"])
def listar_proyectos(
    response: Response,
    estado: Optional[str] = Query(default=None, description="Filtrar por estado: publicado o borrador"),
    kind: Optional[str] = Query(default=None, description="Filtrar por categoría: Proyecto, Nota, Guía"),
    tag: Optional[str] = Query(default=None, description="Filtrar por etiqueta tecnológica"),
    q: Optional[str] = Query(default=None, description="Texto a buscar en título o contenido"),
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(Publicacion).order_by(Publicacion.date.desc())).all()
    items = [post_to_dict(r) for r in rows]

    if estado and estado.lower() not in ("todos", "all"):
        items = [p for p in items if p["status"].lower() == estado.lower()]
    if kind and kind.lower() not in ("todas", "todos", "all"):
        items = [p for p in items if p["kind"].lower() == kind.lower()]
    if tag and tag.lower() not in ("todos", "all"):
        items = [p for p in items if any(t.lower() == tag.lower() for t in p["tags"])]
    if q:
        term = q.strip().lower()
        items = [
            p
            for p in items
            if term in p["title"].lower()
            or term in p["content"].lower()
            or any(term in t.lower() for t in p["tags"])
        ]

    public_items = [PublicacionOut(**p).model_dump() for p in items]
    etag = compute_etag(public_items)
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})

    response.headers["ETag"] = etag
    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return [PublicacionInterna(**p) for p in items]


@router.get("/proyectos/buscar", response_model=List[PublicacionOut], tags=["Proyectos y Publicaciones"])
def buscar_proyectos(
    q: str = Query(default="", description="Palabra clave a buscar en título, extracto o etiquetas"),
    kind: Optional[str] = Query(default=None, description="Tipo de publicación: Proyecto, Nota o Guía"),
    estado: Optional[str] = Query(default=None, description="Estado: publicado o borrador"),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(Publicacion).order_by(Publicacion.date.desc())).all()
    items = [post_to_dict(r) for r in rows]
    if q.strip():
        term = q.strip().lower()
        items = [
            p
            for p in items
            if term in p["title"].lower()
            or term in p["content"].lower()
            or any(term in t.lower() for t in p["tags"])
        ]
    if kind:
        items = [p for p in items if p["kind"].lower() == kind.lower()]
    if estado:
        items = [p for p in items if p["status"].lower() == estado.lower()]
    return [PublicacionInterna(**p) for p in items]


@router.get("/proyectos/{id_}", response_model=PublicacionOut, tags=["Proyectos y Publicaciones"])
@router.get("/publicaciones/{id_}", response_model=PublicacionOut, tags=["Proyectos y Publicaciones"])
def obtener_proyecto_individual(
    id_: str,
    response: Response,
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    row = db.get(Publicacion, id_)
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La publicación con ID '{id_}' no existe.",
        )

    post_data = post_to_dict(row)
    etag = compute_etag(PublicacionOut(**post_data).model_dump())
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})

    response.headers["ETag"] = etag
    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return PublicacionInterna(**post_data)


@router.post(
    "/proyectos",
    response_model=PublicacionOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Proyectos y Publicaciones"],
)
@router.post(
    "/publicaciones",
    response_model=PublicacionOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Proyectos y Publicaciones"],
)
def crear_proyecto(
    datos: PublicacionIn,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
):
    cached = check_idempotency(db, idempotency_key, "POST", "/proyectos")
    if cached:
        return cached

    tags = clean_tags(datos.tags) or ["Proyecto"]
    timestamp = now_iso()
    new_id = generate_id("p")

    post = Publicacion(
        id=new_id,
        title=datos.title,
        kind=datos.kind,
        layout=datos.layout,
        content=datos.content,
        tags_json=json.dumps(tags, ensure_ascii=False),
        image=datos.image,
        status=datos.status,
        date=timestamp,
        updated_at=timestamp,
        views=0,
        likes=0,
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    post_data = post_to_dict(post)
    out_data = PublicacionOut(**post_data).model_dump()
    save_idempotency(db, idempotency_key, "POST", "/proyectos", status.HTTP_201_CREATED, out_data)

    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    response.headers["ETag"] = compute_etag(out_data)
    return PublicacionInterna(**post_data)


@router.post(
    "/proyectos/registro-simple",
    status_code=status.HTTP_201_CREATED,
    tags=["Proyectos y Publicaciones"],
)
def registrar_proyecto_simple(
    response: Response,
    title: str = Body(..., embed=True),
    content: str = Body(..., embed=True),
    kind: str = Body(default="Proyecto", embed=True),
    status_post: str = Body(default="borrador", alias="status", embed=True),
    db: Session = Depends(get_db),
):
    if len(title.strip()) < 3 or len(content.strip()) < 5:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="El título debe tener al menos 3 caracteres y el contenido al menos 5.",
        )
    timestamp = now_iso()
    new_id = generate_id("p")
    estado_valido = "borrador" if status_post == "borrador" else "publicado"
    kind_valido = kind if kind in ("Proyecto", "Nota", "Guía") else "Proyecto"

    post = Publicacion(
        id=new_id,
        title=title.strip(),
        kind=kind_valido,
        layout="side",
        content=content.strip(),
        tags_json=json.dumps([kind_valido], ensure_ascii=False),
        image="",
        status=estado_valido,
        date=timestamp,
        updated_at=timestamp,
        views=0,
        likes=0,
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return PublicacionOut(**post_to_dict(post))


@router.put("/proyectos/{id_}", response_model=PublicacionOut, tags=["Proyectos y Publicaciones"])
@router.put("/publicaciones/{id_}", response_model=PublicacionOut, tags=["Proyectos y Publicaciones"])
def actualizar_proyecto(
    id_: str,
    datos: PublicacionPatch,
    response: Response,
    db: Session = Depends(get_db),
):
    row = db.get(Publicacion, id_)
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La publicación con ID '{id_}' no existe.",
        )

    current = post_to_dict(row)
    row.title = datos.title.strip() if datos.title is not None else current["title"]
    row.content = datos.content.strip() if datos.content is not None else current["content"]
    row.kind = datos.kind if datos.kind is not None else current["kind"]
    row.layout = datos.layout if datos.layout is not None else current["layout"]
    next_tags = clean_tags(datos.tags) if datos.tags is not None else current["tags"]
    row.tags_json = json.dumps(next_tags or ["Proyecto"], ensure_ascii=False)
    row.image = datos.image if datos.image is not None else current["image"]
    row.status = datos.status if datos.status is not None else current["status"]
    row.updated_at = now_iso()

    db.commit()
    db.refresh(row)

    post_data = post_to_dict(row)
    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    response.headers["ETag"] = compute_etag(PublicacionOut(**post_data).model_dump())
    return PublicacionInterna(**post_data)


@router.delete("/proyectos/{id_}", tags=["Proyectos y Publicaciones"])
@router.delete("/publicaciones/{id_}", tags=["Proyectos y Publicaciones"])
def eliminar_proyecto(id_: str, response: Response, db: Session = Depends(get_db)):
    row = db.get(Publicacion, id_)
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La publicación con ID '{id_}' no existe o ya fue eliminada.",
        )
    title = row.title
    db.delete(row)
    db.commit()

    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return {
        "eliminado": True,
        "id": id_,
        "title": title,
        "mensaje": "Publicación eliminada correctamente.",
    }


# ---------------------------------------------------------------------------
# Telemetría y Métricas
# ---------------------------------------------------------------------------
@router.post("/api/posts/{id_}/view", tags=["Telemetría y Métricas"])
@router.post("/posts/{id_}/view", tags=["Telemetría y Métricas"])
@router.post("/api/proyectos/{id_}/view", tags=["Telemetría y Métricas"])
@router.post("/proyectos/{id_}/view", tags=["Telemetría y Métricas"])
@router.post("/api/publicaciones/{id_}/view", tags=["Telemetría y Métricas"])
@router.post("/publicaciones/{id_}/view", tags=["Telemetría y Métricas"])
def registrar_vista_post(id_: str, response: Response, db: Session = Depends(get_db)):
    row = db.get(Publicacion, id_)
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La publicación con ID '{id_}' no existe.",
        )
    row.views = int(row.views or 0) + 1
    db.commit()

    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return {
        "id": id_,
        "views": row.views,
        "likes": int(row.likes or 0),
        "total_views": row.views,
        "mensaje": "Vista registrada correctamente.",
    }


@router.post("/api/posts/{id_}/like", tags=["Telemetría y Métricas"])
@router.post("/posts/{id_}/like", tags=["Telemetría y Métricas"])
@router.post("/api/proyectos/{id_}/like", tags=["Telemetría y Métricas"])
@router.post("/proyectos/{id_}/like", tags=["Telemetría y Métricas"])
@router.post("/api/publicaciones/{id_}/like", tags=["Telemetría y Métricas"])
@router.post("/publicaciones/{id_}/like", tags=["Telemetría y Métricas"])
def registrar_like_post(
    id_: str,
    response: Response,
    body: Optional[LikeRequest] = None,
    action: Optional[str] = Query(default=None),
    liked: Optional[bool] = Query(default=None),
    toggle: Optional[bool] = Query(default=None),
    db: Session = Depends(get_db),
):
    req_action = body.action if body and body.action else action
    req_liked = body.liked if body and body.liked is not None else liked
    req_toggle = body.toggle if body and body.toggle is not None else toggle

    row = db.get(Publicacion, id_)
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La publicación con ID '{id_}' no existe.",
        )

    current_likes = int(row.likes or 0)
    if req_liked is False or req_action == "unlike":
        new_likes = max(0, current_likes - 1)
        is_liked = False
    elif req_liked is True or req_action == "like":
        new_likes = current_likes + 1
        is_liked = True
    elif req_toggle:
        if current_likes > 0:
            new_likes = current_likes - 1
            is_liked = False
        else:
            new_likes = 1
            is_liked = True
    else:
        new_likes = current_likes + 1
        is_liked = True

    row.likes = new_likes
    db.commit()

    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return {
        "id": id_,
        "likes": new_likes,
        "views": int(row.views or 0),
        "liked": is_liked,
        "total_likes": new_likes,
        "mensaje": "Like actualizado correctamente.",
    }


@router.get("/api/analytics/summary", tags=["Telemetría y Métricas"])
@router.get("/analytics/summary", tags=["Telemetría y Métricas"])
def obtener_resumen_analytics(response: Response, db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Publicacion).order_by(Publicacion.views.desc(), Publicacion.date.desc())
    ).all()
    all_posts = [post_to_dict(r) for r in rows]

    total_views = sum(p["views"] for p in all_posts)
    total_likes = sum(p["likes"] for p in all_posts)
    top_posts = [PublicacionOut(**p).model_dump() for p in all_posts[:5]]

    views_by_tag: Dict[str, int] = {}
    for p in all_posts:
        v = p["views"]
        for t in p.get("tags", []):
            clean_t = t.strip()
            if clean_t:
                views_by_tag[clean_t] = views_by_tag.get(clean_t, 0) + v

    payload = {
        "total_views": total_views,
        "total_likes": total_likes,
        "top_posts": top_posts,
        "views_by_tag": dict(sorted(views_by_tag.items(), key=lambda item: item[1], reverse=True)),
    }
    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    response.headers["ETag"] = compute_etag(payload)
    return payload


# ---------------------------------------------------------------------------
# Ideas
# ---------------------------------------------------------------------------
@router.get("/ideas", response_model=List[IdeaOut], tags=["Ideas"])
def listar_ideas(
    response: Response,
    if_none_match: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(Idea).order_by(Idea.date.desc())).all()
    items = [idea_to_dict(r) for r in rows]
    etag = compute_etag(items)
    if if_none_match and if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return items


@router.post("/ideas", response_model=IdeaOut, status_code=status.HTTP_201_CREATED, tags=["Ideas"])
def crear_idea(datos: IdeaIn, response: Response, db: Session = Depends(get_db)):
    ts = now_iso()
    idea = Idea(
        id=generate_id("idea"),
        title=datos.title,
        content=datos.content,
        tags_json=json.dumps(clean_tags(datos.tags), ensure_ascii=False),
        status=datos.status,
        date=ts,
        updated_at=ts,
    )
    db.add(idea)
    db.commit()
    db.refresh(idea)
    response.headers["X-CMS-Service"] = "DevBlog-API-v1"
    return idea_to_dict(idea)


@router.get("/ideas/{id_}", response_model=IdeaOut, tags=["Ideas"])
def obtener_idea(id_: str, response: Response, db: Session = Depends(get_db)):
    row = db.get(Idea, id_)
    if not row:
        raise HTTPException(status_code=404, detail=f"La idea con ID '{id_}' no existe.")
    item = idea_to_dict(row)
    response.headers["ETag"] = compute_etag(item)
    return item


@router.put("/ideas/{id_}", response_model=IdeaOut, tags=["Ideas"])
def reemplazar_idea(id_: str, datos: IdeaIn, db: Session = Depends(get_db)):
    row = db.get(Idea, id_)
    if not row:
        raise HTTPException(status_code=404, detail=f"La idea con ID '{id_}' no existe.")
    row.title = datos.title
    row.content = datos.content
    row.tags_json = json.dumps(clean_tags(datos.tags), ensure_ascii=False)
    row.status = datos.status
    row.updated_at = now_iso()
    db.commit()
    db.refresh(row)
    return idea_to_dict(row)


@router.delete("/ideas/{id_}", tags=["Ideas"])
def eliminar_idea(id_: str, db: Session = Depends(get_db)):
    row = db.get(Idea, id_)
    if not row:
        raise HTTPException(status_code=404, detail=f"La idea con ID '{id_}' no existe.")
    title = row.title
    db.delete(row)
    db.commit()
    return {"eliminado": True, "id": id_, "title": title}


# ---------------------------------------------------------------------------
# Configuración y Exportación
# ---------------------------------------------------------------------------
def _read_site_config(db: Session) -> Dict[str, Any]:
    row = db.get(Configuracion, "site_config")
    if not row:
        return dict(DEFAULT_SITE_CONFIG)
    data = json.loads(row.valor_json)
    return {
        "profile": {**DEFAULT_SITE_CONFIG["profile"], **(data.get("profile") or {})},
        "technologies": data.get("technologies") or list(DEFAULT_SITE_CONFIG["technologies"]),
        "projects": data.get("projects") or list(DEFAULT_SITE_CONFIG["projects"]),
        "avatar": data.get("avatar") or DEFAULT_SITE_CONFIG["avatar"],
    }


@router.get("/configuracion", response_model=ConfiguracionSitioOut, tags=["Perfil y Configuración"])
@router.get("/perfil", response_model=ConfiguracionSitioOut, tags=["Perfil y Configuración"])
def obtener_configuracion(response: Response, db: Session = Depends(get_db)):
    cfg = _read_site_config(db)
    response.headers["ETag"] = compute_etag(cfg)
    return cfg


@router.put("/configuracion", response_model=ConfiguracionSitioOut, tags=["Perfil y Configuración"])
@router.put("/perfil", response_model=ConfiguracionSitioOut, tags=["Perfil y Configuración"])
def actualizar_configuracion(
    datos: ConfiguracionSitioIn,
    response: Response,
    db: Session = Depends(get_db),
):
    current = _read_site_config(db)
    if datos.profile is not None:
        current["profile"] = datos.profile.model_dump()
    if datos.technologies is not None:
        current["technologies"] = clean_tags(datos.technologies)
    if datos.projects is not None:
        current["projects"] = [p.model_dump() for p in datos.projects]
    if datos.avatar is not None:
        current["avatar"] = datos.avatar or DEFAULT_SITE_CONFIG["avatar"]

    serialized = json.dumps(current, ensure_ascii=False)
    row = db.get(Configuracion, "site_config")
    if row:
        row.valor_json = serialized
        row.updated_at = now_iso()
    else:
        db.add(Configuracion(clave="site_config", valor_json=serialized, updated_at=now_iso()))
    db.commit()

    response.headers["ETag"] = compute_etag(current)
    return current


@router.get("/exportar", tags=["Exportación Pública"])
def exportar_contenido_publicado(response: Response, db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Publicacion)
        .where(Publicacion.status == "publicado")
        .order_by(Publicacion.date.desc())
    ).all()
    posts = [PublicacionOut(**post_to_dict(r)).model_dump() for r in rows]
    cfg = _read_site_config(db)
    payload = {
        "generado_en": now_iso(),
        "total_publicados": len(posts),
        "publicaciones": posts,
        "configuracion": cfg,
    }
    response.headers["ETag"] = compute_etag(payload)
    return payload
