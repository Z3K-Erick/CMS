"""
Datos semilla idempotentes para inicializar la base de datos en entornos nuevos.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.models import Configuracion, Idea, Publicacion, Template
from api.utils import generate_uuid7, now_iso

SEED_POSTS: List[Dict[str, Any]] = [
    {
        "id": "proyecto-devblog",
        "title": "Construyendo mi propio DevBlog: del diseño en Figma al código",
        "kind": "Proyecto",
        "layout": "side",
        "tags": ["HTML/CSS", "JavaScript", "UI/UX", "FastAPI"],
        "image": "assets/images/thumb-design.svg",
        "status": "publicado",
        "date": "2026-11-02T12:00:00",
        "updated_at": "2026-11-02T12:00:00",
        "views": 0,
        "likes": 0,
        "content": "\n".join(
            [
                "Este es el primer post oficial de mi DevBlog: una plataforma creada desde cero para documentar mis proyectos, prácticas y avances mientras estudio ingeniería.",
                "",
                "## 01. El diseño y la estructura",
                "",
                "Antes de programar definí en Figma las vistas principales sobre una paleta oscura en tonos slate e índigo, separando la lectura pública de mi panel privado de administración.",
                "",
                "- **Feed público:** donde cualquiera puede leer las publicaciones terminadas y filtrarlas por tecnología.",
                "- **Vista de lectura:** artículos completos con bloques de código, imágenes y tabla de contenido.",
                "- **Panel de administrador (CMS):** mi espacio privado conectado a la API REST en FastAPI para publicar avances, editar en caliente y gestionar entradas.",
                "",
                "## 02. Arquitectura con FastAPI, PostgreSQL y Maquetado Modular",
                "",
                "Para que el blog sea rápido y fácil de mantener, organicé los estilos mediante variables CSS y conecté la capa de datos a una API REST construida con FastAPI y SQLAlchemy.",
                "",
                "```js store.js",
                "// Crear una nueva publicación desde el CMS hacia la API",
                "Store.create({",
                '  title: "Nuevo avance del proyecto",',
                '  kind: "Proyecto",',
                '  tags: ["HTML/CSS", "JavaScript", "FastAPI"],',
                '  status: "publicado",',
                "});",
                "```",
                "",
                "> **LO QUE APRENDÍ:** Diseñar primero el contrato de la API REST y los componentes en Figma hace que conectar el CMS con el sitio público sea mucho más limpio y ordenado.",
                "",
                "## 03. Próximos pasos",
                "",
                "A partir de aquí iré subiendo mis siguientes prácticas, notas y proyectos directamente desde el panel de administración conectado a la API de este blog.",
            ]
        ),
    }
]

SEED_IDEAS: List[Dict[str, Any]] = [
    {
        "id": "idea-integracion-landing",
        "title": "Conectar portafolio profesional (Landing) con el mismo CMS",
        "content": "Diseñar el segundo servicio de la API para administrar certificaciones, eventos y habilidades desde un panel unificado.",
        "tags": ["FastAPI", "Python", "Arquitectura"],
        "status": "borrador",
        "date": "2026-11-03T10:00:00",
        "updated_at": "2026-11-03T10:00:00",
    }
]

DEFAULT_SITE_CONFIG: Dict[str, Any] = {
    "profile": {
        "name": "Erick",
        "role": "Estudiante de Ingeniería · Dev",
        "bio": "Estudiante de ingeniería construyendo proyectos web.",
        "location": "México",
        "githubUrl": "https://github.com/Z3K-Erick",
        "githubLabel": "GitHub",
    },
    "technologies": ["React", "UI/UX", "Python", "JavaScript", "HTML/CSS", "FastAPI"],
    "projects": [
        {
            "icon": "</>",
            "name": "DevBlog",
            "desc": "Maquetado + CMS y API REST en FastAPI",
        }
    ],
    "avatar": "assets/images/avatar.svg",
}


def seed_initial_data(db: Session) -> None:
    """Inserta datos iniciales solo si las tablas están vacías."""
    post_count = db.scalar(select(func.count()).select_from(Publicacion)) or 0
    if post_count == 0:
        for p in SEED_POSTS:
            db.add(
                Publicacion(
                    id=p["id"],
                    title=p["title"],
                    kind=p["kind"],
                    layout=p["layout"],
                    content=p["content"],
                    tags_json=json.dumps(p["tags"], ensure_ascii=False),
                    image=p["image"],
                    status=p["status"],
                    date=p["date"],
                    updated_at=p["updated_at"],
                    views=p.get("views", 0),
                    likes=p.get("likes", 0),
                )
            )

    idea_count = db.scalar(select(func.count()).select_from(Idea)) or 0
    if idea_count == 0:
        for idea in SEED_IDEAS:
            db.add(
                Idea(
                    id=idea["id"],
                    title=idea["title"],
                    content=idea["content"],
                    tags_json=json.dumps(idea["tags"], ensure_ascii=False),
                    status=idea["status"],
                    date=idea["date"],
                    updated_at=idea["updated_at"],
                )
            )

    if db.get(Configuracion, "site_config") is None:
        db.add(
            Configuracion(
                clave="site_config",
                valor_json=json.dumps(DEFAULT_SITE_CONFIG, ensure_ascii=False),
                updated_at=now_iso(),
            )
        )

    tpl_count = db.scalar(select(func.count()).select_from(Template)) or 0
    if tpl_count == 0:
        ts = now_iso()
        db.add(
            Template(
                id=generate_uuid7(),
                name="Artículo Técnico DevBlog",
                slug="articulo-tecnico-devblog",
                description="Plantilla base para artículos técnicos y proyectos del CMS.",
                target_type="DEV_BLOG",
                is_default=True,
                allow_published_edit=False,
                version=1,
                metadata_contract={
                    "seo_title": {
                        "type": "string",
                        "required": True,
                        "description": "Título SEO del artículo.",
                        "default": None,
                    },
                    "reading_minutes": {
                        "type": "number",
                        "required": False,
                        "description": "Tiempo estimado de lectura en minutos.",
                        "default": 5,
                    },
                },
                layout_structure={"regions": ["header", "main_canvas", "footer"]},
                canvas_blocks=[
                    {"id": "blk-intro", "type": "heading", "data": {"level": 2, "text": "Introducción"}},
                    {"id": "blk-body", "type": "paragraph", "data": {"text": "Desarrollo del contenido."}},
                ],
                is_active=True,
                created_at=ts,
                updated_at=ts,
            )
        )

    db.commit()
