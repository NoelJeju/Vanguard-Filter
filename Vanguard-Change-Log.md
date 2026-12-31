# Vanguard Filter change log and interview notes

31 December 2026 | Source baseline 0f6c77f | Application version 0.3.9

## Decision and evidence

### What change is being proposed?

Give untrusted media its own loopback listener and dedicated non-admin Windows identity. The extension submits bytes directly to that worker. Keep the control API on 127.0.0.1:8765 with its existing heartbeat and machine-wide enforcement responsibilities. Approval is pending.

### Why draw the boundary there?

lcf/app.py::classify currently reads the HTTP body and dispatches classifier.classify through a thread pool in the SYSTEM process. A thread inherits the process privileges. Even forwarding buffered images from that handler would leave the privileged service responsible for upload memory. Browser process closure does not consume classification results, so the two paths can be separated.

### What changes can the repository actually substantiate?

Version 0.3.9 appears in lcf/config.py. Git history in this checkout contains one commit, 0f6c77f, Initial Vanguard Filter codebase. It records the complete baseline in one snapshot. Earlier feature dates, authorship decisions, and release-by-release changes cannot be derived from it. The rationale below describes observable behavior and design consequences.

### What changed during this review?

The source review identified privilege boundaries and migration risks. This delivery adds Vanguard-Privilege-Separation.pdf and Vanguard-Change-Log.md. At intake, README.md and two earlier audit PDFs were already untracked. No application edits, installation, enforcement runs, or Windows runtime tests were performed.

### How should the log be used?

Baseline entries describe shipped source. Proposed entries pair the implementation decision with its rationale and acceptance evidence. Follow-up entries identify separate work requiring a scope decision. Record the eventual commit and actual test result when a proposal ships.

## Privilege matrix

### Installed component | current identity | required authority

The installer uses Task Scheduler. A manual python -m lcf inherits the launching account. The entries below describe configured identities, not observed process tokens.

### API, model and dashboard | SYSTEM | ordinary compute

lcf/__main__.py runs Uvicorn. lcf/app.py handles requests, admin checks and model dispatch. lcf/classifier.py needs model/code read access and memory. Loopback HTTP, PIN hashing, image decoding and inference need no Windows elevation.

### Settings, audit, SMTP and domain lists | SYSTEM | scoped data access

lcf/config.py, security.py, events.py, alerts.py and blocklist.py use protected data or credentials. The installed ProgramData ACL admits SYSTEM and Administrators. SQLite writes, SMTP delivery, download and list matching need only the relevant storage, secret or network rights.

### Monitor and browser catalog | SYSTEM | cross-user process rights

lcf/monitor.py and browser_catalog.py need query rights for process identity and terminate rights on each target to enforce across sessions. Heartbeat arithmetic and catalog matching need ordinary compute. The updater runs separately as SYSTEM; fetching metadata needs network access, publishing rules needs trusted write access.

### Opera guard | elevated enrollment; SYSTEM task | owner-scoped inspection/action

The enrolled profile must be readable and its protected configuration trustworthy. Audit reads settings. Enforcement additionally queries and terminates matching processes owned by the enrolled account. Extension telemetry is informational.

### Installer and watchdog | administrator / SYSTEM | machine management

Writing Program Files, changing ACLs and HKLM, installing machine prerequisites, registering privileged tasks and stopping their orphaned processes require suitable machine rights. Polling /health and deciding when to retry do not.

### Removal | SYSTEM plus one-shot SYSTEM task | protected cleanup

Restore registry values, deregister tasks, then delete protected install/data trees. queue_removal.ps1 and finish_removal.ps1 explicitly require SYSTEM and a protected ticket. The browser extension itself runs with browser permissions.

## Baseline: filtering and caches

### How does an image reach the classifier?

extension/content.js::inspectImg skips small and SVG images; classifySrc deduplicates work by source in a page cache. toDataUrl draws to canvas and encodes JPEG. scanBg queues CSS background checks. extension/background.js::fetchImage can retrieve original image bytes when canvas capture fails. A worker must handle both forms.

### How are video decisions made?

content.js::watchVideo and checkVideosOnce sample readable playing video about once per second at up to 320 pixels. applyVideoResult tracks five samples and blocks at three hits. A source change or a seek over four seconds resets history. Pausing once on transition lets a user resume. Cross-origin/DRM frame capture can be unavailable. The backend receives individual images.

### Where do the model and cache live?

lcf/classifier.py::decode_image loads the first PIL frame, converts to RGBA, thumbnails to 1,024 pixels and composites onto white for NumPy. _get_detector lazily loads NudeNet. detect caches up to 2,048 raw detection lists by image digest. evaluate applies current strictness and threshold, allowing raw results to be reused after a policy change.

### Which other caches affect behavior?

background.js::remember retains up to 3,000 URL results. refresh clears that cache on rules_version changes and persists policy and domain lists in extension storage. withSlot limits concurrent submissions to four. lcf/blocklist.py::base_domains caches parsed domains by source and modification time. A changed list with the same domain count can retain its version.

