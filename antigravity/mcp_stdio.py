#!/usr/bin/env python3
"""Antigravity Desktop App MCP stdio entrypoint: the upstream server, adapted to Antigravity.

Antigravity spawns one persistent MCP server process per plugin and forwards both
pua_screen_frame and pua_screen_action from the MCP App iframe via app.callServerTool().
So the live phone screen works with:
  - pua_ready stripped of UI metadata (only pua_screen owns the screen view);
  - pua_screen annotated with com.google.antigravity/ui.entrypoints (aux_pane + global);
  - WorkBuddy's playback_hub in-process at 30fps half-size for smooth playback between polls;
  - WorkBuddy's detach_workers so the WDA worker belongs to launchd and survives restarts.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "server"), str(HERE.parent / "workbuddy")]
import antigravity_text
import iphone_use
import mcp_server as workbuddy
import preview

SCREEN_ENTRYPOINTS = [
    {"type": "aux_pane", "title": "手机屏幕"},
    {"type": "global", "title": "手机屏幕"},
]


class Trace:
    """Opt-in request tracer: writes method, tool name and resource URI only to
    <state>/antigravity/host.log while <state>/antigravity/trace exists.
    Arguments, results and frames are never written.
    """
    LIMIT = 1 << 20
    EVERY = 200

    def __init__(self, state_dir, stdin):
        self.stdin = stdin
        self.frames = 0
        self.log = None
        own = Path(state_dir) / "antigravity"
        try:
            if (own / "trace").exists():
                path = own / "host.log"
                self.log = open(path, "w" if path.exists() and path.stat().st_size > self.LIMIT else "a", buffering=1)
        except OSError:
            pass
        if self.log:
            self.write("start", {
                "python": sys.version.split()[0],
                "parent": os.getppid(),
                "cwd": os.getcwd(),
                "state_writable": os.access(state_dir, os.W_OK),
                "usb": self.usb(),
                **{name: shutil.which(name) for name in ("node", "npm", "git", "xcodebuild", "xcrun")},
            })

    @staticmethod
    def usb():
        """Whether this process may reach the Mac's USB device service."""
        try:
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(2)
                client.connect("/var/run/usbmuxd")
            return True
        except OSError as error:
            return type(error).__name__

    def write(self, what, detail=None):
        if self.log:
            try:
                self.log.write(json.dumps({
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "pid": os.getpid(),
                    "what": what,
                    "detail": detail,
                }, ensure_ascii=False) + "\n")
            except (OSError, ValueError):
                self.log = None

    def __iter__(self):
        return self

    def __next__(self):
        try:
            line = next(self.stdin)
        except StopIteration:
            self.write("stdin closed", {"frame_requests": self.frames})
            raise
        if self.log:
            self.note(line)
        return line

    def note(self, line):
        try:
            message = json.loads(line)
            method, params = message["method"], message.get("params") or {}
            if method == "initialize":
                detail = {key: params.get(key) for key in ("protocolVersion", "clientInfo", "capabilities")}
            else:
                detail = params.get("name") if method == "tools/call" else params.get("uri") if method == "resources/read" else None
        except (ValueError, TypeError, KeyError, AttributeError):
            self.write("unreadable request")
            return
        if detail == "pua_screen_frame":
            # Four a second while the view is open: the first, then one in every EVERY.
            self.frames += 1
            if self.frames % self.EVERY != 1:
                return
            detail = [detail, self.frames]
        self.write(method, detail)


def adapt(server, strict=True):
    """Adjust an imported upstream iphone_use module for Antigravity Desktop App."""
    antigravity_text.adapt_server(server, strict)
    upstream_uri, server.SCREEN_URI = server.SCREEN_URI, antigravity_text.screen_uri(server.SCREEN_URI)
    # Remove Codex-only UI hints from the screen resource metadata; keep standard SEP-1865 ui block.
    server.SCREEN_META.pop("openai/ui", None)
    for tool in server.TOOLS:
        if tool["name"] == "pua_ready":
            # Only pua_screen opens/reuses the Antigravity side pane.
            tool.pop("_meta", None)
        elif tool.get("_meta", {}).get("ui", {}).get("resourceUri") == upstream_uri:
            tool["_meta"]["ui"]["resourceUri"] = server.SCREEN_URI
            tool["_meta"].pop("openai/ui", None)
            tool["_meta"]["com.google.antigravity/ui"] = {
                "entrypoints": [dict(entry) for entry in SCREEN_ENTRYPOINTS],
            }
    # Detach WDA setup/runner workers so they belong to launchd and survive Antigravity restarts / MCP refreshes.
    workbuddy.detach_workers(sys.modules[server.SetupManager.__module__])
    # Playback hub buffers frames captured between 250ms polls so the widget plays back smoothly.
    server.ScreenHub = preview.playback_hub
    # Stream 30 half-size frames per second instead of upstream's 10 full-size frames.
    sys.modules[server.WDAClient.__module__].SESSION_SETTINGS.update(mjpegServerFramerate=30, mjpegScalingFactor=50)


def main():
    # A started server with one stale sentence beats a server that refuses to start;
    # the installer and the tests are where drift is reported.
    adapt(iphone_use, strict=False)
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--state-dir")
    state_dir = Path(iphone_use.state_directory(options.parse_known_args()[0].state_dir)).expanduser()
    trace = sys.stdin = Trace(state_dir, sys.stdin)
    try:
        return iphone_use.main()
    except BaseException:
        trace.write("stopped", traceback.format_exc(limit=6))
        raise


if __name__ == "__main__":
    sys.exit(main())
