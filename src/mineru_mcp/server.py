"""FastMCP server + entry point (stdio/HTTP)."""

import hmac
import ipaddress
import logging
import os
import sys
from importlib.metadata import version

import uvicorn
from fastmcp import FastMCP
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from .tools.health import mineru_health
from .tools.parse import parse_document
from .tools.tasks import get_task_result, get_task_status, submit_parse_task

# Sin version, FastMCP anuncia la suya en serverInfo del initialize.
mcp = FastMCP("mineru", version=version("mineru-mcp"))


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8202
MIN_AUTH_TOKEN_LEN = 32

logger = logging.getLogger(__name__)


class BearerAuthMiddleware(BaseHTTPMiddleware):
    """Exige `Authorization: Bearer <token>` en toda ruta HTTP (mcp, sse, health y 404 incluidos)."""

    def __init__(self, app, token: str):
        super().__init__(app)
        self._token = token.encode("utf-8")

    async def dispatch(self, request, call_next):
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(value.encode("utf-8"), self._token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _abort(message: str):
    print(message, file=sys.stderr)
    raise SystemExit(1)


def load_auth_token(host: str) -> str | None:
    """Lee MCP_AUTH_TOKEN. Fuera de loopback es obligatorio; nunca imprime su valor."""
    token = os.getenv("MCP_AUTH_TOKEN", "").strip()
    if not token:
        if not is_loopback(host):
            _abort(
                f"MCP_AUTH_TOKEN no está definido y MCP_HOST={host!r} no es loopback: "
                "el server HTTP no arranca sin autenticación."
            )
        logger.warning("MCP_AUTH_TOKEN no está definido: el server HTTP corre SIN autenticación (solo loopback).")
        return None
    if len(token) < MIN_AUTH_TOKEN_LEN:
        _abort(f"MCP_AUTH_TOKEN debe tener al menos {MIN_AUTH_TOKEN_LEN} caracteres.")
    return token


def resolve_bind() -> tuple[str, int]:
    return os.getenv("MCP_HOST", DEFAULT_HOST), int(os.getenv("MCP_PORT", str(DEFAULT_PORT)))


def build_http_app(host: str):
    token = load_auth_token(host)
    app = mcp.http_app(stateless_http=True)
    if token:
        app.add_middleware(BearerAuthMiddleware, token=token)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


@mcp.tool(
    name="parse_document",
    description=(
        "Parsea un documento (PDF, DOCX, PPTX, XLSX, imagen) con MinerU y devuelve "
        "su contenido como Markdown estructurado (texto, tablas, fórmulas, títulos). "
        "Enviar el archivo con file_path (si ya vive en Pop!_OS) o file_base64+file_name "
        "(contenido, para callers remotos). backend=pipeline es el más rápido y usa "
        "~1.1GB de VRAM; hybrid-engine/vlm-engine usan ~4GB y dan mejor calidad. "
        "Todos piden la VRAM al GPU Broker si el host lo tiene (pausa llama-server "
        "y lo re-arranca al terminar). "
        "hybrid-engine + effort=high + image_analysis=true "
        "convierte figuras a diagramas Mermaid. Tiempo: 30-120s. Docs >50 páginas: "
        "preferir submit_parse_task."
    ),
)
async def _parse_document(
    file_path: str | None = None,
    file_base64: str | None = None,
    file_name: str | None = None,
    backend: str = "pipeline",
    effort: str = "medium",
    image_analysis: bool = False,
    parse_method: str = "auto",
    lang: str = "es",
    formula_enable: bool = True,
    table_enable: bool = True,
    start_page: int | None = None,
    end_page: int | None = None,
) -> str:
    return await parse_document(
        file_path=file_path,
        file_base64=file_base64,
        file_name=file_name,
        backend=backend,
        effort=effort,
        image_analysis=image_analysis,
        parse_method=parse_method,
        lang=lang,
        formula_enable=formula_enable,
        table_enable=table_enable,
        start_page=start_page,
        end_page=end_page,
    )


@mcp.tool(
    name="submit_parse_task",
    description=(
        "Envía un documento a MinerU para parseo ASÍNCRONO y devuelve un task_id. "
        "Usar para documentos grandes (>50 páginas). Mismos params de entrada que "
        "parse_document (file_path o file_base64+file_name). Luego get_task_status "
        "y get_task_result."
    ),
)
async def _submit_parse_task(
    file_path: str | None = None,
    file_base64: str | None = None,
    file_name: str | None = None,
    backend: str = "pipeline",
    effort: str = "medium",
    image_analysis: bool = False,
    parse_method: str = "auto",
    lang: str = "es",
    formula_enable: bool = True,
    table_enable: bool = True,
    start_page: int | None = None,
    end_page: int | None = None,
) -> str:
    return await submit_parse_task(
        file_path=file_path,
        file_base64=file_base64,
        file_name=file_name,
        backend=backend,
        effort=effort,
        image_analysis=image_analysis,
        parse_method=parse_method,
        lang=lang,
        formula_enable=formula_enable,
        table_enable=table_enable,
        start_page=start_page,
        end_page=end_page,
    )


@mcp.tool(
    name="get_task_status",
    description="Consulta el estado de una tarea asíncrona de MinerU (pending/processing/completed/failed).",
)
async def _get_task_status(task_id: str) -> str:
    return await get_task_status(task_id)


@mcp.tool(
    name="get_task_result",
    description="Obtiene el Markdown de una tarea asíncrona COMPLETADA (llamar después de que get_task_status devuelva 'completed').",
)
async def _get_task_result(task_id: str) -> str:
    return await get_task_result(task_id)


@mcp.tool(
    name="mineru_health",
    description="Verifica que MinerU esté disponible: versión, tareas en cola, workers activos.",
)
async def _mineru_health() -> str:
    return await mineru_health()


def main():
    use_stdio = "--stdio" in sys.argv or os.getenv("MCP_TRANSPORT") == "stdio"

    if use_stdio:
        mcp.run(transport="stdio")
    else:
        host, port = resolve_bind()
        uvicorn.run(build_http_app(host), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
