"""Windows checks for installed service tokens and worker resource access."""
import win32api
import win32con
import win32security as security


def token_identity(token):
    user, _ = security.GetTokenInformation(token, security.TokenUser)
    privileges = {
        security.LookupPrivilegeName(None, luid)
        for luid, _ in security.GetTokenInformation(token, security.TokenPrivileges)
    }
    return security.ConvertSidToStringSid(user), privileges


def check_worker(token, expected_sid):
    user, privileges = token_identity(token)
    groups = {security.ConvertSidToStringSid(sid)
              for sid, _ in security.GetTokenInformation(token, security.TokenGroups)}
    if user != expected_sid or not user.startswith("S-1-5-21-") or "S-1-5-32-544" in groups:
        raise RuntimeError("Filtering requires the installed non-administrator account")
    if privileges - {"SeChangeNotifyPrivilege"}:
        raise RuntimeError("Unexpected privileges on filtering token")


def check_control(token):
    user, privileges = token_identity(token)
    if user != "S-1-5-18" or privileges != {"SeChangeNotifyPrivilege", "SeDebugPrivilege"}:
        raise RuntimeError("Unexpected enforcement identity or privileges")


def check_current_token(check, *args):
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        check(token, *args)
    finally:
        token.Close()


def check_worker_storage(policy_path, install_dir):
    """Request individual access rights, then close. Never open for truncation or delete."""
    import pywintypes
    import win32file

    data_dir = policy_path.parent.parent
    protected = [data_dir, policy_path.parent, policy_path, install_dir, install_dir / "lcf",
                 install_dir / "scripts", install_dir / "lcf/app.py",
                 install_dir / "scripts/watchdog.ps1", data_dir / "pin.json",
                 data_dir / "settings.json", data_dir / "worker.sid"]
    for path in protected:
        # Each right is checked alone, including adding/replacing children in directories.
        rights = [0x2, 0x4, 0x10, 0x100, win32con.DELETE, win32con.WRITE_DAC, win32con.WRITE_OWNER]
        if path in (data_dir, policy_path.parent, install_dir, install_dir / "lcf", install_dir / "scripts"):
            rights.append(0x40)  # FILE_DELETE_CHILD
        if path in (data_dir / "pin.json", data_dir / "settings.json"):
            rights.append(0x1)  # FILE_READ_DATA
        for access in rights:
            try:
                handle = win32file.CreateFile(str(path), access, 7, None, win32con.OPEN_EXISTING,
                                              win32con.FILE_FLAG_BACKUP_SEMANTICS, None)
            except pywintypes.error as exc:
                if exc.winerror == 5:
                    continue
                if exc.winerror == 2 and path in (policy_path, data_dir / "settings.json"):
                    break  # first publication / first settings edit may still be pending
                raise
            handle.Close()
            raise RuntimeError(f"Worker has unexpected access {access:#x} to {path.name}")


def check_browser_policies():
    """Opening existing policy keys for individual modification rights does not edit them."""
    import winreg

    for vendor in (r"Google\Chrome", r"Microsoft\Edge", r"BraveSoftware\Brave", r"Mozilla\Firefox"):
        key = "SOFTWARE\\Policies\\" + vendor
        rights = (winreg.KEY_SET_VALUE, winreg.KEY_CREATE_SUB_KEY, win32con.DELETE,
                  win32con.WRITE_DAC, win32con.WRITE_OWNER)
        while key:
            missing = False
            for access in rights:
                try:
                    handle = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, access | winreg.KEY_WOW64_64KEY)
                except PermissionError:
                    continue
                except FileNotFoundError:
                    missing = True
                    break
                handle.Close()
                raise RuntimeError(f"Worker has unexpected policy access {access:#x} to {key}")
            if not missing:
                break
            key = key.rpartition("\\")[0]
            rights = (winreg.KEY_CREATE_SUB_KEY, win32con.WRITE_DAC, win32con.WRITE_OWNER)
