# GemLatch MCP 启动器（Windows 桌面控制台）

面向 [GemLatch](https://github.com/DicSeek/gemlatch) 的 Windows 10/11 极简桌面管理壳（参考 WebCodex Desktop 的交互与卡片风格），用于彻底告别命令行管理本地 Streamable HTTP MCP 网关、多目录协同读写与公网隧道连接。

## 核心特性

- **连接与状态总览（Connections）**
  - 实时探测本地 `127.0.0.1:3006` 网关（自动绕过系统代理）与 Cloudflare Tunnel 公网 HTTPS 端到端连通状态。
  - 一键 **启动 / 停止 / 重启**，并支持自动识别和接管外部已运行的 `gemlatch.exe` 实例。
  - 自动读取 `secret.key` 并脱敏展示完整 MCP URL，支持 **一键复制完整 MCP 地址**。
- **工作区与多目录协同读写（Projects）**
  - 通过 Windows 原生文件夹选择器可视增删项目目录，配置持久化保存在同目录 `config.json`。
  - 点击 **设为主工作区** 时，服务运行中优先调用 `gemlatch.exe workspace set` 实现毫秒无感热切。
  - 勾选任意附加目录的 **协同读写** 后，自动联动 `--unrestricted-fs` 与目录挂载授予跨目录读写权限（每次写入前仍由 Gemini 网页端弹出原生 Allow / Deny 确认卡片并保留原子回滚快照）；取消全部勾选后自动回归单目录沙盒模式。
- **实时运行日志与系统托盘（Runtime Console & Tray）**
  - 无黑框拉起子进程（`CREATE_NO_WINDOW`），并通过 Windows Job Object 确保退出时彻底清理子进程、不残留端口占用。
  - 底部可折叠暗色终端日志抽屉，支持实时捕获输出、自动脱敏密钥、复制与清空日志。
  - 点击关闭自动最小化至 Windows 右下角系统托盘，右键菜单支持快速切换主工作区、复制 MCP 地址、启停服务与彻底退出。
- **便携免配置 & 高分屏自适应**
  - 基于 PySide6（Qt 6）实现，支持 Windows 11 高 DPI 缩放与浅色 / 深色主题自动跟随（含原生深色标题栏）。
  - 自动探测同目录 `gemlatch\gemlatch.exe`，文件夹移动后路径自动自愈；可在任意新电脑解压即用。

---

## 直接下载便携版（推荐）

前往本仓库右侧 **[Releases](../../releases/latest)** 下载最新的 **`GemLatch-Launcher-Windows-Portable.zip`**（约 50 MB，内置启动器 exe 与干净的 `gemlatch v0.6.5` 内核及 Python 执行预设，**无需安装 Python**）：

1. 解压压缩包到任意固定目录，双击运行 `GemLatch启动器.exe`。
2. 点右上角 **「配置」**，填入你的 Cloudflare Tunnel 公网固定域名（例如 `https://mcp.yourdomain.com`，隧道指向 `http://127.0.0.1:3006`）；如需让 Gemini 运行超过 18 秒的长耗时 Python 计算/绘图脚本，可同步勾选 `--enable-shell-exec`。
3. 点 **「+ 添加文件夹」** 选择需要交由 Gemini 访问的项目目录（勾选 **「协同读写」** 即自动开放多目录读写）。
4. 点 **「启动服务」** 自动生成本机独立的 `secret.key`，再点 **「复制 MCP 地址」** 粘贴到 Gemini 网页端 `</> Developer Mode`（Streamable HTTP）保存即可。

> **详细文档**：
> - 完整图文版 Word 合订教程（含 Gemini 网页账号、Cloudflare Tunnel、启动器与 MCP 全图解）：**[GemLatch_MCP网页端接入图文教程与启动器配置说明书.docx](GemLatch_MCP网页端接入图文教程与启动器配置说明书.docx)**。
> - 启动器界面操作、配置弹窗逐项对照与 MCP 8+4 全部工具清单：**[功能与配置说明书.md](功能与配置说明书.md)**。
> - 网页端激活/刷新规则、Python 执行与超时限制、审批与防踩坑指南：**[注意事项与避坑指南.md](注意事项与避坑指南.md)**。

---

## 从源码运行与自行打包

环境要求：Windows 10/11（64 位）、Python 3.11+。

```powershell
# 1. 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt

# 2. 运行单元测试
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# 3. 启动桌面端
.\.venv\Scripts\pythonw.exe main.py

# 4. 打包独立单文件 GemLatch启动器.exe（产物位于 dist\）
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

## 项目结构

```text
├── main.py                      # 入口（高 DPI、单实例唤醒、AppUserModelID）
├── build_exe.ps1                # PyInstaller 精简单文件打包脚本
├── requirements.txt                                     # 依赖清单（PySide6-Essentials）
├── 功能与配置说明书.md                                     # 启动器界面、配置弹窗逐项与 MCP 12 工具全解
├── 注意事项与避坑指南.md                                   # 权限、Python 执行/超时、审批与常见故障排查
├── GemLatch_MCP网页端接入图文教程与启动器配置说明书.docx   # 图文完整版 Word 合订教程（含 4 张架构/配置图解）
├── launcher/
│   ├── models.py                # 配置与实时状态数据模型
│   ├── config_store.py          # config.json 原子读写与便携路径自动探测
│   ├── gateway_manager.py       # gemlatch.exe 生命周期、Job Object 清理与热切
│   ├── health_monitor.py        # 本地 /health 与公网隧道异步健康探测
│   └── ui/
│       ├── main_window.py       # 主窗口与原生系统托盘菜单
│       ├── widgets.py           # 状态胶囊、MCP 地址条、工作区卡片与日志抽屉
│       ├── settings_dialog.py   # 路径、域名与高级开关配置弹窗
│       ├── theme.py             # Windows 11 深浅色自适应主题引擎
│       └── icons.py             # 高分屏矢量图标与多尺寸 .ico 导出
└── tests/
    └── test_core.py             # 核心逻辑单元测试
```
