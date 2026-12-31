# Vanguard Filter

Vanguard Filter 0.4.0 pairs a Windows companion with a browser extension installed in each profile. The extension inspects pages and applies filtering decisions. The companion classifies media locally and serves a PIN-protected dashboard.

**Verification scope.** This guide describes the supplied source and [installation guide](START%20HERE.html). Installation, browser compatibility, detection accuracy, and removal have not been tested in this review.

## Features

- Block adult domains using a bundled list, downloaded updates, custom blocks, and an allowlist.
- Blur flagged images, inspect CSS backgrounds, and sample video frames. Multiple nearby detections can trigger video blocking.
- Apply [SafeSearch rules](extension/rules/safesearch.json) for Google, Bing, and DuckDuckGo and request YouTube Moderate restricted mode.
- Review activity, adjust filtering, configure optional SMTP alerts, and manage removal from the dashboard.
- Monitor extension heartbeats and optionally close unapproved browsers. Opera has a separate settings guard.

## Prerequisites and installation

> **Machine-wide changes.** The unsigned installer requires administrator access and runs enforcement as SYSTEM and media processing as a dedicated standard user. It restricts private browsing in Chrome, Edge, Brave, and Firefox, guest mode in Chrome, Edge, and Brave, and profile creation in Edge. Optional enforcement can close browsers across Windows accounts.

Use Windows 10 or 11 with the owner's permission and internet access for downloads. [Setup](scripts/easy_install.ps1) checks for 64-bit Python 3.10+ and the Microsoft Visual C++ x64 runtime. It can use Windows Package Manager (`winget`) to install Python 3.12 and the runtime.

