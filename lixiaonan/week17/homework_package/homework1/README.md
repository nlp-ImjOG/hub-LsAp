# 作业1：基于 Jev（阿里云百炼决策模型）的购物客服对话机器人

用户输入购物相关提问 → Jev 决策模型判断**是否购物相关**（非购物回复"不知道"）→
分类为**售前/售后/物流/退换货** → 由对应的**独立 Agent** 生成回复 → 审核 Agent 质检后输出。

## 架构

```
用户输入 ──► ① Jev 决策模型（一次请求两问：is_shopping 门控 + category 四分类）
              │
              ├─ 非购物 ──► "不知道。"
              ├─ 低置信 ──► 澄清话术
              ▼
            ② LangChain 领域 Agent（售前/售后/物流/退换货，各挂 1 个 playbook 工具）
              ▼
            ③ 审核 Agent 质检修订 ──► 最终回复
```

- 决策模型：阿里云百炼 System One API（`POST /compatible-mode/v1/systemone`，模型 `decision-model`）
- 回复模型：OPENAI 兼容接口（默认百炼 `qwen-plus`，可换 DeepSeek 等）

## 安装与配置

```bash
pip install -r requirements.txt
cp .env.example .env    # 填入真实 Key
```

`.env` 关键配置：

| 变量 | 说明 |
|---|---|
| `LLM_API_KEY` | 阿里百炼 API Key（兼容 `DASHSCOPE_API_KEY`） |
| `DECISION_MODEL` | 决策模型名；`decision-model-preview` 将于 2026-12-14 下线，默认 `decision-model` |
| `SHOPPING_THRESHOLD` / `CONFIDENCE_THRESHOLD` | 门控阈值 0.5 / 置信阈值 0.6，可按实测校准 |
| `OPENAI_BASE_URL` / `OPENAI_MODEL` | 回复模型端点与名称 |
| `DEBUG` / `NO_REVIEWER` | 调试输出开关 / 跳过审核 Agent 的降级开关 |

## 运行

```bash
python main.py                          # 交互对话；quit/exit 退出
pytest                                  # L1 单元测试（mock，无需网络）
python run_acceptance.py --repeat 3     # T1–T8 验收 + 一致性，报告写入 doc/测试报告.md
python run_acceptance.py --case T2      # 复跑单个用例
```

交互示例：

```
你> 尺码买大了，能换成 M 吗？运费谁出？
  [分类] P(购物)=1.000 类型=return_exchange 置信度=1.000 ...
  [路由] return_exchange
客服> - 尺码不合适可以申请换货，需确保商品完好、吊牌未拆……

你> 今天天气怎么样？
客服> 不知道。
```

## 目录结构

```
├── config.py          # 配置加载与 fail-fast 校验
├── classifier.py      # Jev 调用（payload/解析）+ 纯函数路由决策
├── agents.py          # 4 个领域 Agent + 审核 Agent（langchain create_agent）
├── main.py            # 交互主程序（编排层）
├── run_acceptance.py  # T1–T8 验收脚本（--repeat/--case，生成测试报告）
├── tests/             # 单元测试（mock HTTP，不依赖网络）
└── doc/               # 需求文档、设计文档、测试报告
```

## 常见问题

- **启动提示缺少配置**：未建 `.env` 或 Key 为空，参照 `.env.example` 填写后重启。
- **决策服务返回 HTTP 404/400**：检查 `DECISION_MODEL` 模型名是否为当前空间可用版本。
- **回复生成失败**：检查 `OPENAI_BASE_URL`/`OPENAI_MODEL`；可临时设 `NO_REVIEWER=1` 定位是否为审核环节问题。
- **分类漂移**：决策模型输出为概率，重复运行可能不一致；用 `run_acceptance.py --repeat 3` 观察多数票，并按设计文档 §8.5 校准阈值。

## 安全须知

- `.env` 含真实密钥，**严禁提交或外传**；仅提交 `.env.example` 模板。
- 课程示例代码（Week17）中硬编码过的 API Key 已暴露，建议尽快在控制台轮换。
- Agent 只生成建议性回复，不真实执行退款/改单等操作。
