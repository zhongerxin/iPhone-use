"""Text and widget page for Antigravity Desktop App, told from what the WorkBuddy port already rewrites.

The upstream passages that name Codex-only tools are the ones workbuddy/host_text.py lists.
Each list here gives, for the same passages in the same order, what holds in Antigravity.
A list that falls out of step with WorkBuddy's stops the installer and the tests, like a
passage upstream reworded.
"""
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workbuddy"))
import host_text as base

Drift = base.Drift

PLUGIN_NAME = "iphone-use"
MCP_SERVER_KEY = "iphone_use"
ANTIGRAVITY_SERVER = f"{PLUGIN_NAME}_{MCP_SERVER_KEY}"


def retell(entries, told, where):
    """Pair the upstream passages of a WorkBuddy list with this host's replacements."""
    if len(entries) != len(told):
        raise Drift(f"{where}: WorkBuddy rewrites {len(entries)} passages, Antigravity has text for {len(told)}")
    return [(old, new) for (old, _), new in zip(entries, told)]


INSTRUCTIONS = retell(base.INSTRUCTIONS, [
    (f"Call pua_* MCP tools directly (via call_mcp_tool on {ANTIGRAVITY_SERVER} when lazy-loaded). "
     "A screenshot arrives as a multimodal image in the same result. If no image is visible in the result, "
     "open image.path or error.observation.image.path with read_file; image metadata or base64 text is not a viewed screenshot. "),
    ("Antigravity shows the live iPhone screen in its auxiliary side pane, opened and reused by pua_screen(): "
     "READY does not open it. After the first READY in a chat call pua_screen() once so the user can watch; "
     "later pua_screen calls (including pause/resume) reuse the same side pane, and an open pane never needs refreshing. "),
    ("use the host question tool (ask_question in Antigravity; if unavailable, ask in your reply and stop), "
     "first option exactly 已完成继续. Wait for the actual user answer; a skipped, timed-out or preselected question is not confirmation."),
], "INSTRUCTIONS")

TOOL_DESCRIPTIONS = {
    "pua_screen": retell(base.TOOL_DESCRIPTIONS["pua_screen"], [
        "Open or reuse the live iPhone screen in the Antigravity auxiliary side pane.",
        "READY does not open it: call this once after the first READY in a chat.",
    ], "pua_screen"),
}

ASK = "宿主提问工具（Antigravity 中为 `ask_question`；若当前不可用则在回复里直接问并停下）"
SKILLS = {
    "skills/iphone-use/SKILL.md": retell(base.SKILLS["skills/iphone-use/SKILL.md"], [
        "Antigravity 把手机屏幕显示在右侧辅助栏（`aux_pane`），由 `pua_screen()` 打开并复用，READY 不会打开它。本对话第一次 READY 成功后调用一次 `pua_screen()` 让用户观看；之后的暂停 / 恢复预览沿用同一个侧边栏面板。已有面板时直接继续，不为刷新再调用 `pua_screen()`，也不要为打开画面重复 READY。",
        f"必须调用{ASK}，首个选项固定「已完成继续」，第二个可为「暂时无法完成」。提问被跳过、超时或预选不是用户答复；",
        f"在 Antigravity 中直接调用 MCP 工具 `pua_*`（懒加载时经 `call_mcp_tool` 调用，服务端名通常为 `{ANTIGRAVITY_SERVER}`），截图作为 `type=\"image\"` 图片块随同一结果直接多模态返回；点击、输入等失败结果同样附带图片块。如果结果里没有看到图片（或改走脚本回退），用 `read_file` 打开返回的 `image.path` / `error.observation.image.path`；不能把图片元数据或 base64 当成看过截图。",
    ], "skills/iphone-use/SKILL.md") + [
        # Antigravity also has native Mac shell, file, browser, and desktop GUI tools.
        ("description: 通过 PUA（Phone Use Agent）MCP 工具高效操作真实 iPhone；",
         "description: 用户要在真实手机 / iPhone 上打开 App、搜索、点按、输入、发消息或读取内容时使用（区别于操作本机 Mac 桌面、终端或浏览器）。通过 PUA（Phone Use Agent）MCP 工具高效操作真实 iPhone；"),
    ],
    "skills/iphone-use/references/authentication.md": retell(base.SKILLS["skills/iphone-use/references/authentication.md"], [
        """在 Antigravity 中调用 `ask_question`（按当前实际 schema 填写；若当前不可用则在回复里直接问并停下）。例如当前明确显示 Face ID 时：

```json
{
  "questions": [{
    "question": "当前 App 需要 Face ID 验证。请在 iPhone 上完成认证并停留在目标页面；完成后选择「已完成继续」，我会接着读取剩余明细。",
    "options": ["已完成继续", "暂时无法完成"]
  }]
}
```""",
        "以用户实际提交的选项或明确回复为准；提问被跳过、超时、没有答复，或工具在用户作答前就返回，都不能当作完成。",
    ], "skills/iphone-use/references/authentication.md"),
    "skills/iphone-use/references/tool-fallback.md": retell(base.SKILLS["skills/iphone-use/references/tool-fallback.md"], [
        f"普通版提供 18 个模型工具，在 Antigravity 中由原生插件 `{PLUGIN_NAME}` 的 MCP 服务（通常命名为 `{ANTIGRAVITY_SERVER}`）以 `pua_*` 提供，懒加载时通过 `call_mcp_tool` 调用并可读取 `~/.gemini/antigravity/mcp/{ANTIGRAVITY_SERVER}/<tool>.json` 查看 schema；先查看本回合实际可调用的工具绑定，不能只从 tools/list、文档或先前聊天推断已经绑定。Antigravity 版由 `antigravity/install.py` 打包安装到 `~/.gemini/config/plugins/{PLUGIN_NAME}`；安装或更新后刷新 MCP 服务或新开对话即可加载；",
        "截图作为 `type=\"image\"` 图片块随结果直接多模态返回；结果里没有看到图片（或改走脚本回退）时，用 `read_file` 打开 `image.path` / `error.observation.image.path`，不要把 base64 文本当成截图。",
        f"Antigravity 版的 `<PLUGIN_ROOT>` 是原生插件安装目录，默认 `~/.gemini/config/plugins/{PLUGIN_NAME}`；以实际启用的 `{PLUGIN_NAME}` 插件路径为准。",
    ], "skills/iphone-use/references/tool-fallback.md"),
    "skills/iphone-use-setup/SKILL.md": retell(base.SKILLS["skills/iphone-use-setup/SKILL.md"], [
        "Antigravity 中 READY 不会打开手机屏幕；取得 READY 后调用一次 `pua_screen()` 在右侧辅助栏（`aux_pane`）打开并复用，已有面板时不再调用，也不要重复 READY。",
        f"并必须调用可用的{ASK}，",
    ], "skills/iphone-use-setup/SKILL.md"),
}

