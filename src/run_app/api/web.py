from pathlib import PurePosixPath

from starlette import status
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class SinglePageAppFiles(StaticFiles):
    """Serve the built app, and its index for any route of the app."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != status.HTTP_404_NOT_FOUND or not _is_app_route(path):
                raise
            return await super().get_response("index.html", scope)


def _is_app_route(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return not (parts and parts[0] == "api") and PurePosixPath(path).suffix == ""
