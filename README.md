# {EG} DevBlog — `cms-core-api` (FastAPI + PostgreSQL)

API REST Nivel 2 (Richardson Maturity Model) construida con **FastAPI**, **SQLAlchemy 2.0**, **PostgreSQL** y **Alembic**.

Este repositorio contiene exclusivamente el backend (**`cms-core-api`**). El frontend estático del panel CMS vive en su repositorio independiente:

- **Frontend CMS**: [https://github.com/Z3K-Erick/cms-frontend](https://github.com/Z3K-Erick/cms-frontend)

## Estructura del proyecto

- `api/`: Código modular de la API (`main.py`, `config.py`, `database.py`, `models.py`, `schemas.py`, `utils.py`, `seed.py` y `routers/`).
- `alembic/` y `alembic.ini`: Migraciones de base de datos (`alembic upgrade head`).
- `Dockerfile`: Imagen multi-stage con usuario `non-root` (`appuser`), migraciones automáticas y `gunicorn` + `UvicornWorker`.
- `render.yaml`: Blueprint listo para desplegar `cms-core-db` (PostgreSQL) y `cms-core-api` (Docker) en Render.

## Endpoints principales

- **Salud**: `GET /health` (`200 OK` con estado del servicio y conexión a BD).
- **Documentación OpenAPI / Swagger**: `GET /docs`.
- **Contrato `cms-core-api`**:
  - `GET/POST /api/v1/templates`, `GET/PUT/DELETE /api/v1/templates/{template_id}`
  - `GET/POST /api/v1/documents`, `GET/PUT/DELETE /api/v1/documents/{document_id}`
  - `POST /api/v1/documents/{document_id}/transition` (`BORRADOR -> EN_REVISION -> PUBLICADO -> ARCHIVADO`)
  - `POST /api/v1/documents/{document_id}/submit-review` (`BORRADOR -> EN_REVISION`)
  - `POST /api/v1/documents/{document_id}/review-report` (callback de auditoría editorial)
  - `POST /api/v1/documents/{document_id}/publish` (validación de `metadata_contract` y congelación de plantilla)
  - `POST /api/v1/documents/{document_id}/publish-async` (`202 Accepted`)
  - `POST /api/v1/documents/{document_id}/archive` (`PUBLICADO -> ARCHIVADO`)
  - `GET /api/v1/documents/{document_id}/metrics` (`MetricSnapshot`)
  - `WS /api/v1/documents/{document_id}/live-preview` (sincronización en vivo)
- **Compatibilidad DevBlog**: `/proyectos`, `/ideas`, `/configuracion`, `/exportar` y telemetría (`/api/posts/{id}/view`, `/like`, `/api/analytics/summary`).

## Variables de entorno

Copia `.env.example` a `.env` y configura:

| Variable | Requerida en prod | Descripción |
| --- | --- | --- |
| `APP_ENV` | Sí (`production`) | Bloquea SQLite y oculta detalles internos de errores. |
| `DATABASE_URL` | Sí (PostgreSQL) | Cadena `postgresql+psycopg://...` (también normaliza `postgres://`). |
| `ALLOWED_ORIGINS` | Sí | Orígenes CORS separados por comas (sin `*`). |
| `PORT` | Automática en PaaS | Puerto HTTP dinámico (fallback `8001`). |
| `AUTO_SEED` | Opcional (`true`) | Inserta datos semilla solo si las tablas están vacías. |

## Ejecución y pruebas locales

```bash
pip install -r requirements-dev.txt
alembic upgrade head
python run.py
```

Pruebas automatizadas:

```bash
python -m pytest -v
```

## Despliegue en PaaS (Render / Railway)

Usa `render.yaml` o apunta tu servicio Docker al `Dockerfile` del repositorio con las variables `APP_ENV=production`, `DATABASE_URL` y `ALLOWED_ORIGINS`.
