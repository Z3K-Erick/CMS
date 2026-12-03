"""
Script de inicio local para {EG} DevBlog / cms-core-api:
- Levanta la API REST (FastAPI + Uvicorn) leyendo el puerto desde $PORT (fallback 8001).
  Swagger UI disponible en http://127.0.0.1:<PORT>/docs y salud en /health.
- Levanta un servidor estático para `panel/` (dashboard.html) en http://127.0.0.1:8080.
"""

from __future__ import annotations

import functools
import http.server
import os
import socketserver
import sys
import threading
import time
from pathlib import Path

import uvicorn

CMS_DIR = Path(__file__).resolve().parent
PANEL_DIR = CMS_DIR / "panel"

if str(CMS_DIR) not in sys.path:
    sys.path.insert(0, str(CMS_DIR))


def bind_static_server(preferred_port: int = 8080) -> tuple[socketserver.TCPServer, int]:
    static_dir = PANEL_DIR if PANEL_DIR.exists() else CMS_DIR
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(static_dir))
    for port in range(preferred_port, preferred_port + 20):
        try:
            return socketserver.TCPServer(("127.0.0.1", port), handler), port
        except OSError:
            continue
    return socketserver.TCPServer(("127.0.0.1", 0), handler), 0


if __name__ == "__main__":
    api_port = int(os.environ.get("PORT", "8001"))
    httpd, _ = bind_static_server(8080)
    static_port = httpd.server_address[1]

    print("=" * 72, flush=True)
    print("  {EG} DevBlog — cms-core-api (FastAPI) y Panel CMS estático", flush=True)
    print("=" * 72, flush=True)
    print(f"  • API REST (cms-core-api): http://127.0.0.1:{api_port}", flush=True)
    print(f"  • Health Check:            http://127.0.0.1:{api_port}/health", flush=True)
    print(f"  • Documentación OpenAPI:   http://127.0.0.1:{api_port}/docs", flush=True)
    print(f"  • Panel CMS (estático):    http://127.0.0.1:{static_port}/dashboard.html", flush=True)
    print("=" * 72, flush=True)

    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.3)

    uvicorn.run("api.main:app", host="0.0.0.0", port=api_port, reload=False)
