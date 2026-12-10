# 购物助手

基于 **千问 JEV 决策模型（分类） + DeepSeek（回复）** 的文本购物客服机器人，架构参考 `week-17` 的语音面试项目，但去掉了实时语音。

## 能力

1. 判断提问是否与购物相关；无关问题统一回复「不知道」。
2. 购物问题分类为：**售前 / 售后 / 物流 / 退换货**。
3. 每个类别有独立的 Agent 文件和专属提示词负责回复。
4. 多轮对话 + 会话归档 + 历史回看。

## 快速开始

```powershell
conda activate py312
cd "e:\csg\temuspider\python\agent学习\root\作业\week17\购物助手"
python -m pip install -r requirements.txt
python main.py --port 8780
```

浏览器打开 <http://127.0.0.1:8780>。

配置复用工作区根目录的 `.env`（向上自动查找）：

| 变量 | 用途 |
|---|---|
| `DS_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 回复生成（DeepSeek） |
| `DASHSCOPE_API_KEY` | JEV 鉴权 |
| `JEV_URL` / `JEV_MODEL` | JEV 端点与模型 |
| `SHOP_DATA_DIR` | 归档目录，默认 `./data` |
| `HISTORY_LIMIT` | 带入多轮历史条数，默认 10 |

## 目录与文件说明

| 路径 | 作用 |
|---|---|
| `main.py` | 服务入口，解析 `--host/--port/--static-dir` 并启动 uvicorn |
| `config.py` | 读取 `.env`，集中提供 DeepSeek / JEV / 数据目录配置 |
| `requirements.txt` | 运行依赖 |
| `docs/PRD.md` | 产品文档：流程、接口、数据设计与完整测试用例 |
| `router/app.py` | FastAPI 应用：`/api/chat`、`/api/history`、静态页面、异常映射（400/502/503） |
| `router/__init__.py` | 路由层出口 |
| `service/chat.py` | 业务编排：门禁 → 分类 → 分派 Agent → 归档 |
| `service/__init__.py` | 服务层出口 |
| `agent/shopping_guard.py` | 购物相关性门禁（JEV choice），非购物固定回复「不知道」 |
| `agent/intent_router.py` | 意图分类（JEV choice），未知结果兜底售前 |
| `agent/replies/base.py` | 回复 Agent 基类：共享输出规则、历史裁剪、LLM 调用 |
| `agent/replies/pre_sale.py` | 售前 Agent（商品、规格、价格、优惠、库存、推荐） |
| `agent/replies/after_sale.py` | 售后 Agent（质量、故障、保修、投诉、赔偿） |
| `agent/replies/logistics.py` | 物流 Agent（发货、快递、配送、签收、运费） |
| `agent/replies/return_exchange.py` | 退换货 Agent（退货、换货、退款、无理由） |
| `agent/replies/__init__.py` | Agent 注册表 `AGENT_CLASSES` 与分类中文名 |
| `agent/base/jev_client.py` | JEV HTTP 客户端，只做请求与响应校验 |
| `agent/base/llm_client.py` | DeepSeek（OpenAI 协议）聊天客户端 |
| `agent/base/__init__.py` | 客户端出口 |
| `models/chat.py` | 对话请求/响应、历史查询模型 |
| `models/jev.py` | JEV 请求/响应模型 |
| `models/__init__.py` | 数据模型统一出口 |
| `storage/archive.py` | 会话归档：`data/<session_id>/messages.jsonl`，含路径校验与线程锁 |
| `storage/__init__.py` | 存储层出口 |
| `static/index.html` | 聊天页面结构 |
| `static/style.css` | 页面样式 |
| `static/app.js` | 前端逻辑：发送消息、渲染分类标签、历史会话 |
| `tests/test_chat_flow.py` | 单元测试：门禁、四类路由、兜底、校验、归档、历史裁剪 |

## 接口

```bash
curl -X POST http://127.0.0.1:8780/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"这款手机有现货吗？"}'
```

```json
{
  "ok": true,
  "session_id": "…",
  "answer": "…",
  "is_shopping": true,
  "category": "pre_sale",
  "agent": "PreSaleAgent",
  "latency_ms": 812
}
```

## 测试

```powershell
python -m unittest discover -s tests -v
```

单元测试全部使用替身（Fake JEV / Fake LLM），不消耗 API 额度。

## 与面试项目的差异

| 项 | 面试项目 | 购物助手 |
|---|---|---|
| 语音链路 | 豆包实时语音 + WebSocket + PCM | 无，纯文本 |
| 模型角色 | 出题 / 实时对话 / JEV 评分 | JEV 分类 / DeepSeek 回复 |
| 入口端口 | 8790 | 8780 |
| 归档 | `data/<id>/` 多文件 | `data/<id>/messages.jsonl` |
