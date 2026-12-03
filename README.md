# {EG} DevBlog — `cms-core-api` (FastAPI + PostgreSQL) & Panel Estático

API REST Nivel 2 (Richardson Maturity Model) construida con **FastAPI**, **SQLAlchemy 2.0**, **PostgreSQL** y **Alembic**, separada del panel estático en `panel/`.

## Estructura del proyecto

- `api/`: Código modular de la API (`main.py`, `config.py`, `database.py`, `models.py`, `schemas.py`, `utils.py`, `seed.py` y `routers/`).
- `alembic/` y `alembic.ini`: Migraciones de base de datos (`alembic upgrade head`).
- `panel/`: Archivos estáticos del CMS (`dashboard.html`, `css/`, `js/`, `assets/`).
- `Dockerfile`: Imagen multi-stage con usuario `non-root` (`appuser`), migraciones automáticas y `gunicorn` + `UvicornWorker`.
- `render.yaml`: Blueprint listo para desplegar la API, PostgreSQL y el panel estático en Render.

## Endpoints principales

- **Salud**: `GET /health` (`200 OK` con estado del servicio y conexión a BD).
- **Documentación OpenAPI / Swagger**: `GET /docs`.
- **Contrato `cms-core-api`**:
  - `GET/POST /api/v1/templates`, `GET/PUT/DELETE /api/v1/templates/{template_id}`
  - `GET/POST /api/v1/documents`, `GET/PUT/DELETE /api/v1/documents/{document_id}`
  - `POST /api/v1/documents/{document_id}/transition` (`BORRADOR -> EN_REVISION -> PUBLICADO -> ARCHIVADO`)
  - `POST /api/v1/documents/{document_id}/publish-async` (`202 Accepted`)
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
pytest -v
```

## Despliegue en PaaS (Render / Railway)

1. **API + PostgreSQL**: Usa `render.yaml` o apunta tu servicio Docker al `Dockerfile` del repositorio con las variables `APP_ENV=production`, `DATABASE_URL` y `ALLOWED_ORIGINS`.
2. **Panel estático (`panel/`)**: Despliega `panel/` como Static Site (Render Static Site, Vercel, Netlify o Cloudflare Pages) y define `window.CMS_API_URL = "https://tu-api.onrender.com"` antes de cargar `js/store.js`.
