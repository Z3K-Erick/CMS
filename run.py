"""
Script de inicio para {EG} DevBlog:
- Levanta la API REST del Blog en FastAPI + Uvicorn en http://127.0.0.1:8001
  (Documentación interactiva Swagger UI en http://127.0.0.1:8001/docs)
- Levanta el servidor web para el Blog (index.html) y el CMS (CMS/dashboard.html) en http://127.0.0.1:8080
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
import time
from pathlib import Path

import uvicorn

CMS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CMS_DIR.parent
HAS_PUBLIC_ROOT = (PROJECT_ROOT / "index.html").exists()
STATIC_DIR = PROJECT_ROOT if HAS_PUBLIC_ROOT else CMS_DIR

if str(CMS_DIR) not in sys.path:
    sys.path.insert(0, str(CMS_DIR))


def bind_static_server(preferred_port: int = 8080) -> tuple[socketserver.TCPServer, int]:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(STATIC_DIR))
    for port in range(preferred_port, preferred_port + 20):
        try:
            return socketserver.TCPServer(("127.0.0.1", port), handler), port
        except OSError:
            continue
    return socketserver.TCPServer(("127.0.0.1", 0), handler), 0


if __name__ == "__main__":
    httpd, static_port = bind_static_server(8080)
    static_port = httpd.server_address[1]
    cms_path = "CMS/dashboard.html" if HAS_PUBLIC_ROOT else "dashboard.html"
    print("=" * 72, flush=True)
    print("  {EG} DevBlog — API REST (FastAPI + SQLite) y Panel CMS", flush=True)
    print("=" * 72, flush=True)
    print("  • API REST del Blog:      http://127.0.0.1:8001", flush=True)
    print("  • Documentación OpenAPI:  http://127.0.0.1:8001/docs", flush=True)
    if HAS_PUBLIC_ROOT:
        print(f"  • Sitio Web (Feed):       http://127.0.0.1:{static_port}/index.html", flush=True)
    print(f"  • CMS (Dashboard Admin):  http://127.0.0.1:{static_port}/{cms_path}", flush=True)
    print("=" * 72, flush=True)

    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.3)

    uvicorn.run("api_blog:app", host="127.0.0.1", port=8001, reload=False)
