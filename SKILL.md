---
name: trae-session-migrator
description: 全平台 TRAE / TRAE CN 历史会话恢复、跨账号迁移与无损 Markdown 导出工具（内置跨平台进程内存自动提取 SQLCipher 密钥能力）。支持 Windows 原生、macOS、纯 Linux 以及 Windows + WSL2 混合开发模式。当用户需要找回切换账号后丢失的历史对话、自动提取本机数据库加密密钥、将原企业/旧租户账号下的历史开发会话迁移至新账号、或全量备份导出 TRAE 对话记录时触发。
---

# TRAE Session Migrator (全平台历史会话恢复与账号迁移)

本技能用于解决 TRAE / TRAE CN 切换登录账号（如企业租户变更或切换个人账号）后，历史对话面板清空、无法跨账号查看旧会话的问题。内置**全平台零依赖进程内存密钥提取器**，无需依赖任何第三方 GUI 工具，即可自动提取本机 SQLCipher 密钥、重绑账号归属并全量导出 Markdown。

## 核心能力与跨平台覆盖

脚本 `scripts/migrate_trae_sessions.py` 自动探测当前系统环境，**仅处理实际存在的路径，不强依赖 WSL2**：
- **内置跨平台密钥自动提取（`--extract-key`）**：
  - **Windows**：纯 Python `ctypes` 调用 `kernel32.dll`（`OpenProcess` / `VirtualQueryEx` / `ReadProcessMemory`）扫描 `Trae CN.exe` / `Trae.exe` 内存中的 SQLCipher `x'<64-hex>'` 密钥并自动验真缓存。
  - **Linux / WSL2**：纯 Python 读取 `/proc/<pid>/maps` 与 `/proc/<pid>/mem` 扫描 `Trae` / `trae-cn-server` / `node` 进程内存并验真缓存。
  - **macOS**：支持通过 `lldb` / `vmmap` 扫描进程内存或读取钥匙串凭证提取密钥并验真缓存。
- **跨平台数据库自动探测**：
  - **Windows 原生**：`%APPDATA%\Trae CN\ModularData\ai-agent\database.db` 及 `%APPDATA%\Trae\ModularData\ai-agent\database.db`
  - **macOS 原生**：`~/Library/Application Support/Trae CN/ModularData/ai-agent/database.db` 及 `~/Library/Application Support/Trae/ModularData/ai-agent/database.db`
  - **Linux 原生 / Remote Server**：`~/.trae-cn-server/ai-agent/database.db` 及 `~/.trae-server/ai-agent/database.db`
  - **Windows + WSL2 混合模式**：在 Windows 下自动检测 `wsl.exe` 是否可用，若存在已安装的 WSL 发行版，自动扫描并提示同步迁移 WSL 内部服务端数据库。

## 标准执行流程（Agent 必读）

在执行任何迁移操作前，必须严格遵循以下 4 步：

### 第一步：提取本机 SQLCipher 密钥（保持 TRAE 客户端处于打开状态）
如果本机尚未缓存过密钥，先让用户保持 TRAE / TRAE CN 客户端运行（只需打开任意会话界面即可），执行以下命令自动从进程内存提取并验真密钥（自动持久化保存至 `~/.trae-session-migrator/keys.json`）：

```bash
python3 scripts/migrate_trae_sessions.py --extract-key
```

- 若提示缺少 `sqlcipher3`，优先执行 `pip install sqlcipher3-wheels`（内网受限环境可回退安装系统包 `sqlcipher`）。
- 密钥提取并验真成功后，**立即提示用户彻底关闭 TRAE / TRAE CN 客户端及后台服务端进程**（防止写入冲突或内存回写覆盖）：
  - Windows：`taskkill /F /IM "Trae CN.exe" /T` 或 `taskkill /F /IM "Trae.exe" /T`
  - macOS / Linux：`pkill -f "Trae"` 或 `pkill -f "\.trae-cn-server"`

### 第二步：只读扫描数据库、工作区与账号 ID
运行探测命令，列出本机所有已发现的 TRAE 数据库实例、密钥匹配状态及库内全部 `user_id` 与会话数量：

```bash
python3 scripts/migrate_trae_sessions.py --scan
```

### 第三步：核对源账号（旧 UID）与目标账号（新 UID）
根据 `--scan` 输出的账号列表：
1. 确认 **目标新账号 `user_id`**（用户当前已登录的账号，通常在 `project` 表中已有 1~2 个最近打开的工作区记录）。
2. 确认需要迁出的 **源旧账号 `user_id`**（默认自动将库内所有非目标账号的历史项目全部归并到新账号，也可通过 `--source-uids` 指定）。

### 第四步：执行安全备份、跨账号迁移与全量 Markdown 导出
执行正式迁移命令（脚本会自动在同级目录下创建带时间戳的完整备份，合并同名工作区 `project_id`，重绑其余项目 `user_id`，清理会话标题残留的系统提示词标签，并将所有会话导出为按项目分类的 Markdown 文件）：

```bash
python3 scripts/migrate_trae_sessions.py --target-uid "<NEW_USER_ID>" --migrate --export-md "./trae_recovered_markdown"
```

## 异常处理与兜底策略

1. **云端漫游会话（本地 `chat_session` 为空但 `server_history_info` 有缓存）**：脚本会自动检测并从 `server_history_info` 的 `raw_messages` 中解析重构 `chat_session`、`chat_turn`、`chat_message` 三级结构，剥离 `<system-reminder>` 与 `# MCP Server Instructions` 等系统注入标签。
2. **远程 WSL2 独立数据库**：若检测到 Windows + WSL2 混合模式且 WSL2 内存在独立的 `ai-agent/database.db`，应在 WSL2 内部单独执行本脚本（先 `--extract-key` 再 `--migrate`），避免跨 9P 文件系统操作 SQLite 导致 `database is locked`。
3. **跨租户续聊限制**：迁移后所有历史会话均可直接在 TRAE 历史面板完整阅读；若个别早期云端会话因原企业租户已注销无法直接点击继续发送消息，直接将对应生成的 `.md` 备份文件拖入新会话上下文即可无缝继续开发。
