from __future__ import annotations

import posixpath
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Scope


class PrivateDocumentStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        normalized_path = posixpath.normpath(path.replace("\\", "/")).lstrip("/")
        if normalized_path.split("/", 1)[0].casefold() == "documents":
            raise StarletteHTTPException(status_code=404)
        candidate = (Path(self.directory) / normalized_path).resolve()
        document_root = (Path(self.directory) / "documents").resolve()
        try:
            candidate.relative_to(document_root)
        except ValueError:
            pass
        else:
            raise StarletteHTTPException(status_code=404)
        return await super().get_response(path, scope)
