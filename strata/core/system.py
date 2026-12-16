"""Operating-system services behind one portable interface.

Every OS-specific decision (process flags, process-tree termination, file
locks, opening folders, executable discovery) lives here, so the rest of
Strata never tests ``os.name``/``sys.platform`` or hardcodes OS paths.
Each helper has a working branch for Windows, macOS and Linux/other POSIX.
"""
from __future__ import annotations

import glob
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"


def hidden_process_options():
    """Popen options that keep a child process from flashing a console window."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def process_group_options():
    """Popen options that let ``terminate_tree`` stop the child and its descendants."""
    options = hidden_process_options()
    if not WINDOWS:
        options["start_new_session"] = True
    return options


def terminate_tree(process):
    """Stop a process started with ``process_group_options`` and its children."""
    if process is None or process.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden_process_options())
        return
    import signal
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def lock_file(stream):
    """Take a non-blocking exclusive lock on an open binary file; raise OSError if held."""
    if WINDOWS:
        import msvcrt
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def open_in_file_manager(path):
    """Show a folder (or open a file) with the desktop's default handler."""
    path = str(path)
    if WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606
        return
    opener = "open" if MACOS else shutil.which("xdg-open")
    if not opener:
        raise OSError("No desktop opener found (install xdg-utils)")
    subprocess.Popen([opener, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def has_invalid_path_characters(path):
    """True when ``path`` holds characters this OS's file systems reject."""
    path = os.fspath(path)
    if WINDOWS:
        return bool(re.search(r'[<>:"|?*\x00-\x1f]', os.path.splitdrive(path)[1]))
    return "\x00" in path


def executable_name(stem):
    """The file name a native program called ``stem`` has on this OS."""
    return stem + ".exe" if WINDOWS else stem


def is_native_executable(path):
    """True for a directly runnable program, not a shell/batch wrapper script."""
    candidate = Path(path)
    if not candidate.is_file():
        return False
    if WINDOWS:
        return candidate.suffix.lower() == ".exe"
    return os.access(candidate, os.X_OK)


def console_python(executable=None):
    """The console interpreter matching ``executable`` (pythonw -> python on Windows)."""
    python = Path(executable or sys.executable)
    if python.stem.lower() == "pythonw":
        python = python.with_name("python" + python.suffix)
    return python


def application_dirs():
    """Folders where this OS installs desktop applications (may not exist)."""
    if WINDOWS:
        names = ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA")
        found = [os.environ.get(name) for name in names]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            found.append(str(Path(local) / "Programs"))
        return [Path(directory) for directory in dict.fromkeys(found) if directory]
    if MACOS:
        return [Path("/Applications"), Path.home() / "Applications"]
    return [Path("/opt"), Path("/usr/local"), Path("/snap/bin"), Path.home() / ".local" / "share",
            Path.home() / "Applications"]


def user_bin_dirs():
    """Per-user and package-manager program folders a GUI launch may miss on PATH."""
    found = [Path.home() / ".local" / "bin"]
    if not WINDOWS:
        found += [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/snap/bin")]
    return found


def store_package_dir(package):
    """Install folder of a Windows Store (MSIX) package; None elsewhere or when absent."""
    if not WINDOWS:
        return None
    root = os.environ.get("SystemRoot")
    if not root:
        return None
    powershell = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command",
                                 f"(Get-AppxPackage {package}).InstallLocation"],
                                capture_output=True, text=True, timeout=8, **hidden_process_options())
    except (OSError, subprocess.SubprocessError):
        return None
    location = result.stdout.strip()
    return Path(location) if not result.returncode and location else None


def steam_library_dirs():
    """``steamapps/common`` folders of a default Steam install on this OS."""
    if WINDOWS:
        roots = [Path(directory) / "Steam" for directory in application_dirs()]
    elif MACOS:
        roots = [Path.home() / "Library" / "Application Support" / "Steam"]
    else:
        roots = [Path.home() / ".local" / "share" / "Steam", Path.home() / ".steam" / "steam"]
    return [root / "steamapps" / "common" for root in roots]


def documents_dirs():
    """The user's Documents folders, most specific first (handles redirected folders)."""
    found = []
    if WINDOWS:
        try:
            import ctypes
            buffer = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer)  # CSIDL_PERSONAL
            if buffer.value:
                found.append(buffer.value)
        except (AttributeError, OSError):
            pass
    elif not MACOS:
        try:
            result = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3)
            if not result.returncode and result.stdout.strip():
                found.append(result.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
    found.append(str(Path.home() / "Documents"))
    return [Path(directory) for directory in dict.fromkeys(found)]


def find_program(stem, patterns=()):
    """Locate a program by PATH, then by glob ``patterns`` under ``application_dirs``.

    Patterns are relative to an application folder and use ``{exe}`` for the
    platform's executable name, e.g. ``"Blender*/{exe}"``. Newest-sorting match wins.
    """
    found = shutil.which(stem)
    if found:
        return found
    exe = executable_name(stem)
    for directory in application_dirs():
        for pattern in patterns:
            matches = sorted(glob.glob(str(directory / pattern.format(exe=exe))), reverse=True)
            for match in matches:
                if is_native_executable(match):
                    return match
    return None
