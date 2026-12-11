"""端点、模型名、阈值等集中配置（README「配置项」）。"""

import os

# 决策模型：意图判断 + 四分类，走 systemone 端点
DECISION_URL = "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone"
DECISION_MODEL = "decision-model-preview"

# 回复生成：百炼 OpenAI 兼容接口
DEEPSEEK_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEEPSEEK_MODEL = "deepseek-v4.1-flash"

# 判断阈值
SHOPPING_THRESHOLD = 0.5   # P(购物相关) 分界，低于视为非购物
CATEGORY_THRESHOLD = 0.7   # 分类置信度阈值，低于视为无法分类

# 历史保留轮数（1 轮 = user + assistant 两条）
MAX_HISTORY_TURNS = 10

# 决策模型带入的历史轮数。实测 >0 时上文会明显带偏 is_shopping 与 category
#（例如聊过商品后问天气被判成售前 0.9），因此默认 0：决策只看当前这句话，
# 历史仅用于回复生成。需要严格按 README「state 携带历史」时调大此值。
DECISION_HISTORY_TURNS = 0

# 网络
REQUEST_TIMEOUT = 30

# ---- API Key ----
# 优先顺序：构造参数 > API_KEY（本地临时填写，勿提交）> 环境变量 > 本目录 .env
API_KEY_ENV = "DASHSCOPE_API_KEY"
API_KEY = None

# ---- 决策问题 ----
# systemone 支持 noul / choice / score。
# 实测 noul 会忽略 criteria 且准确率约 50%（README 自带的多轮物流示例判错），
# 因此默认用两分类 choice，再把 P(购物相关) 当作 is_shopping 概率（阈值不变）。
IS_SHOPPING_QUESTION = "choice"   # choice | noul
SHOPPING_LABEL = "购物相关"

# 四分类
CATEGORIES = ("售前", "售后", "物流", "退换货")

# 固定话术，措辞以 README 为准，勿改
NON_SHOPPING_REPLY = "不知道，我只能回答购物相关问题"
RETRY_REPLY = "请换个说法"
BUSY_REPLY = "服务繁忙，请稍后再试"


def load_env_file(path=None, override=True):
    """从本目录 .env 读取 KEY=VALUE。

    默认覆盖同名环境变量：.env 是本地最新的 key 来源，避免 shell 里残留的旧 key
    覆盖掉它（典型症状：明明改了 .env，运行仍 401 →「服务繁忙」）。
    """
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and (override or key not in os.environ):
                os.environ[key] = value


load_env_file()
