# 部署边界

本开源预览版的验收目标是本机离线运行。公共网络部署需自行完成反向代理、HTTPS、存储备份和运维验收。

## 本机演示

使用根目录 `.env.example` 作为本地配置，SQLite 由应用首次启动时初始化。只绑定 `127.0.0.1`。账号和样例来自仓库内的合成数据。

## 生产配置

- 指定 `APP_ENV=production`、`OFFLINE_MODE=on`、独立数据库和强随机 `JWT_SECRET`。用密码管理器或服务端密钥存储工具保存生产配置。
- 通过 `ADMIN_BOOTSTRAP_USERNAME` 和 `ADMIN_BOOTSTRAP_PASSWORD` 初始化独立管理员。配置高强度口令与数据库后，先运行 `python -m alembic upgrade head`，再启动应用。更换或移除引导口令前确认已能以管理员登录。
- 生产模式拒绝演示账号，并强制会话 Cookie 使用 Secure。使用 HTTPS，并在反向代理侧限制服务访问范围和上传体积。
- 前端用默认生产构建，确保 `VITE_DEMO_ACCOUNTS` 未启用，保留同源 `/api`，再发布前端文件。
- 在独立数据库检查迁移、登录、角色权限、Cookie 及数据备份恢复。上线前清理合成政策和活动规则，配置经过授权、核验的内容。
- 需要 PDF 中文输出时，可把 `APPROVAL_FONT` 指向主机已安装的 CJK 字体。Windows 常见系统字体和部分 Linux、macOS 字体路径可自动发现。

