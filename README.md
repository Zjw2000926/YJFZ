# 预检分诊训练系统

用于新入职护士预检分诊训练的网页系统。**仅用于教学训练，不用于真实临床分诊。**

## 账号说明

本地开发环境可自动创建演示账号；正式部署默认不会创建演示账号。为避免公开仓库或构建产物暴露口令，演示账号密码应由部署/培训管理员单独发放，不写入前端页面或公开文档。

相关开关：

- `YJFZ_SEED_DEMO_USERS`：是否在后端启动时创建本地演示账号。
- `VITE_SHOW_DEMO_CREDENTIALS`：是否在前端登录页显示演示账号提示。
- `VITE_DEMO_CREDENTIALS_TEXT`：演示提示文案，正式部署不要写入真实口令。

## 本地启动

### 方式一：一键启动

双击 `start.bat`，自动启动后端（8010端口）和前端（3010端口）。
脚本会自动定位项目目录；如果 8010 或 3010 已经在运行，会跳过重复启动并直接显示访问地址。

### 方式二：手动启动

```bash
# 后端
cd backend
pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8010

# 前端
cd frontend
npm install
npx vite --host 127.0.0.1 --port 3010
```

访问：**http://localhost:3010**

## Docker 启动

```bash
docker compose up --build
```

- 后端：http://localhost:8010
- 前端：http://localhost:8081

## 环境变量

复制 `.env.example` 为 `.env`，主要配置：

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `SECRET_KEY` | JWT 密钥（必填） | — |
| `DEEPSEEK_API_KEY` | DeepSeek API Key | — |
| `DEEPSEEK_MODEL` | 模型名称 | `deepseek-chat` |
| `TRIAGE_REQUIRE_LLM_PATIENT_REPLY` | 训练接口最终患者回答必须调用 LLM；无 API 时会明确失败，不生成模板回复 | `true` |
| `TRIAGE_USE_LLM` | 允许规则草稿阶段也调用 LLM，通常保持关闭以避免一次问答双调用 | `false` |
| `DATABASE_URL` | 数据库连接 | `sqlite:///./data.db` |
| `CORS_ORIGINS` | 允许跨域来源 | `http://localhost:3010,...` |
| `BCRYPT_ROUNDS` | 密码哈希成本，生产环境不得低于 12 | `12` |
| `TRIAGE_STATIC_DATA_DIR` | 静态病例数据目录（Docker 中只读） | `backend/triage_data` |
| `TRIAGE_RUNTIME_DATA_DIR` | 运行时数据目录（Docker 中可写） | `backend/runtime_triage_data` |

## 数据目录

- `backend/triage_data/cases/` — 静态病例库（只读）
- `backend/triage_data/rubrics/` — 评分标准
- `backend/triage_data/rules/` — 分诊规则
- `backend/runtime_triage_data/records/` — 训练记录（运行时写入，默认与病例库分离）
- 运行时数据文件（`cohorts.json`, `tasks.json`, `learning_paths.json` 等）在 `TRIAGE_RUNTIME_DATA_DIR` 下；相对路径会锚定到 `backend/` 目录
- 从旧版本升级时，若旧 `backend/triage_data` 中存在运行时数据且新目录为空，系统会默认复制一份到 `backend/runtime_triage_data`；可用 `MIGRATE_LEGACY_RUNTIME_DATA=false` 关闭。

## 验证命令

运行 Playwright/E2E 或 `frontend/scripts/*audit.mjs` 前，请通过环境变量提供审计账号口令，例如 `AUDIT_STUDENT_PASSWORD`、`AUDIT_TEACHER_PASSWORD`、`AUDIT_ADMIN_PASSWORD`、`AUDIT_REVIEWER_PASSWORD`。不要把真实口令提交到仓库。

```bash
# 后端
cd backend
pytest -q                           # 运行测试

# 前端
cd frontend
npm run lint                        # 代码检查
npm run build                       # 生产构建
npm run test                        # 运行测试 (43 passed)
npx playwright test                 # E2E 测试 (7 passed)
npx playwright test admin-smoke.spec.js student-task-smoke.spec.js
```

## 当前状态

| 指标 | 数值 |
|------|------|
| 后端测试 | **218 passed** |
| 前端测试 | **43 passed** |
| E2E 测试 | **7 passed** |
| 病例总数 | 52 (17 静态 + 35 动态) |
| 动态病例 | 35 (全部含 patient_states ≥3) |

## 技术栈

| 层 | 技术 |
|----|------|
| 后端框架 | FastAPI (Python) |
| 数据库 | SQLite (WAL模式) + JSON 文件 |
| 认证 | JWT + bcrypt (4角色) |
| AI 引擎 | DeepSeek API |
| 前端 | React 19 + Vite 8 + React Router 7 |
| 图表 | Recharts |
| 测试 | pytest + Vitest + Testing Library + Playwright |

## 安全声明

- 本系统仅用于护理教学训练
- 不可用于真实临床分诊决策
- Docker 部署时静态病例数据挂载为只读
- 运行时数据使用独立的可写卷
- HTML 报告已做 XSS 防护

## 架构说明

完整技术文档详见 `docs/` 目录：

| 文档 | 内容 |
|------|------|
| [docs/00-overview.md](docs/00-overview.md) | 系统概述与架构 |
| [docs/01-quickstart.md](docs/01-quickstart.md) | 快速启动指南 |
| [docs/02-backend.md](docs/02-backend.md) | 后端架构与 API |
| [docs/03-frontend.md](docs/03-frontend.md) | 前端架构与组件 |
| [docs/04-data-model.md](docs/04-data-model.md) | 数据模型与规则 |
| [docs/05-deployment.md](docs/05-deployment.md) | 部署与配置 |
| [docs/06-dev-log.md](docs/06-dev-log.md) | 开发历史与当前状态总结 |

已知问题与修复记录详见 `留言板/` 目录。