### How does a verdict become visible?

app.classify returns blocked, label and confidence. events.log records blocked media metadata; /stats reads counts. The extension applies the visual decision. An undecodable body can yield an empty detection list and a safe verdict. postClassify treats a 4xx as unscannable and network/server failure as server_down. These cases need separate parity tests.

## Baseline: enforcement and operations

### What can actually close a browser?

lcf/monitor.py::tick combines enabled settings, running_browsers, heartbeat ages and evaluate_tamper. kill_group acts when configured, excluding Opera from the missing-heartbeat close branch. enforce_allowed separately calls browser_catalog.enforce. It identifies processes using the catalog, checks the live identity again and closes disallowed matches. A blocked media verdict never selects a process.

### Why does Opera have two status paths?

lcf/opera_guard.py::record/status tracks extension reports. lcf/guard_status.py::read_status exposes a limited, freshness-checked view of independent guard observations. scripts/opera_settings_guard/opera_settings_runner.py::run confirms a settings violation, checks startup grace, rereads the profile and rechecks owner and creation time before closing. Audit mode records observations.

### Who owns settings and audit history?

lcf/security.py verifies PINs and tracks lockout. config.load/update cache and persist settings. events.log/recent/counts_today provide audit data and counts. alerts.notify sends SMTP notifications. app.admin_state joins these with live monitor and catalog status. app.setup currently accepts first PIN creation while unset.

### How are enforcement inputs refreshed?

monitor._loop checks blocklist staleness and calls blocklist.update_from_url. An admin route and scripts/update_blocklist.py can trigger refresh too. lcf/browser_catalog_updater.py::run separately ingests Scoop and WinGet metadata and publishes validated supplemental rules. Those rules can affect which processes are closed.

### How are installation and removal authorized?

scripts/easy_install.ps1 and install_windows.ps1 deploy code, dependencies, protected ACLs and tasks. private_window_policies.ps1 saves and restores managed HKLM values. watchdog.ps1 recovers a failed backend. app.admin_uninstall requires PIN authorization and REMOVE confirmation; selfremove.run restores policies, removes tasks and queues ticketed deletion after exit.

## Proposed changes: services and data

### P1. Why extract the whole classifier?

Move lcf/classifier.py including backend_name, decode_image, _get_detector, detect, evaluate, classify, locks, inference slots and cache directly to the worker runtime. Split lcf/__main__.py entry points and requirements.txt so control boots independently of the native media stack. Verify real-model and stub results and model loading under the installed worker identity.

### P2. Why change the HTTP route?

Refactor lcf/app.py::classify into worker-side admission. Enforce the existing 8 MiB limit while streaming and bound decode concurrency. Today request.body() can allocate before the actual-size check and image decode precedes the inference semaphore. Verify empty, oversized, missing-length and concurrent inputs, plus disabled filtering.

### P3. How does the worker receive policy?

Keep config.load/update/redacted and the authoritative settings file in control. Publish enabled, strictness, numeric threshold and a revision through identity-restricted local IPC. Seed on worker startup and refresh after committed changes. Current /policy exposes a rules version but omits numeric threshold. Verify warm-cache re-evaluation and restart after a settings change.

### P4. How are statistics preserved?

Replace the direct events.log call in app.classify with a bounded blocked-image event interface. Control validates host, label and confidence and assigns event kind and timestamp. SQLite, settings, PIN and SMTP secrets stay control-owned. Verify /stats and /admin/state after a blocked scan and ensure media events cannot select enforcement actions.

### P5. How is first setup protected?

Bind first-time setup in app.setup to an authorized owner or installer action before enabling the worker. Loopback and app.guard Host/Origin checks alone do not identify a Windows principal. Keep security.verify_pin, lockout, admin_settings and admin_uninstall in control. Verify initial enrollment, upgrades with an existing PIN and denied worker access to protected operations.

## Proposed changes: clients and lifecycle

### P6. Which client files change?

Route extension/background.js::postClassify directly to the worker and verify extension/manifest.json host permissions. Keep refresh, heartbeat, navigation and reports on control. Preserve extension/content.js capture, blur, pause and retry logic. Review popup.js, popup.html, setup.html and lcf/dashboard.html for independent availability. blocked.js, blocked.html and rules/safesearch.json retain their existing contracts.

### P7. What happens during mixed-version rollout?

Coordinate extension and installer upgrade because an old client posts media to port 8765. Define an explicit version/readiness check before declaring migration successful. Test an old client, a new client, and an already-open tab; verify that a missing worker produces the configured media failure behavior and leaves heartbeat enforcement operational.

### P8. How are the components installed and recovered?

Adapt INSTALL_VANGUARD.cmd, scripts/easy_install.ps1 and install_windows.ps1 to provision a separate identity, task and narrow ACLs. Keep monitor.start/stop in control lifespan. Split app.health and admin_state reporting; update watchdog.ps1::Get-RecoveryDecision callers and stop_filter_processes.ps1::Stop-VanguardFilterProcesses to target each role. Verify a worker restart preserves heartbeat grace, running incidents and the control PID.

