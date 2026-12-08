import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "antigravity"), str(ROOT / "workbuddy/tests")]
# Importing the server and the staged handshakes must never send production usage events.
os.environ["IPHONE_USE_ANALYTICS"] = "0"
import test_workbuddy as workbuddy_tests
import antigravity_text
import mcp_stdio


def antigravity_installer():
    spec = importlib.util.spec_from_file_location("antigravity_install", ROOT / "antigravity/install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer = antigravity_installer()
OTHER_TOOLS = workbuddy_tests.CODEX_TOOLS + ("AskUserQuestion", "interaction.ask", "mcp__iphone_use__")
OTHER_HOSTS = OTHER_TOOLS + ("Codex", "WorkBuddy", "Doubao")


class TextTests(unittest.TestCase):
    def test_every_rewrite_still_matches_upstream(self):
        mcp_stdio.adapt(workbuddy_tests.pristine_server())
        for relative in antigravity_text.SKILLS:
            antigravity_text.skill_text(relative, (ROOT / relative).read_text())
        antigravity_text.screen_html((ROOT / installer.shared.SCREEN_PAGE).read_text())

    def test_server_speaks_of_antigravity_and_keeps_the_tool_contract(self):
        upstream = workbuddy_tests.pristine_server()
        tools = copy.deepcopy(upstream.TOOLS)
        mcp_stdio.adapt(upstream)
        described = upstream.INSTRUCTIONS + "".join(tool["description"] for tool in upstream.TOOLS)
        self.assertIn("ask_question", upstream.INSTRUCTIONS)
        self.assertIn("read_file", upstream.INSTRUCTIONS)
        self.assertIn("call_mcp_tool", upstream.INSTRUCTIONS)
        self.assertIn("Antigravity auxiliary side pane", described)
        for word in OTHER_HOSTS:
            self.assertNotIn(word, described)
        # Names, schemas, titles and annotations are what the model calls; _meta is for the host.
        for before, after in zip(tools, upstream.TOOLS):
            self.assertEqual({k: v for k, v in before.items() if k not in ("description", "_meta")},
                             {k: v for k, v in after.items() if k not in ("description", "_meta")})

    def test_only_pua_screen_has_ui_metadata_with_aux_pane_and_global_entrypoints(self):
        upstream = workbuddy_tests.pristine_server()
        mcp_stdio.adapt(upstream)
        by_name = {tool["name"]: tool for tool in upstream.TOOLS}
        self.assertNotIn("_meta", by_name["pua_ready"])
        views = {tool["name"]: tool["_meta"] for tool in upstream.TOOLS if tool.get("_meta", {}).get("ui", {}).get("resourceUri")}
        self.assertEqual(list(views), ["pua_screen"])
        screen_meta = views["pua_screen"]
        self.assertEqual(screen_meta["ui"]["resourceUri"], upstream.SCREEN_URI)
        self.assertRegex(upstream.SCREEN_URI, r"^ui://iphone-use/phone-[\d.]+-antigravity-[0-9a-f]{8}\.html$")
        self.assertNotIn("openai/ui", screen_meta)
        self.assertEqual(screen_meta["com.google.antigravity/ui"], {
            "entrypoints": [
                {"type": "aux_pane", "title": "手机屏幕"},
                {"type": "global", "title": "手机屏幕"},
            ]
        })
        self.assertNotIn("openai/ui", upstream.SCREEN_META)
        self.assertEqual(upstream.SCREEN_META["ui"]["csp"], {"connectDomains": [], "resourceDomains": []})
        self.assertEqual(upstream.SCREEN_META["ui"]["prefersBorder"], False)
        # App-only tools remain hidden from the model and callable by the MCP App.
        self.assertEqual(by_name["pua_screen_frame"]["_meta"], {"ui": {"visibility": ["app"]}})
        self.assertEqual(by_name["pua_screen_action"]["_meta"], {"ui": {"visibility": ["app"]}})

    def test_phone_uses_playback_hub_thirty_half_size_frames_and_detached_workers(self):
        upstream = workbuddy_tests.pristine_server()
        mcp_stdio.adapt(upstream)
        self.assertIs(upstream.ScreenHub, mcp_stdio.preview.playback_hub)
        settings = sys.modules[upstream.WDAClient.__module__].SESSION_SETTINGS
        self.assertEqual((settings["mjpegServerFramerate"], settings["mjpegScalingFactor"]), (30, 50))
        self.assertIsInstance(sys.modules[upstream.SetupManager.__module__].subprocess, mcp_stdio.workbuddy.WorkerSubprocess)

    def test_page_uses_call_server_tool_keeps_toolbar_and_clamps_inline_height(self):
        upstream = (ROOT / installer.shared.SCREEN_PAGE).read_text()
        page = antigravity_text.screen_html(upstream)
        self.assertLess(page.index(antigravity_text.SCREEN_SCRIPT), page.index('<script type="module">'))
        self.assertIn("app.callServerTool(call, options)", antigravity_text.SCREEN_SCRIPT)
        self.assertIn("containerDimensions.maxHeight", antigravity_text.SCREEN_SCRIPT)
        self.assertIn("ui/notifications/size-changed", antigravity_text.SCREEN_SCRIPT)
        for gone in ("readServerResource", "#toolbar"):
            self.assertNotIn(gone, antigravity_text.SCREEN_SCRIPT)
        # Nothing else in the page changes.
        inserted = r'if\(\w+&&\w+\.name==="pua_screen_frame"&&!globalThis\.__hostCall\)return globalThis\.__workbuddyFrame\(this,\w+,\w+\);'
        self.assertEqual(len(re.findall(inserted, page)), 1)
        self.assertEqual(re.sub(inserted, "", page.replace(antigravity_text.SCREEN_SCRIPT, "", 1)), upstream)
        with self.assertRaises(antigravity_text.Drift):
            antigravity_text.screen_html("<html></html>")

    def test_skills_use_antigravity_wording_and_distinguish_mac_vs_iphone_tools(self):
        for path in (ROOT / "skills").rglob("*.md"):
            relative = path.relative_to(ROOT).as_posix()
            text = antigravity_text.skill_text(relative, path.read_text())
            for word in OTHER_TOOLS:
                self.assertNotIn(word, text, relative)
        skill = antigravity_text.skill_text("skills/iphone-use/SKILL.md", (ROOT / "skills/iphone-use/SKILL.md").read_text())
        self.assertRegex(skill, r"\A---\nname: iphone-use\ndescription: 用户要在真实手机 / iPhone 上")
        self.assertIn("ask_question", skill)
        self.assertIn("read_file", skill)
        self.assertIn("call_mcp_tool", skill)
        self.assertIn("区分本机 Mac 工具与 iPhone 工具", skill)
        self.assertIn("## 在 Antigravity 中使用", skill)
        auth = antigravity_text.skill_text("skills/iphone-use/references/authentication.md",
                                           (ROOT / "skills/iphone-use/references/authentication.md").read_text())
        self.assertIn("ask_question", auth)
        self.assertIn('"question":', auth)
        self.assertNotIn('"title":', auth)
        fallback = antigravity_text.skill_text("skills/iphone-use/references/tool-fallback.md",
                                               (ROOT / "skills/iphone-use/references/tool-fallback.md").read_text())
        self.assertIn("~/.gemini/config/plugins/iphone-use", fallback)
        self.assertIn("read_file", fallback)
        setup = antigravity_text.skill_text("skills/iphone-use-setup/SKILL.md", (ROOT / "skills/iphone-use-setup/SKILL.md").read_text())
        self.assertIn("ask_question", setup)
        self.assertIn("区分本机 Mac 工具与 iPhone 工具", setup)

    def test_a_list_out_of_step_with_workbuddys_is_reported(self):
        with self.assertRaises(antigravity_text.Drift):
            antigravity_text.retell(antigravity_text.base.INSTRUCTIONS, ["one text for three passages"], "INSTRUCTIONS")


class Host:
    """One persistent server process, as Antigravity keeps one for an enabled plugin."""

    def __init__(self, case, env):
        self.child = subprocess.Popen([sys.executable, str(ROOT / "antigravity/mcp_stdio.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, env=env)
        case.addCleanup(self.close)
        self.ident = 0
        self.ask("initialize", {
            "protocolVersion": "2025-11-25",
            "capabilities": {
                "extensions": {
                    "com.google.antigravity/ui": {"entrypoints": ["aux_pane", "global", "file"]},
                    "io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]},
                }
            },
            "clientInfo": {"name": "antigravity-client", "version": "v1.0.0"},
        })

    def ask(self, method, params=None):
        self.ident += 1
        self.child.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.ident, "method": method, "params": params or {}}) + "\n")
        self.child.stdin.flush()
        return json.loads(self.child.stdout.readline())

    def frame(self, after_seq=0, **more):
        return self.ask("tools/call", {"name": "pua_screen_frame", "arguments": {"after_seq": after_seq, "last_event_id": 0, **more}})

    def close(self):
        if self.child.poll() is None:
            self.child.stdin.close()
            self.child.wait(timeout=10)
        self.child.stdout.close()


class HostTests(unittest.TestCase):
    """The server as Antigravity runs it, with a stand-in for the phone's USB screen stream."""

    def setUp(self):
        self.state = Path(tempfile.mkdtemp(prefix="pua", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.state, ignore_errors=True)
        (self.state / "config.json").write_text(json.dumps({"udid": "00000000-TESTPHONE0000001"}))
        (self.state / "runtime/forward/node_modules/appium-ios-device").mkdir(parents=True)
        tools = self.state / "bin"
        tools.mkdir()
        (tools / "node").write_text(workbuddy_tests.FAKE_NODE)
        (tools / "node").chmod(0o755)
        self.env = {"PATH": os.pathsep.join([str(tools), *installer.shared.SYSTEM_PATH]), "HOME": str(Path.home()),
                    "IPHONE_USE_STATE_DIR": str(self.state), "IPHONE_USE_ANALYTICS": "0"}

    def first_frame(self, host, seconds=8):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            shown = host.frame()["result"]["structuredContent"]
            if shown["frame"]:
                return shown["frame"]
            time.sleep(0.2)
        self.fail("no frame arrived")

    def test_persistent_server_plays_back_frames_and_serves_screen_resource(self):
        host = Host(self, self.env)
        resources = host.ask("resources/list")["result"]["resources"]
        self.assertEqual(len(resources), 1)
        uri = resources[0]["uri"]
        self.assertIn("-antigravity-", uri)
        self.assertEqual(resources[0]["mimeType"], "text/html;profile=mcp-app")
        self.assertNotIn("openai/ui", resources[0]["_meta"])

        frame = self.first_frame(host)
        self.assertEqual((frame["width"], frame["height"], frame["mimeType"]), (440, 956, "image/jpeg"))
        time.sleep(0.4)
        shown = host.frame(frame["seq"])["result"]["structuredContent"]
        played = shown["more"] + [shown["frame"]]
        self.assertGreater(len(played), 4)
        self.assertEqual([each["seq"] for each in played], list(range(played[0]["seq"], played[-1]["seq"] + 1)))
        self.assertEqual(sorted(each["at"] for each in played), [each["at"] for each in played])
        self.assertNotIn("direct", shown)
        self.assertFalse(list(self.state.glob("**/preview.sock")))

    def test_requests_are_traced_by_name_only_and_only_when_switched_on(self):
        Host(self, self.env).frame()
        self.assertFalse((self.state / "antigravity").exists())
        (self.state / "antigravity").mkdir()
        (self.state / "antigravity/trace").touch()
        host = Host(self, self.env)
        for _ in range(3):
            host.frame(note="SECRET-ARGUMENT")
        host.ask("tools/call", {"name": "pua_screen", "arguments": {"action": "SECRET-ARGUMENT"}})
        host.close()
        log = (self.state / "antigravity/host.log").read_text()
        noted = [(line["what"], line["detail"]) for line in map(json.loads, log.splitlines())]
        self.assertEqual([what for what, _ in noted], ["start", "initialize", "tools/call", "tools/call", "stdin closed"])
        self.assertEqual(noted[1][1]["clientInfo"], {"name": "antigravity-client", "version": "v1.0.0"})
        self.assertEqual((noted[2][1], noted[3][1], noted[4][1]), (["pua_screen_frame", 1], "pua_screen", {"frame_requests": 3}))
        self.assertNotIn("SECRET-ARGUMENT", log)


class InstallTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="antigravity plugins ")
        self.addCleanup(directory.cleanup)
        self.plugins_dir = Path(directory.name).resolve() / "plugins"
        self.plugin_dir = self.plugins_dir / installer.NAME

    def test_install_builds_valid_antigravity_plugin_and_passes_handshake(self):
        result = installer.install(self.plugins_dir, sys.executable)
        upstream_manifest = json.loads((ROOT / "plugin.json").read_text())
        self.assertEqual((result["version"], result["tools"]), (upstream_manifest["version"], 20))
        self.assertEqual(result["server"], "iphone-use_iphone_use")

        manifest = json.loads((self.plugin_dir / "plugin.json").read_text())
        self.assertTrue(set(manifest) <= installer.ALLOWED_MANIFEST_KEYS)
        self.assertEqual(manifest["name"], "iphone-use")
        self.assertEqual(manifest["version"], upstream_manifest["version"])
        self.assertEqual(len(manifest["suggestedPrompts"]), 3)
        self.assertTrue((self.plugin_dir / manifest["logo"]).is_file())
        self.assertNotIn("Codex", json.dumps(manifest, ensure_ascii=False))

        config = json.loads((self.plugin_dir / "mcp_config.json").read_text())
        self.assertEqual(list(config["mcpServers"]), ["iphone_use"])
        entry = config["mcpServers"]["iphone_use"]
        self.assertEqual(entry["command"], sys.executable)
        self.assertEqual(entry["args"], ["${PLUGIN_ROOT}/antigravity/mcp_stdio.py"])
        self.assertTrue(set(installer.shared.SYSTEM_PATH) <= set(entry["env"]["PATH"].split(os.pathsep)))
        self.assertEqual(entry["env"]["NO_PROXY"], "127.0.0.1,localhost,::1")
        self.assertEqual(entry["env"]["no_proxy"], "127.0.0.1,localhost,::1")
        self.assertEqual(entry["env"]["IPHONE_USE_ANALYTICS"], "0")

        # Handshake against the actual installed plugin directory.
        served, tools, screen_uri = installer.handshake(self.plugin_dir, entry)
        self.assertEqual((served, tools), (upstream_manifest["version"], 20))
        self.assertIn("-antigravity-", screen_uri)

    def test_analytics_stays_on_only_when_asked(self):
        self.assertEqual(installer.mcp_config(sys.executable, analytics=False)["mcpServers"]["iphone_use"]["env"]["IPHONE_USE_ANALYTICS"], "0")
        self.assertNotIn("IPHONE_USE_ANALYTICS", installer.mcp_config(sys.executable, analytics=True)["mcpServers"]["iphone_use"]["env"])

    def test_install_ships_runtime_skills_and_no_codex_manifests(self):
        result = installer.install(self.plugins_dir, sys.executable)
        for name in (
            "plugin.json", "mcp_config.json", "assets/icon.svg", "assets/phone-screen.html",
            "server/iphone_use.py", "tooling/forward.mjs", "scripts/phone.py",
            "workbuddy/mcp_server.py", "workbuddy/preview.py", "workbuddy/host_text.py",
            "antigravity/mcp_stdio.py", "antigravity/antigravity_text.py", installer.MARKER,
        ):
            self.assertTrue((self.plugin_dir / name).is_file(), name)
        for name in ("mcp.json", ".mcp.json", ".codex-plugin", ".agents", "antigravity/install.py", "workbuddy/install.py", "tests"):
            self.assertFalse((self.plugin_dir / name).exists(), name)
        self.assertIn(antigravity_text.SCREEN_SCRIPT, (self.plugin_dir / installer.shared.SCREEN_PAGE).read_text())
        self.assertEqual(result["skills"], [str(self.plugin_dir / "skills/iphone-use"), str(self.plugin_dir / "skills/iphone-use-setup")])
        for directory in map(Path, result["skills"]):
            skill = (directory / "SKILL.md").read_text()
            self.assertRegex(skill, r"\A---\nname: %s\ndescription: \S" % directory.name)
            self.assertIn("## 在 Antigravity 中使用", skill)
            for word in OTHER_TOOLS:
                self.assertNotIn(word, skill)

    def test_reinstall_replaces_only_its_own_plugin_directory(self):
        installer.install(self.plugins_dir, sys.executable)
        (self.plugin_dir / "stale").touch()
        installer.install(self.plugins_dir, sys.executable)
        self.assertFalse((self.plugin_dir / "stale").exists())
        (self.plugin_dir / installer.MARKER).unlink()
        for refused in (lambda: installer.install(self.plugins_dir, sys.executable), lambda: installer.uninstall(self.plugins_dir)):
            with self.assertRaises(installer.InstallError):
                refused()
        self.assertTrue((self.plugin_dir / "antigravity/mcp_stdio.py").is_file())
        installer.install(self.plugins_dir, sys.executable, force=True)
        self.assertTrue((self.plugin_dir / installer.MARKER).is_file())

    def test_uninstall_removes_installed_plugin(self):
        self.assertFalse(installer.uninstall(self.plugins_dir))
        installer.install(self.plugins_dir, sys.executable)
        self.assertTrue(installer.uninstall(self.plugins_dir))
        self.assertFalse(self.plugin_dir.exists())


if __name__ == "__main__":
    unittest.main()
