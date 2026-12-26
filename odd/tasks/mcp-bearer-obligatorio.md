# MCP HTTP: bearer obligatorio fuera de loopback (mineru-mcp)

## Objetivo
El servidor HTTP de mineru-mcp responde 401 a toda request sin bearer válido y no arranca fuera de loopback sin MCP_AUTH_TOKEN.
Replica el patrón de AgentPlatform PR 98 (commit 2d073e9); stdio y la lógica de las tools no cambian.

## Criterios de Aceptación
- [x] Con token configurado, cualquier ruta (el endpoint mcp, sse, health o una ruta inexistente) sin cabecera Authorization responde 401; con token incorrecto responde 401; con el correcto pasa (200 en initialize).
- [x] La comparación del token es de tiempo constante (hmac.compare_digest) y el esquema Bearer se acepta sin distinguir mayúsculas.
- [x] MCP_HOST por defecto pasa a 127.0.0.1; MCP_PORT conserva 8202.
- [x] MCP_HOST no loopback (incluye 0.0.0.0 y nombres no IP) sin token: el proceso termina con exit 1 y un mensaje que no imprime valores.
- [x] Token presente pero de menos de 32 caracteres: exit 1 en cualquier host.
- [x] En loopback sin token: arranca con una advertencia en el log.
- [x] El preflight CORS sigue resolviéndose antes de la autenticación y stdio no exige token.
- [x] README (es y en), SECURITY, CLIENTS, SERVER_SETUP, .env.example y Dockerfile documentan la variable, cómo generar el token y el header con la variable del cliente. Ningún token real en git.
- [x] Sin regresiones: la suite existente sigue en verde; audit de dependencias sin vulnerabilidades antes y después.

## Plan de Slices
1. Red: tests de auth (401 sin y con token malo, 200 con token bueno, ruta inexistente, health) y de resolución de bind y arranque (fail-closed, token corto, loopback sin token). Green: BearerAuthMiddleware con token inyectado y compare_digest, más load_auth_token, resolve_bind y build_http_app en server.py.
2. Documentación: README.md, README.en.md, SECURITY.md, docs/CLIENTS.md, docs/SERVER_SETUP.md, .env.example y comentario del Dockerfile.
3. Prueba real con uvicorn en puerto efímero: sin token 401, token malo 401, token bueno 200.

## Alcance de Archivos
- src/mineru_mcp/server.py
- tests/test_server.py
- README.md
- README.en.md
- SECURITY.md
- docs/CLIENTS.md
- docs/SERVER_SETUP.md
- .env.example
- Dockerfile
- CHANGELOG.md
- odd/tasks/mcp-bearer-obligatorio.md

## Evidencia de Pruebas
```bash
.venv/bin/python -m pytest -q
python3 ~/.hermes/skills/software-development/odd-protocol/scripts/odd_check.py gate --repo . --mode branch --base origin/master --kind fix --task odd/tasks/mcp-bearer-obligatorio.md
```
