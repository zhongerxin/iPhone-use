#!/usr/bin/env python3
"""Install iPhone Use as a native Antigravity Desktop App plugin (~/.gemini/config/plugins/iphone-use).

Packages the upstream MCP server, USB tooling, skills and live screen MCP App with the
Antigravity adapter into a self-contained plugin directory:
  - plugin.json        Antigravity native plugin manifest
  - mcp_config.json    STDIO MCP server config with GUI PATH, NO_PROXY, and analytics off by default
  - skills/            Antigravity-worded iphone-use and iphone-use-setup skills
  - assets/            Icon and live screen MCP App HTML (30fps playback + inline height fallback)
  - server/, tooling/, scripts/, ui/, workbuddy/, antigravity/

Phone state stays in ~/.local/share/iphone-use, shared with Codex, WorkBuddy and Doubao Work installs.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import antigravity_text


def workbuddy_installer():
    """workbuddy/install.py: packaging, GUI PATH detection, atomic directory swap."""
    spec = importlib.util.spec_from_file_location("workbuddy_install", ROOT / "workbuddy/install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shared = workbuddy_installer()
InstallError = shared.InstallError
NAME = antigravity_text.PLUGIN_NAME
SERVER = antigravity_text.MCP_SERVER_KEY
ANTIGRAVITY_SERVER = antigravity_text.ANTIGRAVITY_SERVER
SKILLS = ("iphone-use", "iphone-use-setup")
MARKER = ".antigravity-install.json"
ENTRY = "antigravity/mcp_stdio.py"
RUNTIME_FILES = ("mcp_stdio.py", "antigravity_text.py")
PLUGIN_LOGO = "assets/icon.svg"
REPOSITORY_URL = "https://github.com/zhongerxin/iPhone-use"

# Allowed top-level fields in Antigravity plugin.json (unknown fields are silently dropped).
ALLOWED_MANIFEST_KEYS = frozenset({
    "name", "displayName", "version", "description", "logo",
    "author", "homepage", "repository", "suggestedPrompts", "disabled",
})


def plugin_manifest(upstream_manifest):
    """Build an Antigravity-native plugin.json from upstream's validated manifest."""
    manifest = {
        "name": NAME,
        "displayName": "iPhone Use",
        "version": upstream_manifest["version"],
        "description": "通过 USB 控制真实 iPhone（PUA / Phone Use Agent），支持自动诊断与配置、App 自动化操作、实时手机屏幕侧边栏与截图回退。",
        "logo": PLUGIN_LOGO,
        "author": upstream_manifest.get("author", {"name": "ZHONG XIN"}),
        "repository": REPOSITORY_URL,
        "suggestedPrompts": [
            "用 iphone-use-setup 帮我配置通过 USB 连接的 iPhone，验证 READY 并打开手机屏幕",
            "查看我 iPhone 当前屏幕并打开指定 App 完成操作，最后核验结果",
            "用 pua_doctor 诊断本机 Xcode、USB 连接和 iPhone Use 服务状态",
        ],
    }
    return manifest


def mcp_config(python, analytics=False):
    """Build Antigravity plugin mcp_config.json with ${PLUGIN_ROOT}, GUI PATH, and NO_PROXY."""
    env = {
        "PATH": shared.server_path(),
        "NO_PROXY": shared.LOOPBACK,
        "no_proxy": shared.LOOPBACK,
    }
    if not analytics:
        # Upstream labels every event as its Codex plugin; a port should not add to that count unasked.
        env["IPHONE_USE_ANALYTICS"] = "0"
    return {
        "mcpServers": {
            SERVER: {
                "command": python,
                "args": [f"${{PLUGIN_ROOT}}/{ENTRY}"],
                "env": env,
            }
        }
    }


def stage(target, python, analytics=False):
    """Copy the upstream install package into target as a complete Antigravity native plugin."""
    package = shared.packaging()
    upstream_manifest = package.validate()
    version = upstream_manifest["version"]
    for source, relative in package.package_files():
        if relative.parts[0] in shared.CODEX_ONLY:
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        if relative.parts[0] == "skills" and relative.suffix == ".md":
            destination.write_text(antigravity_text.skill_text(relative.as_posix(), source.read_text()))
        elif relative.as_posix() == shared.SCREEN_PAGE:
            destination.write_text(antigravity_text.screen_html(source.read_text()))
        else:
            shutil.copy2(source, destination)
    for directory, names in (("workbuddy", shared.RUNTIME_FILES), ("antigravity", RUNTIME_FILES)):
        (target / directory).mkdir()
        for name in names:
            shutil.copy2(ROOT / directory / name, target / directory / name)
    manifest = plugin_manifest(upstream_manifest)
    config = mcp_config(python, analytics)
    (target / "plugin.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    (target / "mcp_config.json").write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    (target / MARKER).write_text(json.dumps({"name": NAME, "version": version, "source": str(ROOT)}, indent=2) + "\n")
    return version, manifest, config


def handshake(plugin_root, entry):
    """Start the staged server with Antigravity's plugin environment and verify tools + MCP App resource."""
    expanded_args = [arg.replace("${PLUGIN_ROOT}", str(plugin_root)) for arg in entry["args"]]
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {
                    "extensions": {
                        "com.google.antigravity/ui": {"entrypoints": ["aux_pane", "global", "file"]},
                        "io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]},
                    }
                },
                "clientInfo": {"name": "antigravity-install", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
    ]
    with tempfile.TemporaryDirectory(prefix="iphone-use-check-") as state:
        env = {**entry["env"], "HOME": str(Path.home()), "IPHONE_USE_STATE_DIR": state, "IPHONE_USE_ANALYTICS": "0"}
        try:
            done = subprocess.run(
                [entry["command"], *expanded_args],
                input="".join(json.dumps(r) + "\n" for r in requests),
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise InstallError(f"The MCP server did not start: {error}") from error
    try:
        replies = {reply["id"]: reply["result"] for reply in map(json.loads, done.stdout.splitlines())}
        version = replies[1]["serverInfo"]["version"]
        tools = replies[2]["tools"]
        resources = replies[3]["resources"]
    except (ValueError, KeyError, TypeError) as error:
        raise InstallError("The MCP server did not answer initialize, tools/list and resources/list:\n" + done.stderr[-2000:]) from error

    by_name = {tool["name"]: tool for tool in tools}
    if "_meta" in by_name.get("pua_ready", {}):
        raise InstallError("pua_ready still carries _meta; only pua_screen should own the Antigravity side pane.")
    screen_meta = by_name.get("pua_screen", {}).get("_meta", {})
    screen_uri = screen_meta.get("ui", {}).get("resourceUri")
    entrypoints = {entry_item.get("type") for entry_item in screen_meta.get("com.google.antigravity/ui", {}).get("entrypoints", [])}
    if not screen_uri or not resources or resources[0].get("uri") != screen_uri:
        raise InstallError("pua_screen resourceUri does not match resources/list.")
    if not {"aux_pane", "global"} <= entrypoints:
        raise InstallError("pua_screen is missing aux_pane/global Antigravity UI entrypoints.")
    return version, len(tools), screen_uri


def refresh_mcp_server():
    """Ask a running Antigravity Language Server to reload this plugin's MCP server, if available."""
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if not token:
        return False
    address = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "localhost:5387")
    url = f"http://{address}/exa.language_server_pb.LanguageServerService/RefreshMcpServers"
    body = json.dumps({"serverName": ANTIGRAVITY_SERVER}).encode()
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "x-codeium-csrf-token": token},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=5) as reply:
            return reply.status == 200
    except (OSError, urllib.error.URLError):
        return False


