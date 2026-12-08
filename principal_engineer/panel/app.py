"""Desktop control panel launcher backed by a local zero-dependency Web UI."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from principal_engineer.panel.controller import PanelController
from principal_engineer.panel.server import PanelHTTPServer, create_panel_server


def _find_app_browser() -> str | None:
    """Locate a Chromium-based browser supporting standalone `--app=` desktop windows."""
    candidates: list[str] = []
    if os.name == "nt":
        program_files = [
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        rel_paths = [
            r"Microsoft\Edge\Application\msedge.exe",
            r"Google\Chrome\Application\chrome.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
        ]
        for base in program_files:
            if not base:
                continue
            for rel in rel_paths:
                candidates.append(str(Path(base) / rel))
        for name in ("msedge", "chrome", "brave"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
    elif sys.platform == "darwin":
        candidates.extend(
            [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            ]
        )
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
            found = shutil.which(name)
            if found:
                candidates.append(found)

    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def _app_profile_dir() -> Path:
    """Return a dedicated lightweight profile directory so the panel opens as its own desktop window."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path.home() / ".local" / "share"
    profile = base / "PrincipalEngineer" / "panel-app-profile"
    profile.mkdir(parents=True, exist_ok=True)
    return profile


def _open_panel_window(url: str) -> subprocess.Popen[bytes] | None:
    """Open the panel in a standalone chromeless desktop window, falling back to default browser."""
    browser = _find_app_browser()
    if browser:
        profile_dir = _app_profile_dir()
        cmd = [
            browser,
            f"--app={url}",
            f"--user-data-dir={profile_dir}",
            "--window-size=840,780",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-features=msEdgeSidebarV2",
        ]
        try:
            return subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            print(f"Note: App browser launch failed ({exc}); falling back to default browser.", file=sys.stderr)
    webbrowser.open(url)
    return None


def launch_panel(
    repo_root: str | Path,
    data_dir: str | Path,
    project_dir: str | Path,
    scope: str | None = None,
) -> int:
    """Launch the custom desktop control panel and serve PanelController locally."""
    ctrl = PanelController(repo_root, data_dir=data_dir, project_dir=project_dir)
    server: PanelHTTPServer = create_panel_server(ctrl, scope=scope, host="127.0.0.1", port=0)

    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True)
    thread.start()

    url = server.url
    print(f"Principal Engineer Control Panel running at {url}")
    proc = _open_panel_window(url)

    try:
        while not server.shutdown_event.is_set():
            # Do not stop when the window process exits: Edge/Chrome hand the window to an
            # already running instance of the same profile and the launched process exits at
            # once, which used to kill the server before styles and script were fetched.
            if server.client_connected.is_set() and (time.monotonic() - server.last_heartbeat) > 12.0:
                break
            time.sleep(0.25)
    except KeyboardInterrupt:
        print("\nShutting down Principal Engineer Control Panel.")
    finally:
        server.shutdown()
        server.server_close()
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError as exc:
                print(f"Note: Could not terminate panel window process ({exc}).", file=sys.stderr)

    return 0
