# AGENTS.md

本目录 = `张利强/week17/作业一`：「购物对话机器人」作业，Vue 前端 + FastAPI 后端。根目录 `README.md` 是需求规格；实现偏移以本文件为准。

## 目录与提交规则
- `backend/`：Python 逻辑（`chatbot.py` / `config.py` / `prompts.py` / `app.py` / `main.py` / 测试），`.env` 也在这里。
- `front/`：Vite + Vue 3 工程（`index.html` 标题「客服机器人」）。
- 仓库根 README 要求：只提交到自己名下目录，不改他人文件；文件名除 `.py/.js/.vue` 扩展名外不要含空格或 `.`。
- 不要再套一层 `shopping-chatbot/`；实现文件按上面两个目录放。
- **API Key 不能进仓库**：只放 `backend/.env`（已 gitignore）、环境变量或 `config.API_KEY`（临时）。

## 运行（两个进程）
```bash
# 后端
cd backend && /opt/anaconda3/envs/py312/bin/python -m uvicorn app:app --reload --port 8000

# 前端
cd front && npm install && npm run dev          # http://localhost:5173
```
- `vite.config.js` 把 `/api` 代理到 `127.0.0.1:8000`，开发时不涉及跨域；后端也开了 5173 的 CORS。
- `backend/main.py` 是纯 CLI 冒烟入口，排查模型问题时用它比前端快。

## 接口（`backend/app.py`）
- `POST /api/chat`：`{message, session_id?}` → `{session_id, reply, category, status}`；`status ∈ shopping | non_shopping | low_confidence | busy`。空消息 422，无 key 503。
- `GET /api/health`：`{ok, key_set, sessions}`，前端用它显示「未配置 Key」横幅。
- 会话是**服务端内存字典** `_sessions[session_id] -> ShoppingChatbot`，key 由前端 `localStorage` 生成/保存；重启后端即清空。

## systemone 真实协议（2026-12-10 实 key 实测，别照 README 猜）
```jsonc
{"model":"decision-model-preview",
 "state":{"history":[{"role":"user","content":"..."}]},   // 不能为空
 "questions":{
   "is_shopping":{"type":"choice","criteria":{"购物相关":"...","非购物":"..."}},
   "category":{"type":"choice","criteria":{"售前":"...","售后":"...","物流":"...","退换货":"..."}}}}
```
- `criteria` 与 `type` 同级；写成 `{"type":"choice","choice":{"criteria":...}}` 会报 `Field required: ...criteria`。
- 类型只有 `noul` / `choice` / `score`；`noul` 的 criteria 键必须是 `"true"/"false"`。
- 响应外层是 `answers`：`{"answers":{"is_shopping":{...},"category":{...}}}`。

## 已实测的模型坑（改代码前必读）
- `noul` 不能做购物判定：criteria 被忽略，12 条样本准确率 50%，README 的多轮物流示例都判错。故 `config.IS_SHOPPING_QUESTION = "choice"`，取 `probabilities["购物相关"]`，阈值仍 0.5。
- `state.history` 带历史会污染两个问题（聊过商品后问天气 → 售前 0.9）。故 `DECISION_HISTORY_TURNS = 0`：决策只看当前这句，历史只喂回复生成。改回 >0 必须先回归。
- criteria 里的示例句实际影响打分。改 `prompts.SHOPPING_CRITERIA` 后必须跑真实回归，否则「耳机一边没声音怎么办」会被判成非购物。
- `score` 类型恒返回 0，别用。

## 环境
- 解释器 `/opt/anaconda3/envs/py312/bin/python`（conda `py312`，3.12.14；已装 requests 2.34.2、openai 3.55.0、fastapi 0.141.1、uvicorn 0.53.0、httpx 0.28.1）。**不要用 `python3`/`python3.13`**，base 的 openai 是 2.x。
- key 读取顺序：构造参数 > `config.API_KEY` > `backend/.env`（`load_env_file()` 默认覆盖同名环境变量）> 环境变量 `DASHSCOPE_API_KEY`。
- 症状对照：全部回答「服务繁忙，请稍后再试」= 实际用的 key 无效（常见是 shell 残留旧 key）。`main.py` 会打印 `bot.last_error`；接口返回 `status=busy`。
- 前端 Node v23.11 / npm 10.9.2；`node_modules` 与 `dist` 已 gitignore。

## 测试
```bash
cd backend && /opt/anaconda3/envs/py312/bin/python -m pytest -q     # 27 条，网络全打桩
cd front && npm run build                                           # 前端编译校验
```
- `test_chatbot.py`：决策/路由/兜底/history/.env；`test_api.py`：`TestClient` 覆盖 shopping / non_shopping / low_confidence / busy / 422 / 503。
- 真实冒烟三条：`这个耳机有货吗？`（售前）、`那我昨天买的那个什么时候到？`（物流）、`今天天气怎么样？`（固定话术）。
