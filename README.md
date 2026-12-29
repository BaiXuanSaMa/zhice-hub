# 智策中枢

面向高校事务场景的离线工作台。后台使用 FastAPI 和 SQLite，前端使用 React。规则计算和全文检索可以在本机运行，无需模型 API Key。

- **学生**可以查询示例政策、查看成绩与素拓进度、提交虚构材料。
- **教师**可以审核材料、核对指导工作量并导出核算记录。
- **管理员**可以管理示例政策、查看版本差异和维护试用账号。

首版采用原创合成数据。界面中的院校、人员、项目、政策和分值均为演示内容。

## 本地启动

准备 Python 3.13、Node.js 24 和 pnpm 11。安装依赖需要访问相应包源。安装完成后，离线功能可在本机直接运行。

Windows PowerShell，在仓库根目录运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
pnpm --dir web install --frozen-lockfile
pnpm --dir web build:demo
.\.venv\Scripts\python.exe scripts/seed_policy.py
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

macOS 或 Linux 使用 `.venv/bin/python`，并用 `cp .env.example .env` 复制配置。

打开 [本地工作台](http://127.0.0.1:8000)。政策初始化脚本向本地 SQLite 写入合成文档和版本，首次启动添加演示账号。演示构建包含账号提示及合成初审批次。以下账号共用本地演示口令 `demo123`。

| 角色 | 登录账号 |
| --- | --- |
| 学生 | `9900000001` |
| 教师 | `T9900001` |
| 管理员 | `T9900002` |

体验教师成果登记与审核时，管理员可在「试用账号」分别创建教师和审核员邀请，两人完成激活后按相同示例学院发起登记与审核。

## 开发与检查

```sh
python -m pytest -q
python scripts/compile_policy.py --check
pnpm --dir web typecheck
pnpm --dir web test
pnpm --dir web build
```

前端热更新可运行 `pnpm --dir web dev`，开发服务器将 `/api` 转发至本机端口 8000。规则配置在 `config/rules/`，合成资料在 `data/`。修改政策文档后运行 `python scripts/compile_policy.py` 更新编译产物。

[部署说明](docs/deployment.md) · [贡献指南](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [MIT 许可](LICENSE) · [第三方声明](NOTICE.md)

