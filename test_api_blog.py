"""
Pruebas automatizadas de cms-core-api y compatibilidad DevBlog.
Cubre:
- GET /health (200 OK + estado de BD)
- Contrato cms-core-api: /api/v1/templates y /api/v1/documents
  (UUIDv7, metadata_contract, canvas_blocks, frozen_template, Idempotency-Key,
  transiciones BORRADOR -> EN_REVISION -> PUBLICADO -> ARCHIVADO,
  códigos 200, 201, 202, 204, 304, 404, 409, 422)
- CORS basado en ALLOWED_ORIGINS
- Compatibilidad completa con /proyectos, /ideas, /configuracion y telemetría
"""

from __future__ import annotations

import os
import tempfile
import uuid

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db.name}"
os.environ["ALLOWED_ORIGINS"] = "https://cms-panel.example.com,http://127.0.0.1:8080"

from fastapi.testclient import TestClient

from api.main import app, init_db

init_db()
client = TestClient(app)


# ---------------------------------------------------------------------------
# 1. Salud, CORS y OpenAPI
# ---------------------------------------------------------------------------
def test_00_health_endpoint_ok():
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
    assert body["service"] == "cms-core-api"


def test_00b_cors_por_entorno_sin_wildcard():
    r_allowed = client.options(
        "/health",
        headers={
            "Origin": "https://cms-panel.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r_allowed.status_code == 200
    assert r_allowed.headers.get("access-control-allow-origin") == "https://cms-panel.example.com"

    r_blocked = client.options(
        "/health",
        headers={
            "Origin": "https://origen-no-autorizado.invalid",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r_blocked.headers.get("access-control-allow-origin") is None


def test_00c_openapi_swagger_completo():
    r = client.get("/openapi.json")
    assert r.status_code == 200
    spec = r.json()
    assert "/health" in spec["paths"]
    assert "/api/v1/templates" in spec["paths"]
    assert "/api/v1/documents" in spec["paths"]
    assert "/api/v1/documents/{document_id}/transition" in spec["paths"]
    assert "/api/v1/documents/{document_id}/publish-async" in spec["paths"]
    assert "/api/v1/documents/{document_id}/submit-review" in spec["paths"]
    assert "/api/v1/documents/{document_id}/review-report" in spec["paths"]
    assert "/api/v1/documents/{document_id}/publish" in spec["paths"]
    assert "/api/v1/documents/{document_id}/archive" in spec["paths"]
    assert "/api/v1/documents/{document_id}/metrics" in spec["paths"]


# ---------------------------------------------------------------------------
# 2. Contrato cms-core-api: /api/v1/templates y /api/v1/documents
# ---------------------------------------------------------------------------
def test_cms_core_templates_y_documents_ciclo_completo():
    # Crear template con Idempotency-Key -> 201 + UUIDv7
    tpl_payload = {
        "name": "Caso de Estudio Técnico",
        "slug": "caso-estudio-tecnico",
        "description": "Plantilla para casos de arquitectura.",
        "metadata_contract": {
            "seo_title": {"type": "string", "required": True, "description": "Título SEO"},
            "reading_minutes": {"type": "number", "required": False, "default": 6},
        },
        "canvas_blocks": [
            {"id": "b1", "type": "heading", "data": {"level": 2, "text": "Contexto"}},
            {"id": "b2", "type": "paragraph", "data": {"text": "Descripción inicial."}},
        ],
    }
    headers = {"Idempotency-Key": "tpl-idem-001"}
    r1 = client.post("/api/v1/templates", json=tpl_payload, headers=headers)
    assert r1.status_code == 201
    tpl = r1.json()
    parsed_uuid = uuid.UUID(tpl["id"])
    assert parsed_uuid.version == 7

    # Replay idempotente
    r1_replay = client.post("/api/v1/templates", json=tpl_payload, headers=headers)
    assert r1_replay.status_code == 201
    assert r1_replay.headers.get("X-Idempotent-Replay") == "true"
    assert r1_replay.json()["id"] == tpl["id"]

    # Slug duplicado -> 409 Conflict
    r_dup = client.post("/api/v1/templates", json=tpl_payload)
    assert r_dup.status_code == 409

    # Crear documento sin metadato obligatorio -> 422
    r_bad_meta = client.post(
        "/api/v1/documents",
        json={
            "template_id": tpl["id"],
            "title": "Documento sin SEO",
            "metadata_values": {},
        },
    )
    assert r_bad_meta.status_code == 422

    # Crear documento válido -> 201 + UUIDv7 + frozen_template + BORRADOR
    doc_headers = {"Idempotency-Key": "doc-idem-001"}
    r_doc = client.post(
        "/api/v1/documents",
        json={
            "template_id": tpl["id"],
            "title": "Migración a PostgreSQL y Alembic",
            "slug": "migracion-postgresql-alembic",
            "metadata_values": {"seo_title": "Migración a PostgreSQL"},
        },
        headers=doc_headers,
    )
    assert r_doc.status_code == 201
    doc = r_doc.json()
    assert uuid.UUID(doc["id"]).version == 7
    assert doc["status"] == "BORRADOR"
    assert doc["metadata_values"]["reading_minutes"] == 6
    assert doc["frozen_template"]["template_id"] == tpl["id"]
    assert doc["frozen_template"]["version"] == 1

    # Verificar que el template existe y tiene el documento vinculado
    assert client.get(f"/api/v1/templates/{tpl['id']}").status_code == 200

    # Transición inválida BORRADOR -> PUBLICADO -> 409
    r_invalid = client.post(
        f"/api/v1/documents/{doc['id']}/transition",
        json={"target_status": "PUBLICADO"},
    )
    assert r_invalid.status_code == 409

    # Transición válida BORRADOR -> EN_REVISION -> 200
    r_rev = client.post(
        f"/api/v1/documents/{doc['id']}/transition",
        json={"target_status": "EN_REVISION", "reason": "Listo para revisión"},
    )
    assert r_rev.status_code == 200
    assert r_rev.json()["status"] == "EN_REVISION"

    # Publicación asíncrona 202 Accepted
    r_async = client.post(
        f"/api/v1/documents/{doc['id']}/publish-async",
        headers={"Idempotency-Key": "pub-async-001"},
    )
    assert r_async.status_code == 202
    assert r_async.json()["status"] == "ACCEPTED"
    assert r_async.json()["document_id"] == doc["id"]

    # Verificar que el documento quedó PUBLICADO tras la tarea en segundo plano
    r_after = client.get(f"/api/v1/documents/{doc['id']}")
    assert r_after.status_code == 200
    assert r_after.json()["status"] == "PUBLICADO"
    assert r_after.json()["published_at"] is not None

    # No se puede editar ni borrar un documento PUBLICADO -> 409
    assert client.put(f"/api/v1/documents/{doc['id']}", json={"title": "Cambio"}).status_code == 409
    assert client.delete(f"/api/v1/documents/{doc['id']}").status_code == 409

    # Transición PUBLICADO -> ARCHIVADO -> 200
    r_arch = client.post(
        f"/api/v1/documents/{doc['id']}/transition",
        json={"target_status": "ARCHIVADO"},
    )
    assert r_arch.status_code == 200
    assert r_arch.json()["status"] == "ARCHIVADO"

    # Un documento ARCHIVADO tampoco se puede eliminar físicamente -> 409 Conflict
    assert client.delete(f"/api/v1/documents/{doc['id']}").status_code == 409

    # Eliminar template -> 200 OK con reporte de reasignación híbrida
    r_del_tpl = client.delete(f"/api/v1/templates/{tpl['id']}")
    assert r_del_tpl.status_code == 200
    assert r_del_tpl.json()["deleted_template_id"] == tpl["id"]
    assert client.get(f"/api/v1/templates/{tpl['id']}").status_code == 404


# ---------------------------------------------------------------------------
# 3. Compatibilidad DevBlog (/proyectos, /ideas, /configuracion, telemetría)
# ---------------------------------------------------------------------------
def test_01_saludo_y_cabeceras_respuesta():
    r = client.get("/saludo")
    assert r.status_code == 200
    assert r.headers.get("X-CMS-Service") == "DevBlog-API-v1"
    assert r.json()["estado"] == "activo"


def test_02_verificar_cabeceras_header():
    r = client.get("/verificar-cliente", headers={"X-CMS-Cliente": "Dashboard-Erick"})
    assert r.status_code == 200
    assert r.json()["cliente_cms"] == "Dashboard-Erick"


def test_03_listar_proyectos_iniciales_y_etag():
    r = client.get("/proyectos")
    assert r.status_code == 200
    items = r.json()
    assert len(items) >= 1
    assert "autor_interno" not in items[0]
    etag = r.headers.get("ETag")
    assert etag is not None

    r_cache = client.get("/proyectos", headers={"If-None-Match": etag})
    assert r_cache.status_code == 304


def test_04_crear_proyecto_201_e_idempotencia():
    payload = {
        "title": "Implementación de API REST con FastAPI y PostgreSQL",
        "content": "Documentación paso a paso de la conexión entre el CMS y el blog.",
        "kind": "Proyecto",
        "layout": "side",
        "tags": ["FastAPI", "Python", "PostgreSQL"],
        "status": "publicado",
    }
    headers = {"Idempotency-Key": "idem-test-001"}
    r1 = client.post("/proyectos", json=payload, headers=headers)
    assert r1.status_code == 201
    creado = r1.json()
    assert creado["title"] == payload["title"]
    assert "autor_interno" not in creado

    r2 = client.post("/proyectos", json=payload, headers=headers)
    assert r2.status_code == 201
    assert r2.headers.get("X-Idempotent-Replay") == "true"
    assert r2.json()["id"] == creado["id"]


def test_05_obtener_proyecto_por_id_y_404():
    r_ok = client.get("/proyectos/proyecto-devblog")
    assert r_ok.status_code == 200
    assert r_ok.json()["id"] == "proyecto-devblog"

    r_404 = client.get("/proyectos/id-inexistente-999")
    assert r_404.status_code == 404


def test_06_buscar_con_parametros_de_consulta():
    r = client.get("/proyectos/buscar", params={"q": "FastAPI", "kind": "Proyecto"})
    assert r.status_code == 200
    assert len(r.json()) >= 1


def test_07_registro_simple_body_embed():
    r = client.post(
        "/proyectos/registro-simple",
        json={
            "title": "Nota rápida desde Body embed",
            "content": "Contenido de prueba enviado con Body(embed=True).",
            "kind": "Nota",
            "status": "borrador",
        },
    )
    assert r.status_code == 201
    assert r.json()["kind"] == "Nota"
    assert r.json()["status"] == "borrador"


def test_08_validacion_en_espanol_422():
    r = client.post("/proyectos", json={"title": "A", "content": ""})
    assert r.status_code == 422
    assert "errores" in r.json()


def test_09_actualizar_put_y_eliminar_delete_idempotente():
    r_create = client.post(
        "/proyectos",
        json={
            "title": "Post temporal para borrar",
            "content": "Contenido temporal para probar PUT y DELETE.",
            "kind": "Guía",
            "status": "borrador",
        },
    )
    post_id = r_create.json()["id"]

    r_put = client.put(
        f"/proyectos/{post_id}",
        json={"title": "Post actualizado con PUT", "status": "publicado"},
    )
    assert r_put.status_code == 200
    assert r_put.json()["title"] == "Post actualizado con PUT"
    assert r_put.json()["status"] == "publicado"

    r_del_1 = client.delete(f"/proyectos/{post_id}")
    assert r_del_1.status_code == 200
    assert r_del_1.json()["eliminado"] is True

    r_del_2 = client.delete(f"/proyectos/{post_id}")
    assert r_del_2.status_code == 404


def test_10_crud_ideas_y_configuracion():
    r_idea = client.post(
        "/ideas",
        json={"title": "Nueva idea de artículo", "content": "Hablar sobre modelos de madurez RMM."},
    )
    assert r_idea.status_code == 201
    idea_id = r_idea.json()["id"]

    r_list = client.get("/ideas")
    assert r_list.status_code == 200
    assert any(i["id"] == idea_id for i in r_list.json())

    assert client.delete(f"/ideas/{idea_id}").status_code == 200
    assert client.delete(f"/ideas/{idea_id}").status_code == 404

    r_cfg = client.get("/configuracion")
    assert r_cfg.status_code == 200
    assert r_cfg.json()["profile"]["name"] == "Erick"


def test_11_incrementar_vistas_post():
    r_init = client.get("/proyectos/proyecto-devblog")
    vistas_iniciales = r_init.json().get("views", 0)

    r_view1 = client.post("/api/posts/proyecto-devblog/view")
    assert r_view1.status_code == 200
    assert r_view1.json()["views"] == vistas_iniciales + 1

    r_view2 = client.post("/api/posts/proyecto-devblog/view")
    assert r_view2.status_code == 200
    assert r_view2.json()["views"] == vistas_iniciales + 2

    assert client.post("/api/posts/post-inexistente-xyz/view").status_code == 404


def test_12_toggle_likes_post():
    r_init = client.get("/proyectos/proyecto-devblog")
    likes_iniciales = r_init.json().get("likes", 0)

    r_like1 = client.post("/api/posts/proyecto-devblog/like")
    assert r_like1.status_code == 200
    assert r_like1.json()["likes"] == likes_iniciales + 1
    assert r_like1.json()["liked"] is True

    r_unlike = client.post("/api/posts/proyecto-devblog/like", json={"liked": False})
    assert r_unlike.status_code == 200
    assert r_unlike.json()["likes"] == likes_iniciales
    assert r_unlike.json()["liked"] is False

    assert client.post("/api/posts/post-inexistente-xyz/like").status_code == 404


def test_13_resumen_analytics_summary():
    r = client.get("/api/analytics/summary")
    assert r.status_code == 200
    data = r.json()
    assert "total_views" in data
    assert "total_likes" in data
    assert "top_posts" in data
    assert "views_by_tag" in data

    r_alias = client.get("/analytics/summary")
    assert r_alias.status_code == 200
    assert r_alias.json()["total_views"] == data["total_views"]


# ---------------------------------------------------------------------------
# 4. Endpoints exactos de Especificacion_API_CMS_Core_v1.pdf
# ---------------------------------------------------------------------------
def test_14_endpoints_especificacion_cms_core_v1():
    import pytest
    from starlette.websockets import WebSocketDisconnect

    # Crear plantilla base para las pruebas del ciclo editorial v1
    r_tpl = client.post(
        "/api/v1/templates",
        json={
            "name": "Plantilla Especificación CMS Core v1",
            "slug": "plantilla-spec-cms-v1",
            "description": "Plantilla para validar los 6 endpoints exactos.",
            "metadata_contract": {
                "seo_title": {"type": "string", "required": True},
                "reading_minutes": {"type": "number", "required": False, "default": 4},
            },
            "canvas_blocks": [],
        },
    )
    assert r_tpl.status_code == 201
    tpl = r_tpl.json()

    # Crear documento con canvas_blocks vacío
    r_doc = client.post(
        "/api/v1/documents",
        json={
            "template_id": tpl["id"],
            "title": "Documento Ciclo Editorial v1",
            "slug": "documento-ciclo-editorial-v1",
            "metadata_values": {"seo_title": "SEO Ciclo v1"},
            "canvas_blocks": [],
        },
    )
    assert r_doc.status_code == 201
    doc = r_doc.json()
    doc_id = doc["id"]

    # En BORRADOR: metrics -> 409, review-report -> 409, publish -> 409, archive -> 409
    assert client.get(f"/api/v1/documents/{doc_id}/metrics").status_code == 409
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/review-report",
            json={"report_id": "rep-early", "findings": [], "audited_at": "2026-12-03T10:00:00Z"},
        ).status_code
        == 409
    )
    assert client.post(f"/api/v1/documents/{doc_id}/publish", json={"override_review_warnings": False}).status_code == 409
    assert client.post(f"/api/v1/documents/{doc_id}/archive").status_code == 409

    # 1) submit-review con canvas_blocks vacío -> 422
    assert client.post(f"/api/v1/documents/{doc_id}/submit-review").status_code == 422

    # Agregar bloques y enviar a revisión -> 200 EN_REVISION
    r_upd = client.put(
        f"/api/v1/documents/{doc_id}",
        json={
            "canvas_blocks": [
                {"id": "blk-1", "type": "heading", "data": {"level": 2, "text": "Introducción"}},
                {"id": "blk-2", "type": "paragraph", "data": {"text": "Contenido listo para auditoría."}},
            ]
        },
    )
    assert r_upd.status_code == 200

    # WebSocket live-preview permitido en BORRADOR
    with client.websocket_connect(f"/api/v1/documents/{doc_id}/live-preview") as ws:
        initial = ws.receive_json()
        assert initial["event"] == "sync"
        assert initial["document_id"] == doc_id
        assert initial["status"] == "BORRADOR"

        ws.send_json({"title": "Título en vivo", "canvas_blocks": initial["canvas_blocks"]})
        updated = ws.receive_json()
        assert updated["event"] == "sync"
        assert updated["title"] == "Título en vivo"

    r_sub = client.post(f"/api/v1/documents/{doc_id}/submit-review")
    assert r_sub.status_code == 200
    assert r_sub.json()["status"] == "EN_REVISION"

    # Reintentar submit-review cuando ya está en EN_REVISION -> 409
    assert client.post(f"/api/v1/documents/{doc_id}/submit-review").status_code == 409
    # Metrics en EN_REVISION -> 409
    assert client.get(f"/api/v1/documents/{doc_id}/metrics").status_code == 409

    # 2) review-report en EN_REVISION -> 200
    r_rep = client.post(
        f"/api/v1/documents/{doc_id}/review-report",
        json={
            "report_id": "rep-audit-2026-01",
            "findings": [
                {"code": "META_DESC", "severity": "warning", "message": "Meta description recomendada."}
            ],
            "audited_at": "2026-12-03T10:15:00Z",
        },
    )
    assert r_rep.status_code == 200
    rep_body = r_rep.json()
    assert rep_body["report_id"] == "rep-audit-2026-01"
    assert len(rep_body["findings"]) == 1
    assert rep_body["audited_at"] == "2026-12-03T10:15:00Z"
    assert rep_body["has_warnings"] is True

    # 3) publish sin override_review_warnings habiendo advertencias -> 409
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/publish",
            json={"override_review_warnings": False},
        ).status_code
        == 409
    )

    # Actualizar contrato de plantilla con un campo obligatorio nuevo para validar 422 en publish
    r_tpl_upd = client.put(
        f"/api/v1/templates/{tpl['id']}",
        json={
            "metadata_contract": {
                "seo_title": {"type": "string", "required": True},
                "canonical_url": {"type": "string", "required": True},
                "reading_minutes": {"type": "number", "required": False, "default": 4},
            }
        },
    )
    assert r_tpl_upd.status_code == 200
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/publish",
            json={"override_review_warnings": True},
        ).status_code
        == 422
    )

    # Completar el metadato obligatorio y publicar con override_review_warnings=True -> 200 PUBLICADO
    r_fix_meta = client.put(
        f"/api/v1/documents/{doc_id}",
        json={
            "metadata_values": {
                "seo_title": "SEO Ciclo v1",
                "canonical_url": "https://blog.example.com/documento-ciclo-editorial-v1",
            }
        },
    )
    assert r_fix_meta.status_code == 200
    assert r_fix_meta.json()["status"] == "BORRADOR"

    # Reenviar a revisión antes de publicar tras corregir hallazgos
    assert client.post(f"/api/v1/documents/{doc_id}/submit-review").status_code == 200

    r_pub = client.post(
        f"/api/v1/documents/{doc_id}/publish",
        json={"override_review_warnings": True},
    )
    assert r_pub.status_code == 200
    pub_doc = r_pub.json()
    assert pub_doc["status"] == "PUBLICADO"
    assert pub_doc["published_at"] is not None
    assert pub_doc["frozen_template"]["version"] == r_tpl_upd.json()["version"]
    assert "canonical_url" in pub_doc["frozen_template"]["metadata_contract"]

    # 4) metrics en PUBLICADO -> 200 MetricSnapshot completo
    r_met = client.get(f"/api/v1/documents/{doc_id}/metrics")
    assert r_met.status_code == 200
    met = r_met.json()
    for field in (
        "views_total",
        "unique_visitors",
        "avg_dwell_time_sec",
        "bounce_rate_bp",
        "conversion_rate_bp",
        "ad_impressions",
        "post_lifecycle_stage",
    ):
        assert field in met
    assert met["post_lifecycle_stage"] in ("LAUNCH", "GROWTH", "EVERGREEN")

    # 5) archive en PUBLICADO -> 200 ARCHIVADO inmutable
    r_arch = client.post(f"/api/v1/documents/{doc_id}/archive")
    assert r_arch.status_code == 200
    assert r_arch.json()["status"] == "ARCHIVADO"

    # En ARCHIVADO: inmutable (PUT, archive, publish, submit-review, review-report -> 409)
    assert client.put(f"/api/v1/documents/{doc_id}", json={"title": "Intento edición"}).status_code == 409
    assert client.post(f"/api/v1/documents/{doc_id}/archive").status_code == 409
    assert client.post(f"/api/v1/documents/{doc_id}/publish", json={"override_review_warnings": True}).status_code == 409
    assert client.post(f"/api/v1/documents/{doc_id}/submit-review").status_code == 409

    # Metrics sigue disponible en ARCHIVADO con stage ARCHIVED
    r_met_arch = client.get(f"/api/v1/documents/{doc_id}/metrics")
    assert r_met_arch.status_code == 200
    assert r_met_arch.json()["post_lifecycle_stage"] == "ARCHIVED"

    # 6) WebSocket live-preview rechazado cuando está ARCHIVADO
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/api/v1/documents/{doc_id}/live-preview") as ws:
            ws.receive_json()
    assert exc_info.value.code == 1008

    # En ARCHIVADO: inmutable y no eliminable -> 409
    assert client.delete(f"/api/v1/documents/{doc_id}").status_code == 409

    # Limpieza de plantilla -> 200 OK
    r_del_tpl = client.delete(f"/api/v1/templates/{tpl['id']}")
    assert r_del_tpl.status_code == 200


