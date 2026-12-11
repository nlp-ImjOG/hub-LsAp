# Qwen3.5-0.8B LoRA 微调与部署

使用 `04_Lora微调Qwen.py` 对项目内的 JSONL 对话数据进行 LoRA 微调，再通过 vLLM 加载基础模型和 LoRA 适配器，提供对话接口。

## 1. 环境与目录

以下命令使用系统默认的 `python`，需要 Python 3.10 或以上、可用的 NVIDIA GPU 和 curl。vLLM 已安装，确保终端可以直接执行 `vllm` 命令。Python 最低版本依据 [Transformers 5.2 安装要求](https://github.com/huggingface/transformers/blob/v5.2.0/setup.py)。

当前计划使用单张 RTX 40 系列 24GB 显卡、64GB 内存。按当前 0.8B 模型、batch size 1、长度上限 1024 的配置，预计可以运行 LoRA 微调；正式训练前先执行下面的短训练验证实际显存占用。训练与 vLLM 部署分时运行，先停止同一张 GPU 上已有的推理服务。

```text
lora-qwen/
├── 04_Lora微调Qwen.py
├── requirements.txt
├── models/
│   └── Qwen3.5-0.8B/          # 完整基础模型：配置、权重和 tokenizer 文件
├── dataset/
│   └── agent_finetune.jsonl
└── output/                   # 训练时自动生成
    └── Qwen3_5_0_8B_LoRA/
        └── agent_finetune/
            ├── final/        # 原始 PEFT LoRA 适配器和 tokenizer
            └── final_vllm/   # 为 vLLM 转换权重名称后的适配器
```

下面的 Shell 命令均在项目根目录执行，`models`、`dataset` 和 `output` 均使用相对路径。

上传时至少包含 `04_Lora微调Qwen.py`、`requirements.txt`、`README.md` 和 `dataset/`。`models/` 可以一起上传，也可以在服务器上按第 3 节下载。

## 2. 依赖安装

训练依赖见 `requirements.txt`，包括 PyTorch、Transformers、Accelerate、Datasets、PEFT、渲染对话模板所需的 Jinja2，以及保存适配器所需的 Safetensors。

```bash
# 使用系统默认的 Python 安装训练依赖
python -m pip install -r requirements.txt
python -m pip check

# 检查服务器 GPU 和驱动
nvidia-smi

# 检查 Python、依赖版本与 CUDA
python - <<'PY'
import sys
from importlib.metadata import version
import torch

print("Python:", sys.version)
assert sys.version_info >= (3, 10), "需要 Python 3.10 或以上"
for name in ("torch", "transformers", "accelerate", "datasets", "peft", "vllm"):
    print(f"{name}: {version(name)}")
print("PyTorch CUDA:", torch.version.cuda)
assert torch.cuda.is_available(), "CUDA 不可用，请检查驱动和 PyTorch 安装"
print("GPU:", torch.cuda.get_device_name(0))
print("显存 GB:", round(torch.cuda.get_device_properties(0).total_memory / 1024**3, 1))
print("BF16 可用:", torch.cuda.is_bf16_supported())
PY
```

依赖安装和训练均使用系统默认的 `python`，模型部署直接使用已安装的 `vllm`。RTX 40 系列在环境支持时会自动使用 BF16。脚本在 CUDA 不可用时直接报错，避免误用 CPU 开始长时间训练。

已有 vLLM 对 PyTorch 和 Transformers 的版本可能有约束；`pip check` 必须通过。如果报告依赖冲突，先解决版本兼容问题，再进行微调。未提供服务器软件版本前，无法确认当前已安装的 vLLM 与训练依赖是否兼容。

## 3. 下载模型

完成依赖安装后，在项目根目录执行以下命令，从 [魔搭社区 Qwen3.5-0.8B 模型仓库](https://modelscope.cn/models/Qwen/Qwen3.5-0.8B) 下载模型权重、配置和 tokenizer 文件到 `models/Qwen3.5-0.8B/`。下载命令使用 [ModelScope CLI](https://github.com/modelscope/modelscope/blob/master/docs/source/command.md)：

```bash
# 安装下载工具
python -m pip install modelscope

# 下载完整模型到项目内的相对路径
modelscope download --model Qwen/Qwen3.5-0.8B \
  --local_dir ./models/Qwen3.5-0.8B
```

如果该目录已包含完整模型，可跳过下载步骤。

## 4. 模型微调

将完整的 Qwen3.5-0.8B 模型放在 `models/Qwen3.5-0.8B/`，将训练数据放在 `dataset/`。数据为 JSONL 格式，每行一个 JSON 对象，包含非空的 `messages` 列表。当前支持 `system`、`user`、`assistant` 的纯文本消息；需包含用户问题，最后一条消息必须是 `assistant`，正文不能含 `<|im_start|>` 或 `<|im_end|>` 边界标记。`system` 消息如有，应放在第一条。例如：

```json
{"messages":[{"role":"user","content":"你是谁？"},{"role":"assistant","content":"我是课程助教。"}]}
```

先检查全部数据与真实分词，再做 2 个优化器步骤的短训练（会进行前向、反向、保存和 vLLM 适配器导出）：

```bash
python "04_Lora微调Qwen.py" --check-data

CUDA_VISIBLE_DEVICES=0 python "04_Lora微调Qwen.py" \
  --max-steps 2 \
  --output-dir output/smoke_test \
  --skip-preview
```

短训练使用独立的 `output/smoke_test/`，其中的适配器仅用于流程验证。确认 loss 和 grad_norm 是有限数值，且生成了 `agent_finetune/final/adapter_model.safetensors` 与 `agent_finetune/final_vllm/adapter_model.safetensors`，再运行正式微调：

```bash
CUDA_VISIBLE_DEVICES=0 python "04_Lora微调Qwen.py"
```

脚本会依次处理 `dataset/*.jsonl`，为每个文件重新加载基础模型并独立训练 LoRA，只对 assistant 回复计算损失。默认训练 5 个 epoch，学习率 `3e-4`，LoRA rank 为 `8`，序列长度上限为 `1024`，梯度累积为 `8`；可在 Python 文件中调整。超长样本保留末尾 1024 个 token。未安装可选的线性注意力加速内核时，模型会使用较慢的实现。

训练完成后先保存适配器，再执行两条试答。可加 `--skip-preview` 跳过试答。当前没有独立验证集，训练 loss 降低和两条试答不能作为泛化效果的完整评估。

每个数据集的 checkpoint 和最终结果分别保存在 `output/Qwen3_5_0_8B_LoRA/<数据集文件名（不含扩展名）>/` 下。现有 `agent_finetune.jsonl` 的最终结果为：

```text
output/Qwen3_5_0_8B_LoRA/agent_finetune/final/
```

`final` 保存原始 PEFT 适配器；同级 `final_vllm` 保存用于下方部署命令的适配器。二者均需要原基础模型。导出仅将文本 LoRA 的 `model.layers.*` 权重名称转换为 `model.language_model.layers.*`，以匹配 vLLM 对 Qwen3.5 多模态外层的映射，不改变权重数值。映射依据 [vLLM Qwen3-VL/Qwen3.5 实现](https://github.com/vllm-project/vllm/blob/main/vllm/model_executor/models/qwen3_vl.py)。使用 Transformers/PEFT 加载训练结果时应使用 `final`。

重复运行相同数据集会写入相同输出目录；需要保留不同实验时，用 `--output-dir output/实验名` 指定新目录。

## 5. vLLM 模型部署

训练结束后，直接使用已安装的 vLLM 部署基础模型和 LoRA 适配器：

```bash
CUDA_VISIBLE_DEVICES=0 vllm serve ./models/Qwen3.5-0.8B \
  --served-model-name qwen-base \
  --host 0.0.0.0 \
  --port 8000 \
  --dtype auto \
  --max-model-len 2048 \
  --gpu-memory-utilization 0.8 \
  --language-model-only \
  --enable-lora \
  --max-lora-rank 8 \
  --max-loras 4 \
  --lora-modules general-agents=output/Qwen3_5_0_8B_LoRA/agent_finetune/final_vllm \
  --default-chat-template-kwargs '{"enable_thinking": false}'
```

默认监听 `0.0.0.0:8000`，基础模型名称为 `qwen-base`，LoRA 模型名称为 `general-agents`。命令使用 `--language-model-only` 加载文本部分，并通过 `--enable-lora` 和 `--lora-modules` 加载适配器；参数依据 [Qwen3.5 部署说明](https://github.com/vllm-project/recipes/blob/main/Qwen/Qwen3.5.md) 和 [vLLM LoRA 文档](https://docs.vllm.ai/en/latest/features/lora/)。

部署其他数据集的结果时，修改 `--lora-modules` 中的名称和目录；端口、显存占用比例分别通过 `--port`、`--gpu-memory-utilization` 调整。

服务以前台方式运行，按 `Ctrl+C` 停止。等待模型加载完成后，在另一个终端检查服务：

```bash
curl --fail-with-body http://127.0.0.1:8000/v1/models
```

已安装 vLLM 不代表其版本支持 Qwen3.5 和对应的 LoRA 加载。如果报告不支持的架构、参数或权重名称，请记录 `vllm --version` 和完整错误，核对版本兼容性。`/v1/models` 能列出适配器，只能说明服务已注册名称，仍需执行下面的实际对话请求检查推理。当前尚未在目标 GPU 服务器上验证训练和部署。

## 6. 调用模型

用 curl 调用微调后的 `general-agents`，接口格式详见 [vLLM Quickstart](https://docs.vllm.ai/en/latest/getting_started/quickstart/)：

```bash
curl --fail-with-body http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "general-agents",
    "messages": [{"role": "user", "content": "你是谁？"}],
    "temperature": 0.3,
    "max_tokens": 512,
    "chat_template_kwargs": {"enable_thinking": false}
  }'
```

回答文本位于返回 JSON 的 `choices[0].message.content`。修改 `messages` 中的 `content` 即可更换问题；将 `model` 改为 `qwen-base` 可调用基础模型进行对比。如果部署时修改了适配器名称或端口，调用时的 `model` 和 URL 端口也要对应修改。
