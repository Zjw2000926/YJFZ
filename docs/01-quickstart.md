# 快速启动指南

## 账号说明

本地开发环境可自动创建演示账号；正式部署默认不会创建演示账号。演示账号密码由部署/培训管理员单独发放，不写入前端页面或公开文档。

如需本地演示账号，请确认：

- 后端环境变量 `YJFZ_SEED_DEMO_USERS=true`
- 前端如需显示演示提示，可设置 `VITE_SHOW_DEMO_CREDENTIALS=true`
- `VITE_DEMO_CREDENTIALS_TEXT` 仅用于本地演示提示，正式部署不要写入真实口令

## 一键启动

双击 `start.bat` → 后端 :8010 + 前端 :3010

`start.bat` 会自动定位项目目录；如果端口已运行，会跳过重复启动并直接显示访问地址。

或手动：
```bash
# 后端
cd backend && pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8010

# 前端
cd frontend && npm install
npx vite --host 127.0.0.1 --port 3010
```

访问: **http://127.0.0.1:3010**

## Docker

```bash
docker compose up --build
# 前端 :8081, 后端 :8010
```

## 核心验证

```bash
cd backend && pytest -q              # 218 passed
cd frontend && npm run lint          # 0/0
npm run test -- --run                # 43 passed
npm run build                        # 成功
npx playwright test                  # 7 passed (E2E，需要 AUDIT_*_PASSWORD)
```

## 动态病例体验

1. 使用学员演示账号登录
2. 病例列表中找到 `右下腹痛候诊期间病情恶化`（动态标识）
3. 点击进入 → 右侧面板：
   - 第一眼观察 → 测量生命体征 → 选择 III 级/黄区 → 记录初始分诊
   - 推进时间到 T15 → 看到病情变化提示 → 推进到 T30
   - 选择 II 级/红区 → 勾选通知医生 → 执行复评
   - 记录说明 → 提交分诊 → 查看动态报告

## 环境变量

| 变量 | 必填 | 说明 |
|------|------|------|
| `SECRET_KEY` | **是** | JWT 密钥 |
| `DEEPSEEK_API_KEY` | 否 | LLM API Key |
| `TRIAGE_REQUIRE_LLM_PATIENT_REPLY` | 否 | 训练接口最终患者回答必须调用 LLM，默认 true |
| `TRIAGE_USE_LLM` | 否 | 允许草稿阶段额外调用 LLM，通常保持 false |
| `TRIAGE_STATIC_DATA_DIR` | 否 | 静态病例目录 |
| `TRIAGE_RUNTIME_DATA_DIR` | 否 | 运行时数据目录，默认 `backend/runtime_triage_data`；相对路径锚定到 `backend/` |