def test_15_invariantes_templates_y_allow_published_edit():
    # Crear plantilla editable post-publicación (LANDING_CV) y otra fallback
    r_tpl_edit = client.post(
        "/api/v1/templates",
        json={
            "name": "Plantilla CV Editable",
            "slug": "plantilla-cv-editable",
            "target_type": "LANDING_CV",
            "allow_published_edit": True,
            "is_default": False,
            "metadata_contract": {"headline": {"type": "string", "required": True}},
        },
    )
    assert r_tpl_edit.status_code == 201
    tpl_edit = r_tpl_edit.json()
    assert tpl_edit["allow_published_edit"] is True
    assert tpl_edit["target_type"] == "LANDING_CV"

    # No se puede mutar target_type ni allow_published_edit -> 409
    assert (
        client.put(f"/api/v1/templates/{tpl_edit['id']}", json={"target_type": "DEV_BLOG"}).status_code
        == 409
    )
    assert (
        client.put(f"/api/v1/templates/{tpl_edit['id']}", json={"allow_published_edit": False}).status_code
        == 409
    )

    # Mismatch content_type vs target_type -> 422
    assert (
        client.post(
            "/api/v1/documents",
            json={
                "template_id": tpl_edit["id"],
                "title": "CV con tipo incorrecto",
                "content_type": "DEV_BLOG",
                "metadata_values": {"headline": "Backend Engineer"},
            },
        ).status_code
        == 422
    )

    # Crear documento LANDING_CV válido -> 201
    r_cv = client.post(
        "/api/v1/documents",
        json={
            "template_id": tpl_edit["id"],
            "title": "Curriculum Erick 2026",
            "slug": "cv-erick-2026",
            "content_type": "LANDING_CV",
            "metadata_values": {"headline": "Ingeniero Backend"},
            "canvas_blocks": [{"id": "b1", "type": "paragraph", "data": {"text": "Experiencia."}}],
        },
    )
    assert r_cv.status_code == 201
    cv_id = r_cv.json()["id"]

    # Enviar a revisión con Idempotency-Key -> 200 y replay
    r_sub1 = client.post(
        f"/api/v1/documents/{cv_id}/submit-review",
        headers={"Idempotency-Key": "sub-cv-001"},
    )
    assert r_sub1.status_code == 200
    r_sub2 = client.post(
        f"/api/v1/documents/{cv_id}/submit-review",
        headers={"Idempotency-Key": "sub-cv-001"},
    )
    assert r_sub2.status_code == 200
    assert r_sub2.headers.get("X-Idempotent-Replay") == "true"

    # Publicar con Idempotency-Key -> 200
    r_pub = client.post(
        f"/api/v1/documents/{cv_id}/publish",
        json={"override_review_warnings": False},
        headers={"Idempotency-Key": "pub-cv-001"},
    )
    assert r_pub.status_code == 200
    assert r_pub.json()["status"] == "PUBLICADO"
    assert r_pub.json()["frozen_template"]["allow_published_edit"] is True

    # Editar documento PUBLICADO cuando allow_published_edit=True -> 200 + recompilation_triggered=True
    r_edit_pub = client.put(
        f"/api/v1/documents/{cv_id}",
        json={"metadata_values": {"headline": "Senior Backend Engineer"}},
    )
    assert r_edit_pub.status_code == 200
    assert r_edit_pub.json()["recompilation_triggered"] is True

    # Crear borrador en plantilla editable y probar reasignación híbrida con fallback_template_id
    r_draft = client.post(
        "/api/v1/documents",
        json={
            "template_id": tpl_edit["id"],
            "title": "Borrador para reasignar",
            "slug": "borrador-para-reasignar",
            "content_type": "LANDING_CV",
            "metadata_values": {"headline": "Draft"},
        },
    )
    assert r_draft.status_code == 201
    draft_id = r_draft.json()["id"]

    # fallback_template_id inexistente -> 422
    assert (
        client.delete(
            f"/api/v1/templates/{tpl_edit['id']}",
            params={"fallback_template_id": "00000000-0000-7000-8000-000000000000"},
        ).status_code
        == 422
    )

    # Eliminar borrador -> 204
    assert client.delete(f"/api/v1/documents/{draft_id}").status_code == 204

    # Eliminar plantilla editable -> 200
    assert client.delete(f"/api/v1/templates/{tpl_edit['id']}").status_code == 200

    # Verificar que no se puede eliminar la última plantilla del sistema -> 409
    all_tpls = client.get("/api/v1/templates").json()
    assert len(all_tpls) >= 1
    while len(all_tpls) > 1:
        client.delete(f"/api/v1/templates/{all_tpls[-1]['id']}")
        all_tpls = client.get("/api/v1/templates").json()

    last_tpl = all_tpls[0]
    assert client.put(f"/api/v1/templates/{last_tpl['id']}", json={"is_default": False}).status_code == 422
    assert client.delete(f"/api/v1/templates/{last_tpl['id']}").status_code == 409


