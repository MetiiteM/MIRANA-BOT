import json
from pathlib import Path

import httpx
import pytest
from scripts.discover_xui import (
    DiscoveryError,
    capture,
    cookie_from_file,
    cookie_header,
    panel_base_url,
    probes,
)


@pytest.mark.asyncio
async def test_capture_preserves_shape_and_masks_private_response_data(tmp_path: Path) -> None:
    email = "synthetic-account@example.invalid"
    client = {
        "id": "synthetic-client-credential",
        "email": email,
        "subId": "synthetic-sub-key",
        "expiryTime": -15,
    }
    traffic = {
        "id": 6221,
        "inboundId": 7134,
        "email": email,
        "uuid": client["id"],
        "subId": client["subId"],
    }
    inbound = {
        "id": 7134,
        "protocol": "vless",
        "port": 61555,
        "settings": json.dumps({"clients": [client]}),
        "clientStats": [traffic],
        "streamSettings": json.dumps(
            {"realitySettings": {"privateKey": "synthetic-private-value"}}
        ),
        "unknown-customer-key": "synthetic-unknown-value",
    }
    paths: list[str] = []
    base = panel_base_url("https://admin.example.invalid/synthetic-panel-prefix/")

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.headers["cookie"] == "3x-ui=synthetic-session-value"
        paths.append(request.url.path.removeprefix("/synthetic-panel-prefix/"))
        fixtures = {
            "panel/api/server/status": {
                "xray": {"state": "running"},
                "publicIP": {"ipv4": "203.0.113.8"},
            },
            "panel/api/inbounds/list": [inbound, inbound, inbound],
            f"panel/api/inbounds/getClientTraffics/{email}": traffic,
        }
        return httpx.Response(200, json={"success": True, "obj": fixtures[paths[-1]], "msg": ""})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond),
        headers={"Cookie": cookie_header("synthetic-session-value")},
    ) as http:
        assert await capture(http, base, probes(None, email), tmp_path, subscription_enabled=True)

    fixtures = {file.name: file.read_text(encoding="utf-8") for file in tmp_path.glob("*.json")}
    combined = " ".join(fixtures.values())
    for sensitive in (
        "synthetic-",
        "unknown-customer-key",
        "203.0.113.8",
        "7134",
        "6221",
        "61555",
        "admin.example.invalid",
    ):
        assert sensitive not in combined
    inbound_list = json.loads(fixtures["inbound_list.json"])["obj"]
    saved_client = json.loads(inbound_list[0]["settings"])["clients"][0]
    saved_traffic = json.loads(fixtures["client_traffic.json"])["obj"]
    assert len(inbound_list) == 2
    assert inbound_list[0]["protocol"] == "vless"
    assert inbound_list[0]["id"] == saved_traffic["inboundId"]
    assert saved_client["email"] == saved_traffic["email"]
    assert saved_client["id"] == saved_traffic["uuid"]
    assert saved_client["subId"] == saved_traffic["subId"]


@pytest.mark.asyncio
async def test_capture_stops_on_redirect_without_saving_headers(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://other.example.invalid/private"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), follow_redirects=True
    ) as client:
        ok = await capture(
            client,
            "https://panel.example.invalid",
            probes(10, None),
            tmp_path,
            subscription_enabled=None,
        )
    assert not ok
    assert len(requests) == 1 and requests[0].method == "GET"
    files = list(tmp_path.iterdir())
    assert [file.name for file in files] == ["manifest.json"]
    content = files[0].read_text(encoding="utf-8")
    assert "HTTP 302" in content
    assert "other.example.invalid" not in content


def test_panel_url_and_dynamic_paths_are_constrained() -> None:
    for bad_url in (
        "http://panel.example.invalid/base",
        "https://user:secret@panel.example.invalid/",
        "https://panel.example.invalid/base/../other",
        "https://panel.example.invalid/base?token=value",
    ):
        with pytest.raises(DiscoveryError):
            panel_base_url(bad_url)
    assert panel_base_url("http://127.0.0.1:8090/base/") == "http://127.0.0.1:8090/base"
    assert probes(12, None)[1].path.endswith("/get/12")
    with pytest.raises(DiscoveryError):
        probes(None, "../other")
    with pytest.raises(DiscoveryError):
        cookie_header("value; extra=unwanted")


def test_cookie_file_selects_panel_session_from_a_multiline_export(tmp_path: Path) -> None:
    export = tmp_path / "cookies.txt"
    export.write_text(
        "# Netscape HTTP Cookie File\n"
        "other.example.invalid\tFALSE\t/\tFALSE\t0\t3x-ui\tunrelated-session\n"
        "panel.example.invalid\tFALSE\t/\tFALSE\t0\tlang\ten-US\n"
        "panel.example.invalid\tFALSE\t/\tTRUE\t0\t3x-ui\troot-cookie\n"
        "panel.example.invalid\tFALSE\t/demo/\tTRUE\t1\t3x-ui\texpired-cookie\n"
        "#HttpOnly_panel.example.invalid\tFALSE\t/demo/\tTRUE\t0\t3x-ui\tselected-cookie\n",
        encoding="utf-8-sig",
    )
    assert cookie_from_file(
        export, "https://panel.example.invalid/demo/panel/api/server/status"
    ) == ("3x-ui=selected-cookie")
    with pytest.raises(DiscoveryError, match="no current 3x-ui cookie"):
        cookie_from_file(export, "http://panel.example.invalid/demo/panel/api/server/status")


def test_cookie_path_scope_does_not_match_similarly_named_prefix(tmp_path: Path) -> None:
    export = tmp_path / "cookies.txt"
    export.write_text(
        ".example.invalid\tTRUE\t/demo\tFALSE\t0\t3x-ui\tselected-cookie\n", encoding="utf-8"
    )
    assert (
        cookie_from_file(export, "https://panel.example.invalid/demo/api")
        == "3x-ui=selected-cookie"
    )
    with pytest.raises(DiscoveryError, match="no current 3x-ui cookie"):
        cookie_from_file(export, "https://panel.example.invalid/demo-other/api")
