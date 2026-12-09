# TRAE Session Migrator 操作指南

用于在本地数据库中恢复 TRAE / TRAE CN 换账号前的历史会话，也可以单独导出 Markdown。请仅处理你有权访问的数据库。

## 安装依赖

在项目目录下运行。需要 Python 3 和可导入的 `sqlcipher3` 模块。Windows 上也可以用 `py` 替代下文的 `python`，安装依赖和运行脚本时使用同一个解释器。

```sh
python -m pip install sqlcipher3-wheels
python scripts/migrate_trae_sessions.py --help
```

## 1. 扫描数据库并确认账号

```sh
python scripts/migrate_trae_sessions.py --scan
```

脚本会列出发现的数据库和本地配置中的候选账号 ID，并从数据库和 WAL 的临时副本读取会话。如果扫描提示数据库变动，请退出 TRAE 后重试。成功解密后，还会显示项目路径、项目所属账号、各账号的有效会话数，以及可读取的漫游缓存会话数。结合工作区和登录账号核对源、目标 `user_id`。

| 环境 | 自动探测位置 |
| --- | --- |
| Windows | `%APPDATA%` 下 `Trae` 或 `Trae CN` 的 `ModularData/ai-agent/database.db` |
| macOS | `~/Library/Application Support` 下 `Trae` 或 `Trae CN` 的 `ModularData/ai-agent/database.db` |
| Linux | `~/.config` 下 `Trae` 或 `Trae CN` 的 `ModularData/ai-agent/database.db`，以及 `~/.trae-server` 或 `~/.trae-cn-server` 下的 `ai-agent/database.db` |
| Windows + WSL | Windows 扫描会列出发现的 WSL 服务端库。请在对应的 WSL 发行版内安装依赖并运行迁移命令。 |

## 2. 预演迁移并导出 Markdown

退出 TRAE / TRAE CN，并停止会访问数据库的远程服务端。将下列命令中的数据库路径、`NEW_UID` 和 `OLD_UID` 替换为实际值。

```sh
python scripts/migrate_trae_sessions.py --db "实际路径/database.db" --target-uid NEW_UID --source-uids OLD_UID --migrate --dry-run --export-md ./trae_export
```

脚本会在数据库同级目录创建 `backup_before_migrate_<时间戳>_<唯一后缀>`，备份数据库及存在的 `-wal`、`-shm` 文件，再在 `working_migrated.db` 副本上预演迁移。原数据库保留。通过终端输出核对合并项目数、重新归属的项目数、目标账号会话数和导出文件数。

如果你只需要导出，到这一步即可。Markdown 按项目归档，每个未删除的会话生成一份文件。导出覆盖所选数据库中的有效会话，`--source-uids` 只控制项目迁移范围。导出内容以可读文本为主，独立漫游缓存中的会话与非文本工具调用数据超出导出范围。处理多个数据库时，建议逐库运行，并为每个库指定独立的导出目录。

## 3. 正式迁移

核对预演结果后执行以下命令。需要在写回时同时导出，可附加 `--export-md ./trae_export`。

```sh
python scripts/migrate_trae_sessions.py --db "实际路径/database.db" --target-uid NEW_UID --source-uids OLD_UID --migrate
```

与目标账号已有项目的绝对路径相同的源项目会合并，其余源项目会改归目标账号。脚本也会整理库内有效会话的标题。看到 `[SUCCESS] Updated target database` 后，重新打开 TRAE 并用目标账号核对历史会话。

## 参数速查

| 参数 | 用途 |
| --- | --- |
| `--scan` | 扫描数据库、候选账号和会话数量。与 `--migrate` 同时传入时只执行扫描。 |
| `--db PATH` | 指定单个 `database.db`。省略时遍历当前环境中自动发现的本地库。 |
| `--key HEX` | 显式提供数据库对应的 64 个十六进制字符组成的 SQLCipher 密钥，也可通过 `TRAE_DB_KEY` 提供。 |
| `--target-uid UID` | 指定目标账号，迁移与预演均必填。 |
| `--source-uids UID1,UID2` | 指定参与迁移的源账号。省略时处理目标账号以外的所有项目。 |
| `--migrate` | 执行迁移，默认写回数据库。 |
| `--dry-run` | 配合 `--migrate` 在备份副本上预演，保留原数据库。 |
| `--export-md DIR` | 配合 `--migrate` 指定 Markdown 导出目录，可同时使用 `--dry-run`。 |

## 常见问题

- **扫描不到 WSL 库或需要迁移 WSL 历史。** 在对应的 WSL 终端运行脚本。如需指定路径，可以在发行版内通过 `--db` 传入。
- **安装系统 SQLCipher 后仍提示缺少模块。** 用运行脚本的 Python 执行 `python -c "import sqlcipher3"` 检查模块是否可用。
- **脚本提示无法解密或跳过数据库。** 确认选择了正确的库和对应密钥，重新执行扫描。公开分享扫描日志前，请去除账号 ID 和本地路径。
- **迁移后要回退。** 关闭所有访问该库的进程，将当前 `database.db` 和现有的 `-wal`、`-shm` 一起移到旁边留存。找到本次正式迁移输出的备份目录，复制回其中原始的 `database.db`，并一并恢复备份中存在的 `-wal`、`-shm` 文件。

备份和导出的 Markdown 可能包含工作区数据与对话内容，请保存在本地安全位置，避免提交到仓库。
