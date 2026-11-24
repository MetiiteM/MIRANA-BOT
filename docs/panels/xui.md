# 3x-ui v2.9.4 API discovery

The endpoint candidates below come from the source tagged `v2.9.4`. A capture
from the installed panel is pending. The panel operator runs the discovery and
reviews the sanitized fixtures before driver implementation continues.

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
