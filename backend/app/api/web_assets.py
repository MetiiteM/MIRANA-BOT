import re
from asyncio import to_thread
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

router = APIRouter(include_in_schema=False)
DEFAULT_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"
_ASSET = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.-]*-[A-Za-z0-9_-]{8,}\.(?:js|css|woff2|woff|png|webp|ico)"
)
_MEDIA_TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".png": "image/png",
    ".webp": "image/webp",
    ".ico": "image/vnd.microsoft.icon",
}

_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'; "
    "object-src 'none'"
)


@router.api_route("/", methods=["GET", "HEAD"])
async def index(request: Request) -> FileResponse:
    directory: Path = request.app.state.web_dist
    file = directory / "index.html"
    if not await to_thread(file.is_file):
        raise HTTPException(404, "The administration interface has not been built.")
    headers = {
        "Content-Security-Policy": _CSP,
        "Cache-Control": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
    }
    if request.url.scheme == "https":
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return FileResponse(file, media_type="text/html", headers=headers)


def _public_file(file: Path) -> bool:
    return file.is_file() and not file.is_symlink()


@router.api_route("/assets/{name}", methods=["GET", "HEAD"])
async def asset(name: str, request: Request) -> FileResponse:
    directory: Path = request.app.state.web_dist
    file = directory / "assets" / name
    if not _ASSET.fullmatch(name) or not await to_thread(_public_file, file):
        raise HTTPException(404, "Asset not found.")
    return FileResponse(
        file,
        media_type=_MEDIA_TYPES[file.suffix],
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )
