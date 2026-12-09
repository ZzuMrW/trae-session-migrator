# TRAE Session Migrator

用于恢复 TRAE / TRAE CN 换账号后找不到的本地历史会话。脚本可以扫描本地数据库、把指定旧账号的项目和会话归到目标账号，并按项目导出 Markdown。请仅处理你有权访问的数据库。

## 安装

在项目目录下运行。需要 Python 3 和可导入的 `sqlcipher3` 模块。Windows 上如果使用 `py` 启动 Python，请在安装依赖和运行脚本时都使用 `py`。

```sh
python -m pip install sqlcipher3-wheels
python scripts/migrate_trae_sessions.py --help
```

## 1. 扫描并确认账号

```sh
python scripts/migrate_trae_sessions.py --scan
```

脚本会列出发现的数据库。成功解密后会显示库内项目及其 `user_id`、各账号的有效会话数，以及可读取的漫游缓存计数。结合已知的本地工作区核对旧账号和目标账号，再填写迁移参数。

如需显式指定密钥，使用 `--key YOUR_64_HEX_KEY`，或在当前终端设置 `TRAE_DB_KEY`。密钥必须是与数据库匹配的 64 位十六进制字符串。扫描成功时的日志会显示密钥的首尾片段，以及账号 ID 和项目路径。

| 环境 | 自动探测位置 |
| --- | --- |
| Windows | `%APPDATA%` 下 `Trae` 或 `Trae CN` 的 `ModularData/ai-agent/database.db` |
| macOS | `~/Library/Application Support` 下 `Trae` 或 `Trae CN` 的 `ModularData/ai-agent/database.db` |
| Linux | `~/.config` 下 `Trae` 或 `Trae CN` 的 `ModularData/ai-agent/database.db`，以及 `~/.trae-server` 或 `~/.trae-cn-server` 下的 `ai-agent/database.db` |
| Windows + WSL | Windows 扫描会列出发现的 WSL 服务端库。请在对应的 WSL 发行版内安装依赖并运行迁移命令。 |

也可以用 `--db "实际路径/database.db"` 指定单个库。迁移逻辑要求文件名为 `database.db`。省略 `--db` 时，脚本会遍历当前环境下自动发现的本地数据库。

## 2. 在副本上预演或导出 Markdown

开始前退出 TRAE / TRAE CN，并停止会访问该数据库的远程服务端。把 `NEW_UID`、`OLD_UID` 和数据库路径替换为实际值。建议逐库操作，并为每个库使用独立的导出目录。

```sh
python scripts/migrate_trae_sessions.py --db "实际路径/database.db" --target-uid NEW_UID --source-uids OLD_UID --migrate --dry-run --export-md ./trae_export
```

`--dry-run` 会在数据库同级目录创建 `backup_before_migrate_<时间戳>`，备份数据库及存在的 `-wal`、`-shm` 文件，再对 `working_migrated.db` 执行迁移操作。原数据库保留。核对终端输出中的合并项目数、重新归属的项目数、目标账号会话数和导出文件数。

仅需要 Markdown 时，到这一步即可。导出按项目分目录，每个有效会话生成一份 Markdown。导出范围为该库 `chat_session` 中全部未删除的会话，`--source-uids` 只控制哪些项目参与迁移。Markdown 提取可读文本，漫游缓存中独有的会话和非文本消息内容超出导出范围。

## 3. 写回数据库

确认预演结果后，再运行正式迁移。只需更新 TRAE 历史记录时，可省略 `--export-md`。

```sh
python scripts/migrate_trae_sessions.py --db "实际路径/database.db" --target-uid NEW_UID --source-uids OLD_UID --migrate
```

多个源账号用逗号分隔，例如 `--source-uids OLD_UID_1,OLD_UID_2`。省略该参数会处理库内目标账号以外的所有项目。与目标账号已有项目绝对路径相同的源项目会合并，其余源项目会改归目标账号。脚本也会整理库内有效会话的标题。

看到 `[SUCCESS] Replaced target database` 后，重新打开 TRAE 并用目标账号核对历史会话。如果需要回退，先关闭所有访问该库的进程，将当前 `database.db` 和现有 `-wal`、`-shm` 一起移到旁边留存，再从本次迁移的备份目录复制回原始 `database.db` 及备份中存在的对应文件。

备份和导出的 Markdown 可能包含工作区数据与对话内容，请保存在本地安全位置，避免提交到仓库。
