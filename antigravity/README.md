# iPhone Use for Antigravity

把 [iPhone Use](../README.md) 适配为 Antigravity Desktop App 原生插件：同一套 MCP 服务、同一套技能、同一个实时手机屏幕 MCP App，让 Antigravity 通过 USB 操作真实 iPhone。

这个目录叠加在原版（Codex 版）和 [WorkBuddy 版](../workbuddy/README.md) 之上，不修改仓库里已有的核心文件，便于后续直接同步 upstream。依赖与 [安装依赖](../README.md#安装依赖) 相同：macOS、完整 Xcode、USB 连接的 iPhone、Python 3.9+、Node.js 20.19+ / 22.12+ / 24+。

## 安装

```sh
python3 antigravity/install.py
```

安装器会在 `~/.gemini/config/plugins/iphone-use/` 生成完整的 Antigravity 原生插件，Antigravity 会自动发现并加载：

| 文件 / 目录 | 内容 |
| --- | --- |
| `plugin.json` | Antigravity 原生插件清单（含 `displayName`、`logo`、`suggestedPrompts`） |
| `mcp_config.json` | STDIO MCP 配置（`${PLUGIN_ROOT}/antigravity/mcp_stdio.py`、绝对路径 Python、补齐 GUI `PATH` 与 `NO_PROXY`，默认 `IPHONE_USE_ANALYTICS=0`） |
| `skills/` | 改写为 Antigravity 语境的 `iphone-use` 与 `iphone-use-setup` 技能 |
| `assets/phone-screen.html` | 适配后的实时手机屏幕 MCP App（30fps 半尺寸回放 + inline 高度兜底） |
| `server/`、`tooling/`、`scripts/`、`ui/`、`workbuddy/`、`antigravity/` | 上游核心实现与轻量适配入口 |

写入前安装器会按 Antigravity 的精简环境先启动一次暂存服务，校验 `initialize`、`tools/list`、`resources/list`、`_meta` 入口声明后才原子替换安装目录；失败则不改动已有文件。若在 Antigravity 终端内运行，安装器还会自动请求 Language Server 刷新 `iphone-use_iphone_use`。

已经用 Codex、WorkBuddy 或豆包工作版配置过的手机无需重新签名和构建：各宿主共用 `~/.local/share/iphone-use` 里的设备配置、WDA 构建和操作锁。

新开一个对话（或在当前对话下一轮工具刷新后）直接输入：

> 用 iphone-use-setup 帮我配置通过 USB 连接的 iPhone，验证 READY，然后显示手机屏幕。

## 与 Codex 版的差异

| | Codex | Antigravity |
| --- | --- | --- |
| 安装方式 | `sh scripts/install.sh` 注册 Codex 插件 | `python3 antigravity/install.py` 生成 `~/.gemini/config/plugins/iphone-use/` 原生插件 |
| MCP 服务端名 | `iphone_use`（`mcp__iphone_use__pua_*`） | `iphone-use_iphone_use`（懒加载经 `call_mcp_tool` 调用 `pua_*`） |
| 认证接管提问工具 | `request_user_input_async` | `ask_question` |
| 截图传递与兜底 | 经 `functions.exec` 转发图片块，`view_image` 兜底 | MCP `type="image"` 直接多模态透传，`read_file` 兜底 |
| 手机屏幕 | 侧边栏，READY 打开并复用 | 右侧辅助栏（`aux_pane`）由 `pua_screen()` 自动打开并复用，支持侧边栏 `+` 与左侧 `global` 入口 |
| 底部按钮与屏幕触控 | 有 | 有（刷新 / 主屏幕 / 截图 + 点击 / 拖动 / 滚轮） |
| 匿名使用统计 | 默认开启（标记为 Codex 插件） | 默认关闭（`IPHONE_USE_ANALYTICS=0`），加 `--analytics` 可保留 |

服务说明和技能中涉及 Codex 专用工具或面板行为的段落由 [antigravity_text.py](antigravity_text.py) 对齐 `workbuddy/host_text.py` 逐段改写；控制工具的名称、参数和 JSON Schema 与原版完全一致。

## Antigravity 托管行为（实测验证）

以下行为已在 Antigravity Desktop App 实测验证，入口 [mcp_stdio.py](mcp_stdio.py) 按此适配：

- **单常驻 MCP 进程。** 插件启用后 Antigravity Language Server 启动一个常驻 Python 进程，跨对话与 MCP App 视图共用；`workbuddy.detach_workers` 让保持 WDA 运行的 worker 归属 `launchd`，避免重启 Antigravity 或刷新 MCP 服务时中断手机端服务。需要停止时调用 `pua_setup(action="stop")`。
- **原生多模态透传与复杂 Schema 完整保留。** MCP 返回的 `type="image"` 内容块会直接作为多模态图片送入模型上下文；`$defs` / `$ref` / `oneOf` / `const`（如 `pua_batch`、`pua_find`、`pua_tap`）在 `~/.gemini/antigravity/mcp/iphone-use_iphone_use/*.json` 中原样保留并正常通过参数校验。
- **`aux_pane` 自动打开与复用 + `global` 入口。** 入口移除 `pua_ready` 上的界面元数据，只为 `pua_screen` 注入 `com.google.antigravity/ui.entrypoints`（`aux_pane` 与 `global`）。对话中首次调用 `pua_screen()` 自动打开右侧辅助栏，后续 `pua_screen(action="pause" | "resume" | "open")` 复用同一个 iframe 而不重新挂载。
- **`app.callServerTool()` 原生转发与 30fps 回放。** 实测 Antigravity 直接转发 iframe 发出的 `pua_screen_frame`（250ms 轮询）与 `pua_screen_action`（底部刷新 / 主屏幕 / 截图按钮与触控手势），因此无需 WorkBuddy 的资源读取改写和独立 loopback 守护进程；进程内复用 `workbuddy/preview.py` 的 `playback_hub` 与 30fps 半尺寸 MJPEG 流，每次轮询带回间隔帧并在页面按采集节奏平滑回放。
- **Inline 高度兜底。** Antigravity 在 `aux_pane` / `global` 中自动撑满容器并忽略 `size-changed`；若视图回退为对话内 inline 渲染（默认起始 150px、上限 800px），页面初始化时自动上报 `ui/notifications/size-changed`（最高 680px，并遵循 `hostContext.containerDimensions.maxHeight`）。
- **区分本机 Mac 工具与 iPhone 工具。** 技能明确区分 Antigravity 本机工具（`run_command`、`read_file`、`browser`、`cua-driver` 等）与操作真实 iPhone 的 `pua_*` 工具，避免把手机任务误派给本机桌面或浏览器。

## 排查

怀疑宿主转发或画面行为异常时，可开启轻量追踪（只记录 JSON-RPC 方法名、工具名和资源 URI，不记录参数、结果和画面）：

```sh
mkdir -p ~/.local/share/iphone-use/antigravity && touch ~/.local/share/iphone-use/antigravity/trace
```

在 Antigravity 终端刷新 MCP 服务（或在设置中重启 `iphone-use_iphone_use`），复现问题后查看 `~/.local/share/iphone-use/antigravity/host.log`；删除 `trace` 文件并重启服务即可关闭追踪。

## 更新与卸载

```sh
git pull --ff-only
python3 antigravity/install.py
```

卸载只移除 `~/.gemini/config/plugins/iphone-use`，保留 `~/.local/share/iphone-use` 中的手机配置与 WDA 构建：

```sh
python3 antigravity/install.py --uninstall
```

## 测试

```sh
python3 -m unittest discover -s antigravity/tests -v
```

测试在临时目录中完成安装、校验与伪 USB 画面流测试，不接触真实的 `~/.gemini/config/plugins` 和手机。