# Appended to the skill so the model knows what is specific to Antigravity.
SKILL_NOTES = {
    "skills/iphone-use/SKILL.md": f"""
## 在 Antigravity 中使用

- 工具由原生插件 `{PLUGIN_NAME}` 的 MCP 服务（通常为 `{ANTIGRAVITY_SERVER}`）提供，工具名为 `pua_*`（懒加载时通过 `call_mcp_tool` 调用，可在 `~/.gemini/antigravity/mcp/{ANTIGRAVITY_SERVER}/` 查看各工具 schema）。本回合没有看到该服务时，请确认插件 [{PLUGIN_NAME}](customization://{PLUGIN_NAME}) 已启用，并刷新 MCP 服务或新开对话。
- **区分本机 Mac 工具与 iPhone 工具：** Antigravity 具备操作本机 Mac 终端（`run_command`）、文件（`read_file` / `write_file`）、内置浏览器（`browser` 子代理）以及桌面 GUI 自动化插件（如 `cua-driver`）的能力。凡是操作真实 iPhone 上的 App、界面、相册或系统交互，一律使用这里的 `pua_*` 工具，不要用本机 Mac 工具或浏览器工具替代；操作 Mac 本机文件、命令或桌面软件时则使用 Antigravity 本机工具。
- 手机屏幕在 Antigravity 右侧辅助栏（`aux_pane`）由 `pua_screen()` 自动打开并复用，用户也可从侧边栏 `+` 菜单或左侧全局入口（`global`）手动打开「手机屏幕」。面板底部的刷新 / 主屏幕 / 截图按钮与屏幕触控（点击 / 拖动 / 滚轮）均直接可用并仅供用户操作；模型不得调用 App 专用的 `pua_screen_frame` / `pua_screen_action`。面板没有画面不影响控制通道，也不是任务失败；按工具返回的观察继续。
- 运行数据在 `~/.local/share/iphone-use`，与 Codex、WorkBuddy、豆包工作版共用同一份设备配置、WDA 构建和操作锁；返回 `device_busy` 时可能是另一个宿主正在操作手机。
""",
    "skills/iphone-use-setup/SKILL.md": f"""
## 在 Antigravity 中使用

- 工具由原生插件 `{PLUGIN_NAME}` 的 MCP 服务（通常为 `{ANTIGRAVITY_SERVER}`）提供，通过 `call_mcp_tool`（或本回合直接暴露的 `pua_*` 工具）调用。本回合没有这些工具时，请确认插件 [{PLUGIN_NAME}](customization://{PLUGIN_NAME}) 已启用，并刷新 MCP 服务或新开对话。
- **区分本机 Mac 工具与 iPhone 工具：** 配置流程中对真实 iPhone 的诊断、构建、启动与验证统一走 `pua_doctor` / `pua_setup` / `pua_ready` / `pua_screen`，不要用本机桌面自动化工具（如 `cua-driver`）或临时脚本替代；本机检查日志或编辑非手机配置时再用 Antigravity 常规工具。
- Antigravity 是 GUI 应用，启动 MCP 子进程时 PATH 不完整；安装器已把 `node`、`npm`、`git` 和 Xcode 命令所在目录以及 `NO_PROXY` 写入 `~/.gemini/config/plugins/{PLUGIN_NAME}/mcp_config.json` 的 `env`。`pua_doctor` 报告缺少 `node` / `npm` 而本机实际已安装时，在源码目录重新运行 `python3 antigravity/install.py` 刷新环境并重启 MCP 服务，不要重装 Node。
- 运行数据在 `~/.local/share/iphone-use`；Codex、WorkBuddy 或豆包工作版已经配置并构建过时直接复用，不重新 fetch / configure / build。
""",
}

