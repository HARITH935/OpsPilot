"""The Command Center's web server on the cluster (step 12.8, ADR 0041): hands out the built page, and nothing else.

The page's data doesn't come from here. The browser asks the same address for /api, /auth and /graphql, and the front
door sends those to the api-gateway (deploy/helm/opspilot/templates/front-door.yaml).
"""

import json
import os
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# What the browser is told about every file (headers.json; `vite preview` sends the same, so the browser tests of every
# pull request run under the same rules):
# - load scripts, styles and data from this address only: text that gets into an incident can never run as a script;
# - never show the page inside another site's frame: nobody can be tricked into pressing "Approve" there;
# - a file is what its type says, never guessed.
HEADERS: dict[str, str] = json.loads(Path(__file__).with_name("headers.json").read_text())


class Page(StaticFiles):
    """The built files (dashboard/dist), each with the headers above and how long a browser may keep it."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.update(HEADERS)
        # Vite puts a hash of its content into the name of every file under assets/, so such a file never changes. Any
        # other file can: the browser asks each time, and gets a short "not modified" when it hasn't
        forever = path.startswith("assets/")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if forever else "no-cache"
        return response


def create_app(folder: Path) -> Starlette:
    return Starlette(routes=[Mount("/", Page(directory=folder, html=True))])  # html: "/" is index.html


def main() -> None:
    app = create_app(Path(os.environ.get("PAGE_DIR", "/srv/page")))
    # No access log: the front door (Traefik) already writes one line per request
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "9300")), log_config=None, access_log=False)


if __name__ == "__main__":
    main()
