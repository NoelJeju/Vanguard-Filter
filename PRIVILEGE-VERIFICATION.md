# Vanguard service privilege verification

## Evidence from this checkout

The test host ran Darwin. No installed Windows target was available. The initial nine regression tests passed, followed by twelve passing tests after hardening. Run the suite with the project requirements and httpx using `python -m unittest discover -v`.

| Assertion | Evidence collected here | Windows evidence still required |
|---|---|---|
| Filtering runs under the intended identity | Installer specifies a limited S4U task and pins the account SID. Worker checks the actual token before loading the classifier or binding the listener. | Observe the listener PID, SID and privilege names after install and reboot. |
| Protected state stays under owner control | Worker startup code requests individual modification rights on protected directories, selected files and managed HKLM policy paths. It closes any handle without writing. The installer sets explicit management DACLs on both service and both watchdog tasks. | Execute those probes with the installed worker token. Review effective permissions after upgrades and local ACL changes. |
| Enforcement does not decode browser uploads | The control import test excluded the model/decoder modules. An instrumented upload to the legacy endpoint returned 503 without consuming its body. Real NudeNet classified the packaged image through the worker. | Exercise the matching extension in each enrolled browser, including video frames. Check that blocked-image metadata reaches the control database. |
| Administrative actions require owner authorization | All current admin routes rejected a missing PIN. A PIN change invalidated the old PIN. Uninstall dispatched once with the new PIN and exact confirmation. Removal itself was mocked. | Test with an existing installation and owner PIN. Verify policy restoration, account/task deletion and exit on an approved disposable installation. |
| Existing enforcement decisions survive | The monitor test exercised a missing heartbeat with closure enabled and disabled; the process-action mock recorded only the expected Edge closure. The existing Opera exception held. | Validate actual cross-user process rights, allowed-browser exceptions, enrolled Opera behavior and both watchdogs. |

## Installed permissions and release check

The filtering task requests only SeChangeNotifyPrivilege for directory traversal. The enforcement task retains SYSTEM and requests SeChangeNotifyPrivilege and SeDebugPrivilege for its cross-user process inspection and termination responsibilities. Machine policy edits, protected storage and task management continue to use SYSTEM's object permissions. The installer sets these as Task Scheduler required privileges. Installed entry points reject unexpected token authority. These settings apply to the two application processes; other existing Windows tasks retain their own principals. [Microsoft task security hardening](https://learn.microsoft.com/en-us/windows/win32/taskschd/task-security-hardening)

The four managed task DACLs grant management to SYSTEM and built-in Administrators. The installer suppresses an automatic ACE for the task principal. Elevated owner administrators retain task management access. [Microsoft registered-task security descriptor](https://learn.microsoft.com/en-us/windows/win32/taskschd/registeredtask-setsecuritydescriptor)

The installer runs the read-only listener and task audit before reporting success. To repeat it from an elevated PowerShell session in the standard installation:

```powershell
Set-Location "$env:ProgramFiles\LocalContentFilter"
& .\.venv\Scripts\python.exe -m scripts.verify_service_boundary
```

Record stdout, exit code, Windows build, and whether this was a fresh install or an upgrade. A pass identifies each loopback listener's PID, token SID and assigned privileges, and verifies owner and management ACLs on all four tasks. Failure to inspect an object is an incomplete validation. Worker storage/registry probes run at worker startup. Repeat after restarting the worker following policy or ACL changes. The verifier itself does not stop services, change settings or submit a PIN.

On a disposable Windows installation, stop one role at a time and verify that its watchdog recovers it while the other role's PID stays stable. With the owner PIN, change a setting, change the PIN, and use the existing confirmed removal path. Compare the managed registry values with their pre-install values and check for remaining tasks, worker account and installation directories. Complete these checks with the reduced control token before release. The review introduced no new PIN reset or remote recovery interface.

## Residual risks

- The worker is an ordinary Windows account. It retains standard OS access, including public files and its own writable user resources. The startup probes cover identified Vanguard resources. They do not establish filesystem-wide or network isolation or continuously monitor ACL drift.
- A compromised worker can alter its verdicts and its own audit telemetry. During an audit outage, the bounded event queue can drop records. The existing public heartbeat/report routes also accept local telemetry. PIN authorization protects administrative routes.
- The SYSTEM identity still owns high-authority resources, including task management and authorized removal. Trimming token privileges does not sandbox that identity. Existing catalog ingestion and Opera profile parsing retain their prior trust boundaries.
- A successful model smoke test says nothing about cross-session Windows enforcement, actual pipe delivery, prior HKLM value restoration or lost-PIN recovery. The existing owner removal flow requires the current PIN. Preserve the PIN and verify the standard installation path during upgrade and removal testing.
