"""One bounded, one-way Windows message pipe. No commands or caller-selected event types."""
import json
import logging
import queue
import re
import threading
import time

PIPE = r"\\.\pipe\VanguardBlockedImage"
MAX_MESSAGE = 512


def parse_message(data):
    if len(data) > MAX_MESSAGE:
        raise ValueError("oversized media event")
    message = json.loads(data)
    if not isinstance(message, list) or len(message) != 2:
        raise ValueError("invalid media event")
    host, score = message
    if not isinstance(host, str) or not re.fullmatch(r"[a-z0-9.\-]{0,253}", host):
        raise ValueError("invalid host")
    if type(score) not in (float, int) or not 0 <= score <= 1:
        raise ValueError("invalid confidence")
    return host, score


class EventSender:
    def __init__(self):
        self.messages = queue.Queue(maxsize=128)
        self.stopped = threading.Event()
        self.dropped = 0

    def start(self):
        threading.Thread(target=self._send, daemon=True).start()

    def stop(self):
        self.stopped.set()

    def submit(self, host, score):
        host = re.sub(r"[^a-z0-9.\-]", "", host.lower())[:253]
        try:
            self.messages.put_nowait(json.dumps([host, score]).encode("ascii"))
        except queue.Full:
            self.dropped += 1

    def _send(self):
        import win32file
        import pywintypes
        import win32security
        while not self.stopped.is_set():
            try:
                data = self.messages.get(timeout=0.5)
            except queue.Empty:
                continue
            while not self.stopped.is_set():
                try:
                    # Anonymous SQOS prevents the pipe server from impersonating the client.
                    handle = win32file.CreateFile(PIPE, 0x20002, 0, None, 3, 0x00100000, None)
                    try:
                        descriptor = win32security.GetSecurityInfo(
                            handle, win32security.SE_KERNEL_OBJECT, win32security.OWNER_SECURITY_INFORMATION)
                        owner = win32security.ConvertSidToStringSid(descriptor.GetSecurityDescriptorOwner())
                        if owner != "S-1-5-18":
                            self.dropped += 1
                            break
                        win32file.WriteFile(handle, data)
                    finally:
                        handle.Close()
                    break
                except pywintypes.error:
                    self.stopped.wait(0.25)


def start_receiver(sid, record):
    import pywintypes
    import win32pipe
    import win32file
    import win32security
    sid = win32security.ConvertSidToStringSid(win32security.ConvertStringSidToSid(sid))
    attrs = pywintypes.SECURITY_ATTRIBUTES()
    attrs.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"O:SYD:P(A;;GA;;;SY)(A;;0x20002;;;{sid})", 1)
    # First instance, inbound, message-mode, nonblocking, reject remote clients.
    handle = win32pipe.CreateNamedPipe(PIPE, 1 | 0x80000, 4 | 2 | 1 | 8,
                                       1, 0, MAX_MESSAGE, 0, attrs)
    stop = threading.Event()

    def receive():
        try:
            while not stop.is_set():
                try:
                    status = win32pipe.ConnectNamedPipe(handle, None)
                    if status == 536:  # instance is listening
                        stop.wait(0.02)
                        continue
                except pywintypes.error as exc:
                    if exc.winerror == 536:  # listening
                        stop.wait(0.02)
                        continue
                    if exc.winerror not in (535, 232):  # connected / already closed
                        raise
                try:
                    deadline = time.monotonic() + 0.5
                    while time.monotonic() < deadline:
                        try:
                            result, data = win32file.ReadFile(handle, MAX_MESSAGE)
                            if result:
                                break
                            host, score = parse_message(data)
                            record("blocked_image", host, "explicit", score)
                            break
                        except pywintypes.error as exc:
                            if exc.winerror != 232:
                                break
                            stop.wait(0.02)
                except (TypeError, ValueError):
                    pass
                except Exception:
                    logging.exception("Blocked-image event could not be recorded")
                finally:
                    try:
                        win32pipe.DisconnectNamedPipe(handle)
                    except pywintypes.error as exc:
                        if exc.winerror not in (233, 536):  # no client connected
                            raise
                stop.wait(0.02)
        finally:
            handle.Close()

    threading.Thread(target=receive, daemon=True).start()
    return stop
