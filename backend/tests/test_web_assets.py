from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.web_assets import router


@pytest.mark.asyncio
async def test_web_shell_and_hashed_assets_with_csp_and_cache(tmp_path: Path) -> None:
    app = FastAPI()
    app.state.web_dist = tmp_path
    app.include_router(router)
    assets = tmp_path / "assets"
    assets.mkdir()
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    (assets / "app-0123abcd.js").write_text("export {}", encoding="utf-8")
    (assets / "private.txt").write_text("fixture", encoding="utf-8")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://admin.example.test"
    ) as client:
        index = await client.get("/")
        assert index.status_code == 200
        assert index.headers["cache-control"] == "no-cache"
        assert "script-src 'self'" in index.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in index.headers["content-security-policy"]
        assert index.headers["strict-transport-security"] == "max-age=31536000"
        script = await client.get("/assets/app-0123abcd.js")
        assert script.text == "export {}"
        assert script.headers["content-type"].startswith("text/javascript")
        assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert script.headers["x-content-type-options"] == "nosniff"
        assert (await client.head("/assets/app-0123abcd.js")).content == b""
        assert (await client.get("/assets/private.txt")).status_code == 404
        assert (await client.get("/assets/%2e%2e%2findex.html")).status_code == 404
