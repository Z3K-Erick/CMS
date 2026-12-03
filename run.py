"""
Script de inicio local para {EG} DevBlog / cms-core-api:
- Levanta la API REST (FastAPI + Uvicorn) leyendo el puerto desde $PORT (fallback 8001).
  Swagger UI disponible en http://127.0.0.1:<PORT>/docs y salud en /health.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn

CMS_DIR = Path(__file__).resolve().parent

if str(CMS_DIR) not in sys.path:
    sys.path.insert(0, str(CMS_DIR))


if __name__ == "__main__":
    api_port = int(os.environ.get("PORT", "8001"))

    print("=" * 72, flush=True)
    print("  {EG} DevBlog — cms-core-api (FastAPI)", flush=True)
    print("=" * 72, flush=True)
    print(f"  • API REST (cms-core-api): http://127.0.0.1:{api_port}", flush=True)
    print(f"  • Health Check:            http://127.0.0.1:{api_port}/health", flush=True)
    print(f"  • Documentación OpenAPI:   http://127.0.0.1:{api_port}/docs", flush=True)
    print("=" * 72, flush=True)

    uvicorn.run("api.main:app", host="0.0.0.0", port=api_port, reload=False)
