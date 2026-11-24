"""The interactive API documentation at /docs (PLAT-5), served with a pinned, integrity-checked Swagger UI.

FastAPI's default page loads `swagger-ui-dist@5` (a floating major version, no Subresource Integrity) from
a CDN onto the API's own origin, where a script could make same-origin writes. This page pins one exact
release and gives both assets an SRI hash, so a changed or compromised file is refused by the browser, and
sends a Content-Security-Policy that allows only those assets and this page's own inline script.

The hashes are sha384 of the files in the npm tarball swagger-ui-dist-<version>.tgz, which jsDelivr's
/npm/ path serves byte for byte. To upgrade: pick a release at least two weeks old, recompute with
`openssl dgst -sha384 -binary package/<file> | openssl base64 -A`, and update the three constants.
"""

from __future__ import annotations

import base64
import hashlib

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

SWAGGER_UI_VERSION = "5.34.1"
_CDN = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_UI_VERSION}"
SWAGGER_JS = (
    f"{_CDN}/swagger-ui-bundle.js",
    "sha384-XFYN47VzPiDY6qPtxYKg0nqUeW/upo20xf1j2SUE7gT/i35FJB4cuS/71Iegzk8Z",
)
SWAGGER_CSS = (
    f"{_CDN}/swagger-ui.css",
    "sha384-4c3vsE5f+trhFyHrFrLM1fFGUn531NIaC7dcqEWIJdoRQJ5CkJbSuSCwXLpaS1KF",
)

_INIT_SCRIPT = (
    "window.ui = SwaggerUIBundle({url: '/openapi.json', dom_id: '#swagger-ui', deepLinking: true, "
    "presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset], "
    "layout: 'BaseLayout'});"
)
_INIT_HASH = "sha256-" + base64.b64encode(hashlib.sha256(_INIT_SCRIPT.encode()).digest()).decode()

DOCS_CSP = (
    "default-src 'none'; "
    f"script-src {SWAGGER_JS[0]} '{_INIT_HASH}'; "
    f"style-src {SWAGGER_CSS[0]} 'unsafe-inline'; "  # Swagger UI sets inline style attributes
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

DOCS_HTML = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Level 10 Meeting API</title>
<link rel="stylesheet" href="{SWAGGER_CSS[0]}" integrity="{SWAGGER_CSS[1]}" crossorigin="anonymous">
</head>
<body>
<div id="swagger-ui"></div>
<script src="{SWAGGER_JS[0]}" integrity="{SWAGGER_JS[1]}" crossorigin="anonymous"></script>
<script>{_INIT_SCRIPT}</script>
</body>
</html>
"""


def register_docs(app: FastAPI) -> None:
    @app.get("/docs", include_in_schema=False)
    def docs() -> HTMLResponse:
        return HTMLResponse(DOCS_HTML, headers={"Content-Security-Policy": DOCS_CSP})