1. Extract the entire ZIP, open [START HERE.html](START%20HERE.html), save your work, and close browsers. For upgrades, retain the existing installation and PIN. The guide covers the standard installation location only.
2. Double-click [INSTALL_VANGUARD.cmd](INSTALL_VANGUARD.cmd), review the Windows prompt, and type `YES` to proceed. Wait for **Windows companion verified**.
3. Connect one extension per profile. Upgrade every profile to extension 0.4.0 or later. For unpacked installations, follow the browser instructions below and select `C:\Program Files\LocalContentFilter\extension`.
4. Open the [dashboard](http://127.0.0.1:8765/), enter the PIN established during installation, and confirm filtering is enabled. Keep the PIN for settings changes and removal.
5. Restart Windows. Check the extension popup in **each profile** and confirm [companion health](http://127.0.0.1:8765/health) shows `"ok": true` and version `0.4.0`.

## Platform compatibility

| Environment | Documented support and setup |
| --- | --- |
| Windows 10/11 | Documented companion targets. Setup uses PowerShell, Task Scheduler, registry policies, and Windows filesystem permissions. |
| Opera / Opera GX | Open `opera://extensions`, enable Developer mode, choose **Load unpacked**, enable Vanguard, and allow private windows. |
| Chrome / Edge | For testing without a store copy, open `chrome://extensions` or `edge://extensions`. If permitted, enable Developer mode and choose **Load unpacked**. |
| Brave, Vivaldi, Firefox | The monitor recognizes these processes. This alone does not establish extension compatibility. The guide gives no separate loading instructions for them. |
| macOS / Linux | No installer or verified deployment procedure is included. Portability of individual components remains untested. |

## Configuration and usage

Open the [dashboard](http://127.0.0.1:8765/) to edit domain lists, review events, and configure alerts. Under **Image sensitivity**, choose relaxed, standard, or strict. This selects which detection categories can trigger blocking. **Detection confidence** sets the minimum score for those categories, from `0.30` to `0.90`.

The [source defaults](lcf/config.py) below apply to a new configuration. Upgrades can retain different settings.

| Setting | Default |
| --- | --- |
| Filtering | Enabled, standard strictness, confidence threshold `0.55` |
| Companion unavailable | Closed mode hides affected media and schedules retries |
| Video scanning, SafeSearch, adult-domain filtering, list updates | Enabled |
| Tamper monitoring | Enabled with a 50-second grace period |
| Browser allowlist enforcement and closure on missed heartbeats | Disabled |
| SMTP notifications | Unconfigured |

Approve needed browsers before enabling automatic closure. For optional Opera enforcement, follow the [guard instructions](START%20HERE.html). Run `AUDIT_OPERA.cmd` as administrator under the same Windows account. Only after a successful audit, save your work and run `ENABLE_OPERA_GUARD.cmd` as administrator. Disabling an enrolled setting can close all Opera windows.

Pausing filtering leaves private-window controls active. To uninstall the companion, use the PIN-protected [dashboard removal action](lcf/dashboard.html) and type `REMOVE` to confirm.

### Data and privacy

The installer places code in `%ProgramFiles%\LocalContentFilter` and runtime data in `%ProgramData%\LocalContentFilter`. Data includes settings, a [salted PIN hash](lcf/security.py), logs, domain lists, and [SQLite events](lcf/events.py). Events store hostnames and classification metadata without media payloads. Opening a database connection removes events older than 90 days.

Inference runs locally. Installation, domain and browser catalog updates, optional email alerts, and retrieval of images from their original hosts can use the network. See [privacy.html](privacy.html).

## Architecture

```mermaid
flowchart TD
    subgraph Browser
        Page[Page content script] <-->|Extension messages| Worker[Background service worker]
        Worker --> Rules[SafeSearch rules]
        Worker <--> Cache[Local policy and domain cache]
    end
    subgraph Companion
        API["Enforcement at 127.0.0.1:8765"]
        Media["Filtering at 127.0.0.1:8766"] --> Model[NudeNet classifier]
        API -->|Read-only policy snapshot| Media
        Media -->|Blocked-image event pipe| API
        API --> Data[Settings, domain lists and SQLite events]
        API --> Monitor[Browser monitor]
        Monitor --> Alerts[Optional SMTP alerts]
    end
    Worker <-->|Policy and heartbeats| API
    Worker <-->|Images and verdicts| Media
    Popup[Toolbar popup] <-->|Health and statistics| API
    Dashboard[PIN-protected dashboard] <-->|Local HTTP| API
    Scheduler[Windows Task Scheduler] --> API
    Scheduler --> Watchdog[Health watchdog]
    Watchdog -->|Health checks| API
    Monitor --> Processes[Browser processes]
```

1. **Startup.** [Task Scheduler](scripts/install_windows.ps1) starts `python -m lcf`. [Uvicorn](lcf/__main__.py) loads the [API](lcf/app.py), which starts the [monitor](lcf/monitor.py).
2. **Navigation.** The [background worker](extension/background.js) retrieves `/policy` and `/blocklist`, checks the allowlist, and redirects blocked top-level navigations to the extension's blocked page.
3. **Media.** The [content script](extension/content.js) identifies eligible images and video frames. The worker checks its cache and sends uncached media to `POST /classify`. The content script applies the decision.
4. **Monitoring.** The monitor compares extension heartbeats with running browser processes. The [watchdog](scripts/watchdog.ps1) checks companion health separately and can restart the scheduled task.

## Technology stack

| Layer | Implementation |
| --- | --- |
| Browser and dashboard | Manifest V3, JavaScript, HTML, CSS |
| Companion | Python, FastAPI, Uvicorn, SQLite, psutil |
| Media processing | Pillow, NumPy, NudeNet |
| Windows integration | CMD, PowerShell, Task Scheduler, registry policies |

[requirements.txt](requirements.txt) declares Python dependency ranges. No dependency lockfile was found.

## Directory structure

| Path | Purpose |
| --- | --- |
| [Repository root](./) | Setup guide, Windows launchers, dependencies, privacy notice, and license |
| [extension/](extension/) | Manifest, page scripts, service worker, popup, blocked page, and request rules |
| [lcf/](lcf/) | API, dashboard, classifier, settings, monitoring, browser catalog, and seed blocklist |
| [scripts/](scripts/) | Windows installation, policy changes, recovery, updates, and removal |
| [scripts/opera_settings_guard/](scripts/opera_settings_guard/) | Opera profile enrollment, settings inspection, and enforcement |

## Testing

Install requirements.txt and httpx in a test environment, then run `python -m unittest discover -v` for the service boundary and classifier regressions. The [installer](scripts/install_windows.ps1) checks the companion version and backend, then uses a packaged icon as a safe-image smoke test. The [watchdog](scripts/watchdog.ps1) checks service health.

### Manual checks after installation or upgrade

After restarting Windows, compare the following expected results with what you see. These checks come from the [setup guide](START%20HERE.html) and [popup implementation](extension/popup.js). They were not run during this review.

| Check | Expected result |
| --- | --- |
| Open [companion health](http://127.0.0.1:8765/health). | The response includes `"ok": true` and version `0.4.0` for this release. |
| Open the bundled extension's popup in each profile with filtering enabled. | The popup says **Filtering is on** and shows the connected companion version. |
| If Opera enforcement is enrolled, inspect the guard status. | The popup reports **Opera guard: enrolled settings verified**. Review any additional profile warning. |

These checks establish connectivity and reported status only. Detection accuracy, false positives, recovery, and policy restoration require separate testing.

## Known limitations

- **Media coverage.** [Unreadable video frames](extension/content.js) can be skipped. [Undecodable images](lcf/classifier.py) can produce no detections. Closed mode does not cover every unscannable item.
- **Monitoring.** Chrome, Brave, and Vivaldi share a heartbeat family. One active profile cannot establish coverage of the others. Browser recognition may also misidentify applications.
- **Cache freshness.** The [blocklist version](lcf/blocklist.py) uses the base domain count. A replacement with the same count can leave the extension using stale domains.
- **Port configuration.** The backend accepts `LCF_PORT`, but the [worker](extension/background.js) and installer expect control port `8765` and media port `8766`.
- **Privileges and credentials.** The SYSTEM process handles control HTTP requests. The restricted worker decodes media. SMTP passwords persist in settings JSON. The [mail client](lcf/alerts.py) can continue after some STARTTLS errors.
