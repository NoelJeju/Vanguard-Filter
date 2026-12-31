"""Read-only post-install audit; run with the installed control Python as administrator."""
from pathlib import Path
import os

import psutil
import win32api
import win32con
import win32security as security
from win32com.client import Dispatch

from lcf.windows_identity import check_control, check_worker, token_identity


def check_listener(port, module, expected_sid):
    listeners = [c for c in psutil.net_connections(kind="tcp")
                 if c.status == psutil.CONN_LISTEN and c.laddr.port == port]
    if len(listeners) != 1 or listeners[0].laddr.ip != "127.0.0.1":
        raise RuntimeError(f"Expected one loopback listener on {port}")
    pid = listeners[0].pid
    process = psutil.Process(pid)
    args = process.cmdline()
    if ["-m", module] not in [args[i:i + 2] for i in range(len(args) - 1)]:
        raise RuntimeError(f"Unexpected module on port {port}")
    handle = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    try:
        token = security.OpenProcessToken(handle, win32con.TOKEN_QUERY)
        try:
            sid, privileges = token_identity(token)
            if module == "lcf.filter_app":
                check_worker(token, expected_sid)
            else:
                check_control(token)
        finally:
            token.Close()
    finally:
        handle.Close()
    if not process.is_running():
        raise RuntimeError("Service restarted; repeat audit")
    print(f"{module} PID {pid}, SID {sid}, privileges {sorted(privileges)}")


def check_task_dacl(task):
    # Inspect the registered Scheduler object, including its owner.
    sd = security.ConvertStringSecurityDescriptorToSecurityDescriptor(task.GetSecurityDescriptor(5), 1)
    acl = sd.GetSecurityDescriptorDacl()
    trusted = {"S-1-5-18", "S-1-5-32-544"}
    owner = security.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner())
    if owner not in trusted:
        raise RuntimeError(f"Review task owner on {task.Name}: {owner}")
    full = set()
    if acl is None:
        raise RuntimeError(f"Missing task DACL on {task.Name}")
    for index in range(acl.GetAceCount()):
        (kind, flags), mask, sid = acl.GetAce(index)
        name = security.ConvertSidToStringSid(sid)
        if kind != 0 or name not in trusted:
            raise RuntimeError(f"Unexpected task ACE on {task.Name}")
        if not flags & 0x08 and mask & 0x1f01ff == 0x1f01ff:
            full.add(name)
    if full != trusted:
        raise RuntimeError(f"Missing SYSTEM or administrator management rights on {task.Name}")
    print(f"{task.Name}: management ACL verified")


def main():
    data = Path(os.environ["ProgramData"]) / "LocalContentFilter"
    sid = (data / "worker.sid").read_text("ascii").strip()
    account_sid, _, _ = security.LookupAccountName(None, os.environ["COMPUTERNAME"] + r"\VanguardMediaWorker")
    if sid != security.ConvertSidToStringSid(account_sid):
        raise RuntimeError("Installed account SID mismatch")
    check_listener(8765, "lcf", None)
    check_listener(8766, "lcf.filter_app", sid)
    scheduler = Dispatch("Schedule.Service")
    scheduler.Connect()
    folder = scheduler.GetFolder("\\")
    for name in ("LocalContentFilter", "VanguardFiltering", "VanguardHealthWatchdog", "VanguardMediaWatchdog"):
        check_task_dacl(folder.GetTask(name))


if __name__ == "__main__":
    main()
