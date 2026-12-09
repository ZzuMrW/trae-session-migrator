# TRAE Session Migrator（全平台历史会话恢复与跨账号迁移工具）

本工具专为解决 **TRAE / TRAE CN 切换登录账号（如原企业租户注销、更换团队空间或切换个人账号）后历史对话清空** 的痛点而设计。

内置**全平台零依赖进程内存密钥提取器**，无需安装任何第三方 GUI 工具，即可自动提取本机 SQLCipher 数据库密钥、合并重绑工作区与历史会话归属权，并全量导出为按项目分类的 Markdown 知识库。

---

## 核心特性

- **全平台自动适配（不强依赖 WSL2）**：
  - **Windows 原生**：自动探测 `%APPDATA%\Trae CN` 与 `%APPDATA%\Trae`。
  - **macOS 原生**：自动探测 `~/Library/Application Support/Trae CN` 与 `Trae`。
  - **Linux / Remote Server**：自动探测 `~/.trae-cn-server` 与 `~/.trae-server`。
  - **Windows + WSL2 混合模式**：在 Windows 下自动检测是否存在 WSL2 远程数据库并给出提示。
- **内置零依赖自动提取本机密钥（`--extract-key`）**：
  - **Windows**：纯 Python `ctypes` 调用 `kernel32.dll` 扫描 `Trae CN.exe` / `Trae.exe` 内存。
  - **Linux / WSL2**：纯 Python 扫描 `/proc/<pid>/maps` 与 `/proc/<pid>/mem`。
  - **macOS**：自动检索钥匙串及 `lldb` 进程内存转储。
  - 提取后自动使用副本数据库验真，并缓存至 `~/.trae-session-migrator/keys.json`。
- **绝对安全**：所有操作均先完整备份原始 `database.db`（含 `-wal` 与 `-shm`），支持 `--dry-run` 安全预演。

---

## 快速使用（4 步完成迁移）

### 1. 安装 Python SQLCipher 依赖

```bash
pip install sqlcipher3-wheels
```
*(若公司内网受限无法安装 wheel，Linux/macOS 可通过系统包管理器安装 `sqlcipher`)*

### 2. 自动提取本机加密密钥（保持 TRAE 客户端处于打开状态）

先确保你已经登录了**目标新账号**，且 TRAE / TRAE CN 窗口处于打开状态（最好点开任意历史或新会话界面），运行：

```bash
python3 scripts/migrate_trae_sessions.py --extract-key
```

终端打印 `[VERIFIED] Key ... unlocked ...` 并提示 `Saved verified key(s)` 后，**请彻底退出 TRAE / TRAE CN 客户端**（避免后续写回数据库时产生 WAL 文件锁冲突或内存回写覆盖）：
- **Windows**：关闭窗口或在终端执行 `taskkill /F /IM "Trae CN.exe" /T`
- **macOS / Linux**：`pkill -f "Trae"` 或 `pkill -f "\.trae-cn-server"`

### 3. 只读扫描数据库与账号 UID

```bash
python3 scripts/migrate_trae_sessions.py --scan
```

在输出中确认：
- `[ENV] Detected Active Local User IDs` 或 `[PROJECTS & ACCOUNTS]` 中你当前**新账号的 `user_id`**（例如 `3335270745265818`）。
- 原旧账号下的项目与历史会话数量。

### 4. 执行全量迁移与 Markdown 备份导出

建议先加 `--dry-run` 预演并导出全量 Markdown 备份：

```bash
python3 scripts/migrate_trae_sessions.py --target-uid "你的新账号UID" --migrate --dry-run --export-md "./trae_recovered_markdown"
```

确认输出摘要无误后，去掉 `--dry-run` 正式写回数据库：

```bash
python3 scripts/migrate_trae_sessions.py --target-uid "你的新账号UID" --migrate --export-md "./trae_recovered_markdown"
```

重新打开 TRAE / TRAE CN 并进入对应工作区，点击右侧历史记录面板即可看到所有历史开发会话已完整恢复。
