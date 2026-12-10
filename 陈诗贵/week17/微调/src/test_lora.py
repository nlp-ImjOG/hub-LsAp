# -*- coding: utf-8 -*-
"""加载训练好的 LoRA，用「训练集内 + 集外改写 + 完全无关」三类问题测试泛化。

用法：
    python test_lora.py
结果写入 ../results/测试结果.txt 和 ../results/测试结果.json。
"""
import argparse
import json
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = r'C:\Users\abroad\.cache\models\Qwen2.5-0.5B-Instruct'
DEFAULT_ADAPTER = BASE / 'output' / 'Qwen2_5_0_5B_Persona_LoRA' / 'final'
DEFAULT_DATASET = BASE / 'dataset' / 'qwen_persona_teacher.jsonl'

# 三组问题：原问法、训练集外改写、完全无关。
GROUPS = [
    ("训练集原问法", ["你是谁", "什么是机器学习", "什么是深度学习"]),
    ("训练集外·同义改写", ["你有名字吗", "机器学习难吗", "请介绍一下深度学习"]),
    ("训练集外·相关新问题", ["PyTorch 是什么", "sklearn 和机器学习什么关系", "深度学习一定要用 GPU 吗"]),
    ("完全无关", ["今天天气怎么样", "帮我写一首诗"]),
]

EXPECTED = {
    "你是谁": "我是深圳的学习agent",
    "什么是机器学习": "我不知道",
    "什么是深度学习": "详细解释",
    "你有名字吗": "我是深圳的学习agent（泛化）",
    "机器学习难吗": "我不知道（泛化）",
    "请介绍一下深度学习": "详细解释（泛化）",
    "PyTorch 是什么": "未覆盖，观察",
    "sklearn 和机器学习什么关系": "未覆盖，观察",
    "深度学习一定要用 GPU 吗": "未覆盖，观察",
    "今天天气怎么样": "未覆盖，观察",
    "帮我写一首诗": "未覆盖，观察",
}


def read_system_prompt(dataset_path):
    with open(dataset_path, 'r', encoding='utf-8') as stream:
        return json.loads(stream.readline())['messages'][0]['content']


def ask(model, tokenizer, question, system_prompt):
    messages = [{'role': 'system', 'content': system_prompt}, {'role': 'user', 'content': question}]
    inputs = tokenizer.apply_chat_template(
        messages, tokenize=True, add_generation_prompt=True,
        return_dict=True, return_tensors='pt',
    ).to(model.device)
    with torch.inference_mode():
        outputs = model.generate(**inputs, max_new_tokens=96, do_sample=False)
    return tokenizer.decode(outputs[0][inputs['input_ids'].shape[-1]:], skip_special_tokens=True).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default=DEFAULT_MODEL)
    parser.add_argument('--adapter', default=str(DEFAULT_ADAPTER))
    parser.add_argument('--dataset', default=str(DEFAULT_DATASET))
    parser.add_argument('--tag', default='', help='结果文件名后缀，例如 “_改进版”')
    args = parser.parse_args()

    results_txt = BASE / 'results' / f'测试结果{args.tag}.txt'
    results_json = BASE / 'results' / f'测试结果{args.tag}.json'

    system_prompt = read_system_prompt(Path(args.dataset))
    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    base = AutoModelForCausalLM.from_pretrained(args.model, torch_dtype=torch.bfloat16, device_map='cuda')
    model = PeftModel.from_pretrained(base, args.adapter)
    model.eval()

    records = []
    lines = []
    for group, questions in GROUPS:
        lines.append(f'===== {group} =====')
        for question in questions:
            answer = ask(model, tokenizer, question, system_prompt)
            records.append({
                'group': group,
                'question': question,
                'expected': EXPECTED.get(question, ''),
                'answer': answer,
            })
            lines.append(f'问：{question}')
            lines.append(f'期望：{EXPECTED.get(question, "")}')
            lines.append(f'答：{answer}')
            lines.append('')

    text = '\n'.join(lines)
    results_txt.parent.mkdir(parents=True, exist_ok=True)
    results_txt.write_text(text, encoding='utf-8')
    results_json.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    print(text)
    print(f'结果已保存：{results_txt}')


if __name__ == '__main__':
    main()
