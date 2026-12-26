"""Tests de autenticación bearer, bind y arranque del server HTTP."""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from mineru_mcp.server import (
    BearerAuthMiddleware,
    build_http_app,
    is_loopback,
    load_auth_token,
    resolve_bind,
)

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


async def dummy_endpoint(request):
    return PlainTextResponse("OK")


@pytest.fixture
def token():
    return secrets.token_urlsafe(32)


@pytest.fixture
def auth_app(token):
    app = Starlette(routes=[Route("/test", dummy_endpoint)])
    app.add_middleware(BearerAuthMiddleware, token=token)
    return app


def test_sin_header_401(auth_app):
    res = TestClient(auth_app).get("/test")
    assert res.status_code == 401
    assert res.json() == {"error": "unauthorized"}


def test_token_incorrecto_401(auth_app):
    res = TestClient(auth_app).get("/test", headers={"Authorization": f"Bearer {secrets.token_urlsafe(32)}"})
    assert res.status_code == 401


def test_esquema_distinto_a_bearer_401(auth_app, token):
    res = TestClient(auth_app).get("/test", headers={"Authorization": f"Basic {token}"})
    assert res.status_code == 401


def test_token_correcto_200(auth_app, token):
    res = TestClient(auth_app).get("/test", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.text == "OK"


def test_esquema_bearer_sin_distinguir_mayusculas(auth_app, token):
    res = TestClient(auth_app).get("/test", headers={"Authorization": f"bearer {token}"})
    assert res.status_code == 200


def test_ruta_inexistente_sin_token_401_no_404(auth_app):
    assert TestClient(auth_app).get("/no-existe").status_code == 401


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1", "localhost"])
def test_loopback(host):
    assert is_loopback(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.10", "100.81.227.7", "mineru.lan", ""])
def test_no_loopback(host):
    assert not is_loopback(host)


def test_bind_por_defecto_es_loopback(monkeypatch):
    monkeypatch.delenv("MCP_HOST", raising=False)
    monkeypatch.delenv("MCP_PORT", raising=False)
    assert resolve_bind() == ("127.0.0.1", 8202)


def test_bind_respeta_variables(monkeypatch):
    monkeypatch.setenv("MCP_HOST", "100.64.0.1")
    monkeypatch.setenv("MCP_PORT", "9999")
    assert resolve_bind() == ("100.64.0.1", 9999)


def test_fuera_de_loopback_sin_token_no_arranca(monkeypatch):
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    with pytest.raises(SystemExit) as exc:
        load_auth_token("0.0.0.0")
    assert exc.value.code == 1


def test_fuera_de_loopback_token_vacio_no_arranca(monkeypatch):
    monkeypatch.setenv("MCP_AUTH_TOKEN", "   ")
    with pytest.raises(SystemExit):
        load_auth_token("0.0.0.0")


def test_token_corto_no_arranca_ni_en_loopback(monkeypatch, capsys):
    corto = secrets.token_urlsafe(8)
    monkeypatch.setenv("MCP_AUTH_TOKEN", corto)
    with pytest.raises(SystemExit) as exc:
        load_auth_token("127.0.0.1")
    assert exc.value.code == 1
    assert corto not in capsys.readouterr().err


def test_loopback_sin_token_advierte(monkeypatch, caplog):
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    with caplog.at_level("WARNING"):
        assert load_auth_token("127.0.0.1") is None
    assert "MCP_AUTH_TOKEN" in caplog.text


def test_token_valido_se_devuelve_sin_espacios(monkeypatch, token):
    monkeypatch.setenv("MCP_AUTH_TOKEN", f"  {token}\n")
    assert load_auth_token("0.0.0.0") == token


def test_arranque_real_fuera_de_loopback_sin_token_sale_con_1():
    env = {k: v for k, v in os.environ.items() if k != "MCP_AUTH_TOKEN"}
    env.update(MCP_HOST="0.0.0.0", PYTHONPATH=str(Path(__file__).parents[1] / "src"))
    proc = subprocess.run(
        [sys.executable, "-m", "mineru_mcp.server"], check=False, env=env, capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 1
    assert "MCP_AUTH_TOKEN" in proc.stderr


def test_app_http_exige_bearer_en_mcp(monkeypatch, token):
    monkeypatch.setenv("MCP_AUTH_TOKEN", token)
    with TestClient(build_http_app("0.0.0.0")) as client:
        sin = client.post("/mcp", json=INITIALIZE, headers=MCP_HEADERS)
        mal = client.post(
            "/mcp", json=INITIALIZE, headers={**MCP_HEADERS, "Authorization": f"Bearer {secrets.token_urlsafe(32)}"}
        )
        bien = client.post("/mcp", json=INITIALIZE, headers={**MCP_HEADERS, "Authorization": f"Bearer {token}"})
        sse = client.get("/sse")
        health = client.get("/health")
    assert (sin.status_code, mal.status_code, bien.status_code) == (401, 401, 200)
    assert sse.status_code == 401
    assert health.status_code == 401
    assert token not in sin.text + mal.text


def test_preflight_cors_no_pide_token(monkeypatch, token):
    monkeypatch.setenv("MCP_AUTH_TOKEN", token)
    with TestClient(build_http_app("0.0.0.0")) as client:
        res = client.options(
            "/mcp", headers={"Origin": "http://example.test", "Access-Control-Request-Method": "POST"}
        )
    assert res.status_code == 200


async def test_server_info_reporta_version_del_paquete():
    from importlib.metadata import version

    from fastmcp import Client

    from mineru_mcp.server import mcp

    async with Client(mcp) as client:
        # FastMCP 4 negocia server/discover y ya no deja InitializeResult.
        result = client.initialize_result
        info = result.serverInfo if result else client.server_info
    assert info.name == "mineru"
    assert info.version == version("mineru-mcp")
