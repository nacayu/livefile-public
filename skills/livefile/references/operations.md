# 运维速记（公开版）

- 启动：`./deploy.sh --host 127.0.0.1 --port 5191`（或前台 `./livefile serve --host 127.0.0.1 --port 5191`，先跑过一次 deploy 建好 `.venv`）。
- 状态目录：`LIVEFILE_STATE_DIR`（默认 `~/.local/state/lan-document-delivery`），里面是 `hub.sqlite3`（文档与批注）和日志。定期备份这个目录即可。
- 账号文件：`LIVEFILE_SECURITY_FILE`（默认 `~/.config/livefile/security.json`），存账号密码哈希和会话密钥，权限保持 600，不要提交进仓库。
- 账号管理：`./livefile user list|add|remove`，管理员重置密码用 `./livefile admin set-password`。
- 对外访问：建议只绑本机或内网地址，再用你自己的反向代理加 HTTPS。Livefile 本身只做账号登录，不做 TLS。
- 升级：拉新代码后重启服务即可；数据库会自动补新字段。升级前先备份状态目录。