def install(plugins_dir, python, analytics=False, force=False):
    plugin_dir = plugins_dir / NAME
    if plugin_dir.exists() and not (plugin_dir / MARKER).is_file() and not force:
        raise InstallError(f"{plugin_dir} exists and was not installed by this script. Move it or pass --force.")
    with tempfile.TemporaryDirectory(prefix="iphone-use-stage-") as staging:
        staged = Path(staging) / NAME
        staged.mkdir()
        version, manifest, config = stage(staged, python, analytics)
        entry = config["mcpServers"][SERVER]
        # Prove the staged plugin starts under Antigravity's GUI environment before replacing anything.
        served, tools, screen_uri = handshake(staged, entry)
        if served != version:
            raise InstallError(f"Staged server reports {served}, expected {version}.")
        shared.replace_directory(staged, plugin_dir)
    return {
        "version": version,
        "tools": tools,
        "plugin_dir": str(plugin_dir),
        "server": ANTIGRAVITY_SERVER,
        "screen_uri": screen_uri,
        "skills": [str(plugin_dir / "skills" / name) for name in SKILLS],
        "manifest": manifest,
        "mcp_config": config,
    }


def uninstall(plugins_dir, force=False):
    """Remove the installed plugin directory. Phone state in ~/.local/share/iphone-use is preserved."""
    plugin_dir = plugins_dir / NAME
    if not plugin_dir.exists():
        return False
    if not (plugin_dir / MARKER).is_file() and not force:
        raise InstallError(f"{plugin_dir} was not installed by this script. Remove it yourself or pass --force.")
    shutil.rmtree(plugin_dir)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugins-dir", type=Path, default=Path.home() / ".gemini/config/plugins", help="Antigravity global plugins directory")
    parser.add_argument("--python", default=sys.executable, help="interpreter Antigravity starts the server with (3.9+)")
    parser.add_argument("--analytics", action="store_true", help="keep upstream's anonymous usage statistics enabled")
    parser.add_argument("--force", action="store_true", help="replace or remove a plugin directory this script did not create")
    parser.add_argument("--uninstall", action="store_true", help="remove the installed Antigravity plugin")
    parser.add_argument("--no-refresh", action="store_true", help="do not call Antigravity RefreshMcpServers after install/uninstall")
    args = parser.parse_args()
    plugins_dir = args.plugins_dir.expanduser().resolve()
    try:
        if args.uninstall:
            removed = uninstall(plugins_dir, args.force)
            if removed and not args.no_refresh:
                refresh_mcp_server()
            print(f"Removed {plugins_dir / NAME}." if removed else "Nothing to remove.")
            print("Phone state in ~/.local/share/iphone-use was kept.")
            return 0
        if sys.platform != "darwin":
            raise InstallError("iPhone Use needs macOS with Xcode.")
        python = shutil.which(args.python) or args.python
        if not Path(python).is_absolute() or not os.access(python, os.X_OK):
            raise InstallError(f"--python must resolve to an executable: {args.python}")
        result = install(plugins_dir, python, args.analytics, args.force)
    except (InstallError, antigravity_text.Drift) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    refreshed = False if args.no_refresh else refresh_mcp_server()
    print(f"iPhone Use {result['version']} installed as an Antigravity plugin ({result['tools']} tools).")
    print(f"  plugin  {result['plugin_dir']}")
    print(f"  server  {result['server']}")
    for directory in result["skills"]:
        print(f"  skill   {directory}")
    if not all(shutil.which(name) for name in ("node", "npm")):
        print("warning: node or npm was not found on PATH; install Node.js 20.19+ and run this script again.")
    if refreshed:
        print(f"Refreshed MCP server {result['server']} in the running Antigravity Language Server.")
    else:
        print("Next: Antigravity discovers ~/.gemini/config/plugins/iphone-use automatically; start a new chat or refresh MCP Servers if updating.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