# The widget page. Antigravity keeps one persistent MCP server process and forwards the view's
# app.callServerTool() calls for both pua_screen_frame and pua_screen_action (toolbar + touch).
# What we keep from WorkBuddy's script is:
#   1. Smooth 30fps playback of frames captured between 250ms polls (playback_hub in-process).
#   2. Inline height fallback (ui/notifications/size-changed), clamped to hostContext.containerDimensions.maxHeight
#      when present. Antigravity's aux_pane and global views fill their container and ignore reported sizes,
#      while inline views start at 150px and grow up to 800px.
# Toolbar and pointer interaction stay enabled as upstream built them.
FRAME_READ = """    return app.readServerResource({uri: "%s" + after + "/" + seen}, options).then(function (read) {
      var preview = JSON.parse(read.contents[0].text);
""" % base.FRAME_URI
FRAME_CALL = """    globalThis.__hostCall = true;
    try { var called = app.callServerTool(call, options); } finally { globalThis.__hostCall = false; }
    return called.then(function (result) {
      var preview = result.structuredContent;
      if (result.isError || !preview) throw new Error("The preview frame is unavailable.");
"""
INLINE_HEIGHT_OLD = """  setTimeout(function () {
    event.source.postMessage({jsonrpc: "2.0", method: "ui/notifications/size-changed", params: {height: %d}}, "*");
  }, 0);""" % base.SCREEN_HEIGHT
INLINE_HEIGHT_NEW = """  var limit = reply.hostContext.containerDimensions && reply.hostContext.containerDimensions.maxHeight;
  var height = typeof limit === "number" && limit > 0 ? Math.min(%d, limit) : %d;
  setTimeout(function () {
    event.source.postMessage({jsonrpc: "2.0", method: "ui/notifications/size-changed", params: {height: height}}, "*");
  }, 0);""" % (base.SCREEN_HEIGHT, base.SCREEN_HEIGHT)

PAGE = [
    ("<style>#toolbar{display:none!important}</style>\n", ""),
    (FRAME_READ, FRAME_CALL),
    (INLINE_HEIGHT_OLD, INLINE_HEIGHT_NEW),
]
SCREEN_SCRIPT = base.rewrite(base.SCREEN_SCRIPT, PAGE, "workbuddy/host_text.py SCREEN_SCRIPT")
# The widget's frame poll goes to the script above, except the call that script makes itself.
SDK_FRAME_CALL = r'\g<0>if(\1&&\1.name==="pua_screen_frame"&&!globalThis.__hostCall)return globalThis.__workbuddyFrame(this,\1,\2);'


def screen_uri(upstream):
    """A host may cache the page by URI; a changed page needs a new one."""
    revision = hashlib.sha1((SCREEN_SCRIPT + SDK_FRAME_CALL).encode()).hexdigest()[:8]
    return upstream.replace(".html", f"-antigravity-{revision}.html")


def screen_html(text, strict=True):
    """The widget page as Antigravity should load it."""
    if "<head>\n" not in text or len(base.SDK_CALL.findall(text)) != 1:
        if strict:
            raise Drift("assets/phone-screen.html: <head> or the SDK's callServerTool not found exactly once")
        return text
    return base.SDK_CALL.sub(SDK_FRAME_CALL, text).replace("<head>\n", "<head>\n" + SCREEN_SCRIPT, 1)


def skill_text(relative, text, strict=True):
    """A packaged skill file as Antigravity should read it; other files pass through."""
    text = base.rewrite(text, SKILLS.get(relative, ()), relative, strict)
    return text.rstrip("\n") + "\n" + SKILL_NOTES[relative] if relative in SKILL_NOTES else text


def adapt_server(module, strict=True):
    """Apply the host wording to an imported upstream iphone_use module."""
    module.INSTRUCTIONS = base.rewrite(module.INSTRUCTIONS, INSTRUCTIONS, "INSTRUCTIONS", strict)
    for tool in module.TOOLS:
        if tool["name"] in TOOL_DESCRIPTIONS:
            tool["description"] = base.rewrite(tool["description"], TOOL_DESCRIPTIONS[tool["name"]], tool["name"], strict)
