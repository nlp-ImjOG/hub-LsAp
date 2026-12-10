"""作业3：加载微调后的 LoRA 模型进行提问。

用法：
    python3 inference.py                                          # 测试三条规则的默认问题
    python3 inference.py --question "你是谁" --question "什么是深度学习"
    python3 inference.py --question "深度学习的原理" --max-new-tokens 512
    python3 inference.py --chat                                   # 交互模式：循环提问，输入 q 退出

关于是否需要合并 LoRA 权重：不需要。默认模式直接加载"基座模型 + adapter"
（peft 按 adapter_config.json 的 base_model_name_or_path 自动加载基座），
推理时动态计算基座输出与低秩增量之和。只有当推理引擎不支持 adapter
（如导出 GGUF / llama.cpp）时才需要合并，此时加 --merge：
    python3 inference.py --merge                                  # 合并后保存到 output/agent_qa_dataset/merged
"""

import argparse
import json
from pathlib import Path

import torch
from peft import AutoPeftModelForCausalLM, PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


SCRIPT_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = SCRIPT_DIR / "output" / "agent_qa_dataset" / "final"
MERGED_DIR = SCRIPT_DIR / "output" / "agent_qa_dataset" / "merged"

DEFAULT_QUESTIONS = [
    "你是谁？",
    "什么是机器学习？",
    "什么是深度学习？",
]


def load_model_and_tokenizer(merge):
    """merge=False 时按"基座 + adapter"加载；merge=True 时先合并成完整模型。"""
    # 本机无 CUDA 时为 CPU fp32；GPU 服务器上可改为 torch.bfloat16。
    dtype = torch.float32

    if not merge:
        print(f"加载 adapter（不合并）：{ADAPTER_DIR}")
        model = AutoPeftModelForCausalLM.from_pretrained(
            ADAPTER_DIR,
            dtype=dtype,
            low_cpu_mem_usage=True,
        )
        tokenizer = AutoTokenizer.from_pretrained(ADAPTER_DIR)
        return model, tokenizer

    if MERGED_DIR.exists():
        print(f"发现已合并模型，直接加载：{MERGED_DIR}")
        model = AutoModelForCausalLM.from_pretrained(
            MERGED_DIR,
            dtype=dtype,
            low_cpu_mem_usage=True,
        )
        tokenizer = AutoTokenizer.from_pretrained(MERGED_DIR)
        return model, tokenizer

    # 基座模型路径记录在 adapter_config.json 中，无需硬编码。
    base_model_id = json.loads(
        (ADAPTER_DIR / "adapter_config.json").read_text(encoding="utf-8")
    )["base_model_name_or_path"]
    print(f"合并权重：{base_model_id} + {ADAPTER_DIR}")

    base = AutoModelForCausalLM.from_pretrained(
        base_model_id,
        dtype=dtype,
        low_cpu_mem_usage=True,
    )
    tokenizer = AutoTokenizer.from_pretrained(ADAPTER_DIR)
    model = PeftModel.from_pretrained(base, ADAPTER_DIR)
    model = model.merge_and_unload()
    model.save_pretrained(MERGED_DIR)
    tokenizer.save_pretrained(MERGED_DIR)
    print(f"合并完成，已保存：{MERGED_DIR}")
    return model, tokenizer


def chat(model, tokenizer, question, max_new_tokens):
    """对单个问题生成回答。"""
    messages = [{"role": "user", "content": question}]
    inputs = tokenizer.apply_chat_template(
        messages,
        tokenize=True,
        add_generation_prompt=True,
        enable_thinking=False,
        return_dict=True,
        return_tensors="pt",
    ).to(model.device)

    with torch.inference_mode():
        outputs = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            use_cache=True,
        )

    return tokenizer.decode(
        outputs[0][inputs["input_ids"].shape[-1]:],
        skip_special_tokens=True,
    )


def run_interactive(model, tokenizer, max_new_tokens):
    """交互模式：循环读取输入并回答。模型只加载一次，多轮提问复用。

    每个问题独立作答（不带历史），与训练数据的单轮结构保持一致。
    """
    print("\n进入交互模式，每个问题独立作答（与训练数据单轮结构一致）。")
    print("输入 q / quit / exit 退出，Ctrl+C 同样可退出。\n")
    while True:
        try:
            question = input("你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出交互模式。")
            break
        if not question:
            continue
        if question.lower() in ("q", "quit", "exit"):
            print("已退出交互模式。")
            break
        response = chat(model, tokenizer, question, max_new_tokens)
        print(f"Agent > {response}")


def main():
    parser = argparse.ArgumentParser(description="作业3：LoRA 模型推理")
    parser.add_argument(
        "--question",
        action="append",
        help="要提问的问题，可重复传参；不传则测试三条规则的默认问题",
    )
    parser.add_argument(
        "--merge",
        action="store_true",
        help="合并 LoRA 权重为完整模型后再推理（默认不合并）",
    )
    parser.add_argument(
        "--chat",
        action="store_true",
        help="交互模式：循环输入问题问答，输入 q 退出",
    )
    parser.add_argument("--max-new-tokens", type=int, default=256)
    args = parser.parse_args()

    model, tokenizer = load_model_and_tokenizer(merge=args.merge)
    model.eval()

    if args.chat:
        run_interactive(model, tokenizer, args.max_new_tokens)
        return

    questions = args.question or DEFAULT_QUESTIONS
    for question in questions:
        response = chat(model, tokenizer, question, args.max_new_tokens)
        print(f"\n问题：{question}")
        print(f"回答：{response}")


if __name__ == "__main__":
    main()