def test_15_style_config_en_documento_y_bloques():
    tpl = client.get("/api/v1/templates").json()[0]
    doc_payload = {
        "template_id": tpl["id"],
        "title": "Documento con Style Config",
        "slug": "documento-con-style-config",
        "content_type": tpl["target_type"],
        "metadata_values": {"seo_title": "Style Test", "headline": "Style Test"},
        "style_config": {"font_family": "serif", "font_size_px": 18},
        "canvas_blocks": [
            {
                "id": "blk-styled-1",
                "type": "paragraph",
                "data": {"text": "Texto con estilo"},
                "style_config": {"font_family": "monospace", "font_size_px": 15},
            }
        ],
    }
    r_create = client.post("/api/v1/documents", json=doc_payload)
    assert r_create.status_code == 201
    created = r_create.json()
    assert created["style_config"] == {"font_family": "serif", "font_size_px": 18}
    assert created["canvas_blocks"][0]["style_config"] == {"font_family": "monospace", "font_size_px": 15}

    doc_id = created["id"]
    r_update = client.put(
        f"/api/v1/documents/{doc_id}",
        json={
            "style_config": {"font_family": "sans-serif", "font_size_px": 20},
            "canvas_blocks": [
                {
                    "id": "blk-styled-1",
                    "type": "paragraph",
                    "data": {"text": "Texto actualizado"},
                    "style_config": {"font_family": "serif", "font_size_px": 16},
                }
            ],
        },
    )
    assert r_update.status_code == 200
    updated = r_update.json()
    assert updated["style_config"] == {"font_family": "sans-serif", "font_size_px": 20}
    assert updated["canvas_blocks"][0]["style_config"] == {"font_family": "serif", "font_size_px": 16}

    r_get = client.get(f"/api/v1/documents/{doc_id}")
    assert r_get.status_code == 200
    fetched = r_get.json()
    assert fetched["style_config"] == {"font_family": "sans-serif", "font_size_px": 20}
    assert fetched["canvas_blocks"][0]["style_config"] == {"font_family": "serif", "font_size_px": 16}

    assert client.delete(f"/api/v1/documents/{doc_id}").status_code == 204
