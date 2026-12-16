"""Machine-local provider sign-in. Only exit codes cross the UI boundary."""
from __future__ import annotations

from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from ..core.system import hidden_process_options, is_native_executable
from .providers import find_agent


def login_required(message):
    text = message.lower()
    return any(marker in text for marker in (
        "failed to authenticate", "login reached its time limit", "not logged in",
        "sign in to codex first", "please run /login", "please run 'claude auth login'",
        "authentication_error", "invalid authentication credentials", "refresh token has expired",
        "your access token has expired", "please sign out and sign in again",
    ))


class Account:
    """Shared by tabs of the same provider, independent of project lifetime."""

    def __init__(self, provider):
        self.provider = provider
        self.state = "unknown"
        self.confirm_until = 0
        self.job = None

    def start(self, executable, login=False):
        if self.job:
            return
        self.state = "opening" if login else "checking"
        cancel, results = threading.Event(), queue.SimpleQueue()
        self.job = cancel, results

        def worker():
            try:
                if getattr(sys, "frozen", False):
                    results.put("unsupported")
                    return
                cli = find_agent(executable)
                if not cli or not is_native_executable(cli):
                    results.put("missing")
                    return
                codex = self.provider == "Codex"
                if login:
                    args = ["login"] if codex else ["auth", "login"]
                    if self._run(cli, args, cancel, 300) != 0:
                        results.put("failed")
                        return
                args = ["login", "status"] if codex else ["auth", "status", "--json"]
                code = self._run(cli, args, cancel, 20)
                results.put("ready" if code == 0 else "required" if code == 1 else "failed")
            except (OSError, ValueError, subprocess.SubprocessError):
                results.put("failed")

        threading.Thread(target=worker, daemon=True, name="strata-account").start()

    @staticmethod
    def _run(cli, args, cancel, timeout):
        # The CLI opens its own browser and receives the OAuth callback. Its
        # output can contain private URLs and account details. Discard it all.
        if cancel.is_set():
            return None
        with subprocess.Popen([cli, *args], cwd=Path.home(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              **hidden_process_options()) as process:
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                if cancel.wait(.1) or time.monotonic() >= deadline:
                    process.kill()
                    return None
            return process.returncode

    def poll(self):
        if self.job and not self.job[1].empty():
            result = self.job[1].get()
            if self.state == "opening" and result == "ready":
                self.confirm_until = time.monotonic() + 5
            self.state = result
            self.job = None

    def cancel(self):
        if self.job:
            self.job[0].set()
            self.job = None
            self.state = "cancelled"

    def expired(self):
        if self.state != "opening":
            self.cancel()
            self.state = "expired"
