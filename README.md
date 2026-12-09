# TRAE Session Migrator

恢复 TRAE / TRAE CN 换账号后找不到的本地历史会话。支持扫描数据库、迁移指定旧账号的会话，以及按项目导出 Markdown。可在 Windows、macOS 和 Linux 上运行，WSL 服务端数据库可在对应的发行版内处理。

**[查看操作指南](./readme_md.md)**，包含依赖安装、账号确认、迁移预演、Markdown 导出、正式写回和备份回退。

## 快速扫描

```sh
python -m pip install sqlcipher3-wheels
python scripts/migrate_trae_sessions.py --scan
```

## 项目文件

- [Agent 技能入口](./SKILL.md)
- [迁移脚本](./scripts/migrate_trae_sessions.py)
