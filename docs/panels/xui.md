# 3x-ui v2.9.4 API discovery

The route map below comes from the source tagged `v2.9.4`. The Windows host
received HTTP 200 for the status and inbound list with the existing panel
session. The sanitized responses are recorded under
`backend/tests/fixtures/xui_2_9_4/`.

## Run from Windows

From the Mirana project root, pass the original local `cookies.txt` export to
an interactive PowerShell window. Replace the example with the file's path:

```powershell
.\.venv\Scripts\python.exe scripts/discover_xui.py --cookie-file "C:\path\to\cookies.txt"
```

The script finds the current `3x-ui` cookie for the panel address you enter.
Keep the export outside the project. Pass the file path to the command, with
the export contents kept in the file. For a single cookie value from browser
developer tools, run the script without `--cookie-file`:

```powershell
.\.venv\Scripts\python.exe scripts/discover_xui.py
```

Enter the panel's full base URL up to and including its private prefix, before
the `/panel/…` page segment. For example, the base URL for
`https://panel.example.invalid/demo/panel/inbounds` is
`https://panel.example.invalid/demo/`. Use verified HTTPS or an existing local
loopback tunnel for a panel served over HTTP. `--ca-file` accepts a trusted CA
certificate file for a private TLS deployment.

In the browser where the panel is already open and authenticated, find the
`3x-ui` cookie under developer tools → Application or Storage → Cookies. Paste
only the value cell into the script's hidden prompt when using this mode.
Treat the cookie like a password. [Session configuration in the tagged source](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/web.go#L194)

Use `--inbound-id <id>` to sample one known inbound instead of loading the list.
Use `--client-traffic` only if you already have an existing test client's
label. The script prompts for that label and sends one further GET. It does
not create a client or test any changes.

The script makes one request per selected route and stops at the first error.
It never follows redirects. This tagged API authenticates with a session
cookie and can return `404` for an unauthenticated request. If the first
request fails, check the base URL and session in the browser. [API router and authentication](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/api.go)

## Paths reviewed in the tagged source

| Method and path relative to the base URL | Capture |
| --- | --- |
| `GET /panel/api/server/status` | Cached server status, including the Xray state. |
| `GET /panel/api/inbounds/list` | Inbounds with nested client configuration and traffic records. |
| `GET /panel/api/inbounds/get/{id}` | One inbound when an ID is supplied. |
| `GET /panel/api/inbounds/getClientTraffics/{email}` | Traffic for an existing test client when explicitly requested. |

The tagged source reads these records without changing their configuration.
The status handler returns the existing cached status. [Inbound API](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/inbound.go#L54), [Inbound service](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/service/inbound.go#L33), [Status handler](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/server.go#L83)

The tagged API router does not expose an OpenAPI route. Subscription settings
are served through the panel's settings controller over POST. The capture uses
GET only. If the subscription switch is already visible in the panel, add
`--subscription-enabled` or `--no-subscription-enabled` to record its state as
an operator observation. [API router](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/api.go), [Settings controller](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/setting.go#L33)

## Review output

Each run writes to `backend/tests/fixtures/xui_2_9_4/capture-*/`, which Git
ignores while the owner reviews it. `manifest.json` records route templates
and outcomes. Samples preserve JSON types, selected enum values, and synthetic
links between inbounds, client configuration and traffic records. The script
omits credentials and concrete request URLs from the manifest and replaces
private strings, IDs, ports and counters in the response samples. Up to two
elements per array are kept and each response is limited to 2 MiB.

Review the generated files, then share the capture folder name and the panel
version shown in the UI. Keep the session cookie and panel URL on your computer.
The `target_version` in the manifest is the source tag used for discovery. The
server status reports the Xray version separately.

## Driver endpoints and evidence

The write handlers were verified in the tagged source and exercised on the
fake 3x-ui server. The recorded fixture responses cover server status and
the inbound list.

| Method and path relative to the base URL | Driver operation |
| --- | --- |
| `POST /login` | Obtain the `3x-ui` session cookie using credentials and optional TOTP. |
| `GET /panel/api/server/status` | Read Xray health. |
| `GET /panel/api/inbounds/list` | List inbounds and use `clientStats` for bulk usage. |
| `GET /panel/api/inbounds/get/{id}` | Read a client's record from the inbound's nested `settings` JSON. |
| `POST /panel/api/inbounds/addClient` | Add one client with `id` and JSON-encoded `settings.clients`. |
| `POST /panel/api/inbounds/updateClient/{clientId}` | Apply an absolute patch, extend expiry or increase the traffic limit. |
| `POST /panel/api/inbounds/{id}/resetClientTraffic/{email}` | Reset one client's counters. |
| `POST /panel/api/inbounds/{id}/delClient/{clientId}` | Remove a client with a verified identity. |

[Login handler](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/index.go#L36), [Inbound handlers](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/inbound.go#L54), [Inbound read service](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/service/inbound.go#L33).

Managed client writes support UUID-based VLESS and VMess inbounds.
The `totalGB` wire field carries bytes. `limitIp` controls simultaneous IPs
as supported by the panel. Expiry values are UTC epoch milliseconds, with
`0` meaning unlimited and negative values representing a duration from first
use. Subscription links use a separately configured base URL and the client's
`subId`. [Client fields](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/database/model/model.go#L123), [Subscription route](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/sub/subController.go#L76).

The driver retries transient reads and refreshes a rejected session once when
login credentials are configured. It reconciles ambiguous create, update
and delete responses by reading the client again. A reset with an ambiguous
response is reported as uncertain. For retryable business flows, persist the
desired absolute expiry or traffic limit and reapply it with `update_client`.
Relative additions calculate a new target each time they are invoked.
Serialize client writes to the same panel and inbound across workers. The
driver serializes them per inbound within one driver instance because many
3x-ui operations replace the inbound's stored client list.

Version 2.9.4 requires an inbound to retain one client. The driver returns
`PanelLastClient`, a `PanelConflict` subtype, when asked to remove its last
client. [Upstream deletion rule](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/service/inbound.go#L1023)

## Local configuration and isolated staging

After installing dependencies and running database migrations:

```text
botctl panel add Example
botctl panel health Example
botctl panel inbounds Example
```

`panel add` stores the panel locally and encrypts its credentials and stable
identity key using `APP_ENCRYPTION_KEY`. Supply the full management base URL
including its custom prefix and port, then the optional subscription base URL.
The command accepts `--ca-file` for a private CA and `--proxy` to prompt for
an explicit outbound proxy. `--session-cookie` accepts an existing cookie
and uses it until expiry. On the tagged upstream release, a rejected password
login can expose credentials in upstream logs. [Login handler](https://github.com/MHSanaei/3x-ui/blob/v2.9.4/web/controller/index.go#L68)

For a separate disposable 3x-ui instance, set `XUI_STAGING_URL`,
`XUI_STAGING_USERNAME` and `XUI_STAGING_PASSWORD` in the local `.env`. Set
`XUI_STAGING_TOTP_SECRET` if that instance uses TOTP. `botctl panel test-create
<inbound-id>` requires an enabled staging inbound with an existing test client.
It asks for numeric confirmation, exercises the lifecycle on a new test client,
and verifies that the new client is removed. The existing test client satisfies
the panel's one-client minimum.

### Isolated release validation

On 2026-11-24, the driver passed login, Xray health, inbound listing,
enabled-client creation, renewal, traffic increase, reset, deletion and
confirmation of absence on the official Linux `v2.9.4` release. The test
used an isolated VLESS inbound with a disabled synthetic baseline client.
The driver also rejected an attempt to delete that baseline while it was
the last client in the inbound.

The temporary panel ran in private network, mount and process namespaces
with a separate loopback listener and SQLite database. The temporary instance
and files were removed afterwards. The active panel and Xray process IDs
and start times matched before and after the test.

Phase 4 also passed the purchase cycle on the official Windows `v2.9.4`
release, with an independent SQLite database and loopback listeners. The
test combined the real panel and PostgreSQL with a Telegram test double.
It fetched the delivered subscription URL from the actual listener, replayed
the order after an interruption following the remote write, and verified
renewal, traffic and duration additions, and deletion. The temporary panel
and its Xray process were stopped after validation.

Phase 5 repeated the isolated Windows test using a synthetic card transfer
and a manually reviewed synthetic receipt. Two approval attempts produced
one subscription. A separate wallet top-up funded a renewal. The test
retrieved the subscription from the official listener and verified retry
after interruption, the entitlement changes and deletion.