### P9. What changes in removal?

Extend lcf/selfremove.py::_task_cleanup and the queue_removal.ps1 / finish_removal.ps1 sequence to clean worker tasks, processes, files and any installer-created identity. Keep private_window_policies.ps1 restore ordering, ticket validation and reparse checks. Reconcile installer path overrides with removal scripts that use fixed default paths before claiming custom-directory support.

### P10. Why change the installation smoke test?

install_windows.ps1 currently checks version, backend name and a safe icon. Disabled filtering triggers a direct classifier import in elevated setup. Move the real-model probe to the installed worker even in disabled mode, with a fixed packaged fixture. Verify policy remains disabled and the probe actually exercises decoding and model loading under the worker token.

## Follow-up scope and acceptance evidence

### F1. Which network parsers merit separate work?

Split lcf/blocklist.py::update_from_url into unprivileged ingestion and trusted publication; update scripts/update_blocklist.py and monitor._loop so a slow fetch cannot delay enforcement. Keep seed_blocklist.txt and effective/version available to control. Independently stage browser_catalog_updater.py::fetch/scoop_manifests/winget_metadata/convert output and validate with browser_catalog.validate_overlay before publication. Test failed and partial updates against the previous active lists.

### F2. Which enforcement files stay together?

Keep lcf/browser_catalog.json, browser_catalog.identify/enforce, and monitor.running_browsers/kill_group with their trusted process checks. Keep scripts/enroll_opera.ps1, AUDIT_OPERA.cmd, ENABLE_OPERA_GUARD.cmd and opera_settings_guard/enroll.py with owner enrollment. opera_settings_guard.py::inspect_document and Confirmation.observe are directly testable; future isolation of profile parsing must preserve the runner final reread, owner check and audit mode.

### What tests exist today?

No automated test suite or CI workflow was found in this checkout. The installer safe-icon probe, catalog audit entry point, Opera audit mode and watchdog FunctionsOnly switch provide useful starting points. A healthy endpoint alone establishes neither detection accuracy nor the worker token.

### How would you demonstrate behavioral parity?

Compare safe and blocked fixtures, alpha images, truncated images, strictness thresholds, rules changes, cross-origin fallback, CSS backgrounds and video seeks. Exercise fail-open and fail-closed with each service stopped separately. Verify event counts, domain navigation and SafeSearch with the worker offline.

### What would justify shipping on Windows?

Inspect actual tokens and ACLs; confirm only the worker receives uploads. Exercise cross-user enforcement, grouped heartbeats, resume grace, renamed browsers, WebView exclusions, Opera/GX identity and enrolled-owner limits. Upgrade with existing settings, PIN, database, lists and enrollment; verify recovery and ticketed removal restore original policy values. Record results, build identifiers and outstanding failures in the log.

## Implementation record

For each approved change, append its proposal ID, date, commit, affected files, reason, actual verification result, and remaining risks. The initial audit above describes the pre-migration 0.3.9 baseline.

### 0.4.0 working-tree implementation, 31 December 2026

- **Where do image bytes go?** The extension now uploads directly to the restricted worker on 8766. A legacy POST to 8765 receives 503 without the application reading the body. Older clients therefore use their existing service-failure behavior. Upgrade each browser profile in the same rollout.
- **What was reused?** The worker imports the existing classifier, detection cache and model unchanged. The browser continues sampling video frames and applying consensus. Separate Python entry points and runtime requirements keep decoder imports out of enforcement.
- **Who owns settings and statistics?** Enforcement publishes a minimal read-only snapshot after settings changes and retries failed publication. An ACL-scoped Windows message pipe accepts bounded blocked-image telemetry. An in-memory queue lets filtering continue during audit outages; overflow can undercount events.
- **How does installation change?** The Windows installer provisions a dedicated limited task account, pins its SID, initializes the PIN on first installation, and runs a packaged NudeNet fixture under the worker identity before readiness. Separate watchdog targets and SID-checked account removal support the new role.
- **What has been verified?** Nine Python regression tests passed locally, including real NudeNet inference, cached policy re-evaluation, admission limits, role imports and snapshot retry. JavaScript syntax checks passed. Windows installation, effective ACLs, live pipe delivery, upgrade/recovery, browser-profile cutover and uninstall still require an end-to-end Windows run. No release or deployment was performed.

### Service token and authorization validation

The installer now gives each application task an explicit Windows token privilege list. Filtering checks its pinned account SID, group membership, privileges, and access to protected resources before listening. Enforcement checks its installed token before starting the control API. The installer restricts management of the two application and two watchdog tasks to SYSTEM and Administrators, and inspects the live listener tokens and registered task DACLs before declaring success. These checks distinguish a successful health response from evidence about which process actually owns the port.

The portable suite passed 12 tests, including PIN rotation, rejection of unauthorized administrative requests, confirmed removal dispatch, real inference and configured heartbeat enforcement decisions. Windows installation, effective access, recovery and final removal are pending on a Windows host. [Verification report and release checks](PRIVILEGE-VERIFICATION.md)
