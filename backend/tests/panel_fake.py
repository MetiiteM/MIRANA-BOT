import json
from collections import Counter
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

FIXTURES = Path(__file__).resolve().parent / "fixtures/xui_2_9_4"
BASE_URL = "https://panel.example.invalid/fixture-prefix"


class FakeXui:
    def __init__(self) -> None:
        self.status = json.loads((FIXTURES / "server_status.json").read_text(encoding="utf-8"))
        self.inbounds = json.loads((FIXTURES / "inbound_list.json").read_text(encoding="utf-8"))[
            "obj"
        ]
        self.requests: Counter[str] = Counter()
        self.mutations: Counter[str] = Counter()
        self.session = "test-session-0"
        self.lose_response: set[str] = set()
        self.unavailable_after_loss = 0
        self.unavailable_reads = 0
        self.auth_status = 404
        self.app = Starlette(
            routes=[Route("/fixture-prefix/{route:path}", self.handle, methods=["GET", "POST"])]
        )

    def transport(self) -> httpx.ASGITransport:
        return httpx.ASGITransport(app=self.app)

    def rows(self, inbound_id: int) -> tuple[dict, list[dict]]:
        inbound = next(item for item in self.inbounds if item["id"] == inbound_id)
        return inbound, json.loads(inbound["settings"])["clients"]

    def expire_session(self) -> None:
        self.session = "expired-session"

    def reply(self, success: bool, obj: object = None) -> JSONResponse:
        return JSONResponse({"success": success, "obj": obj, "msg": ""})

    async def handle(self, request: Request) -> Response:
        route = request.path_params["route"]
        method = request.method
        self.requests[f"{method} {route}"] += 1
        if method == "POST" and route == "login":
            data = await request.json()
            if (data.get("username"), data.get("password")) != ("fake-user", "fake-password"):
                return JSONResponse({"success": False, "msg": "private error detail"})
            self.session = f"test-session-{self.requests['POST login']}"
            response = JSONResponse({"success": True, "msg": ""})
            response.set_cookie(
                "3x-ui", self.session, path="/fixture-prefix/", secure=True, httponly=True
            )
            return response
        if request.cookies.get("3x-ui") != self.session:
            return Response(status_code=self.auth_status)
        if method == "GET" and self.unavailable_reads:
            self.unavailable_reads -= 1
            return Response(status_code=503)
        if method == "GET" and route == "panel/api/server/status":
            return JSONResponse(self.status)
        if method == "GET" and route == "panel/api/inbounds/list":
            return self.reply(True, self.inbounds)
        if route.startswith("panel/api/inbounds/"):
            path = route.removeprefix("panel/api/inbounds/").split("/")
            if method == "GET" and len(path) == 2 and path[0] == "get":
                inbound, _ = self.rows(int(path[1]))
                return self.reply(
                    True, {key: value for key, value in inbound.items() if key != "clientStats"}
                )
            if method == "POST":
                return await self.write(path, request)
        return Response(status_code=404)

    async def write(self, path: list[str], request: Request) -> Response:
        if path == ["addClient"] or (len(path) == 2 and path[0] == "updateClient"):
            payload = await request.json()
            assert set(payload) == {"id", "settings"}
            (client,) = json.loads(payload["settings"])["clients"]
            inbound, clients = self.rows(payload["id"])
            stats = inbound["clientStats"] or []
            inbound["clientStats"] = stats
            if path == ["addClient"]:
                if any(
                    client["email"].casefold() == other["email"].casefold()
                    for row in self.inbounds
                    for other in json.loads(row["settings"])["clients"]
                ):
                    return self.reply(False)
                clients.append(client)
                stats.append({"email": client["email"], "uuid": client["id"], "up": 0, "down": 0})
                operation = "add"
            else:
                index = next(index for index, old in enumerate(clients) if old["id"] == path[1])
                clients[index] = client
                operation = "update"
        elif len(path) == 3 and path[1] in {"delClient", "resetClientTraffic"}:
            inbound, clients = self.rows(int(path[0]))
            if path[1] == "delClient":
                if len(clients) <= 1:
                    return self.reply(False)
                match = next(row for row in clients if row["id"] == path[2])
                clients.remove(match)
                inbound["clientStats"] = [
                    row for row in inbound["clientStats"] if row["email"] != match["email"]
                ]
                operation = "delete"
            else:
                row = next(row for row in inbound["clientStats"] if row["email"] == path[2])
                row["up"] = row["down"] = 0
                operation = "reset"
        else:
            return Response(status_code=404)
        inbound["settings"] = json.dumps({"clients": clients})
        self.mutations[operation] += 1
        if operation in self.lose_response:
            self.lose_response.remove(operation)
            self.unavailable_reads = self.unavailable_after_loss
            raise httpx.ReadTimeout("private transport detail")
        return self.reply(True)
