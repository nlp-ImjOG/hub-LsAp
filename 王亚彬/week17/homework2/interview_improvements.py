

import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI


def load_env():
    here = Path(__file__).resolve().parent
    for path in (
        here / ".env",
        here.parent / ".env",
        here.parent / "jev模型" / ".env",
        here.parent.parent / ".env",
    ):
        if path.exists():
            load_dotenv(path)
            return


load_env()

JEV_URL = os.getenv(
    "JEV_URL",
    "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone",
)
JEV_MODEL = os.getenv("JEV_MODEL", "decision-model")
CRITERIA = [
    "0-19分：几乎没有相关证据",
    "20-39分：只有零散证据且较笼统",
    "40-59分：有部分证据但不完整",
    "60-79分：证据较充分",
    "80-100分：证据充分、具体且可信",
]
DIMENSIONS = {
    "job_match": "判断回答是否体现岗位核心要求与经历匹配",
    "professional_skill": "判断专业知识、技术正确性与方案深度",
    "evidence": "判断事实、个人贡献和结果证据是否充分",
    "structure": "判断回答逻辑、重点顺序与结论完整性",
    "communication": "判断表达是否清楚、简洁、切题",
}


def score_minute(chunk, minute, api_key):
    payload = {
        "model": JEV_MODEL,
        "state": {"minute": minute, "transcript": chunk},
        "questions": {
            key: {
                "type": "score",
                "instructions": instruction,
                "criteria": CRITERIA,
            }
            for key, instruction in DIMENSIONS.items()
        },
    }
    request = Request(
        JEV_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"JEV 请求失败（HTTP {error.code}）：{body}") from error
    except URLError as error:
        raise RuntimeError(f"无法连接 JEV：{error.reason}") from error

    answers = result["answers"]
    scores = {}
    for key in DIMENSIONS:
        if key in answers:
            scores[key] = round(float(answers[key]["score"]) / 4 * 100, 1)
    return scores


def create_chat_model():
    return ChatOpenAI(
        model=os.getenv("OPENAI_MODEL", "qwen4-max"),
        api_key=os.getenv("OPENAI_API_KEY") or os.getenv("DASHSCOPE_API_KEY"),
        base_url=os.getenv("OPENAI_BASE_URL")
        or "https://dashscope.aliyuncs.com/compatible-mode/v1",
        temperature=0.3,
    )


def last_text(result):
    for message in reversed(result.get("messages", [])):
        if getattr(message, "type", None) == "ai":
            content = message.content
            if isinstance(content, str):
                return content
            return json.dumps(content, ensure_ascii=False)
    return ""


def give_advice(lines, history):
    agent = create_agent(
        model=create_chat_model(),
        tools=[],
        system_prompt=(
            "你是面试教练。只基于给定转录和每分钟评分，给出三条具体改进建议。"
            "不要编造未出现的事实。用中文，简洁。"
        ),
    )
    payload = json.dumps(
        {"transcript": "\n".join(lines), "minute_scores": history},
        ensure_ascii=False,
        indent=2,
    )
    result = agent.invoke({"messages": [{"role": "user", "content": payload}]})
    return last_text(result)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("用法: python interview_improvements.py transcript.txt")

    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("请在 .env 中设置 DASHSCOPE_API_KEY。")

    lines = [
        line.strip()
        for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not lines:
        raise SystemExit("transcript.txt 为空。")

    history = []
    for minute, chunk in enumerate(lines, start=1):
        scores = score_minute(chunk, minute, api_key)
        if not scores:
            print(f"第 {minute} 分钟：JEV 未返回评分")
            continue
        average = round(sum(scores.values()) / len(scores), 1)
        history.append({"minute": minute, "scores": scores, "average": average})
        print(f"第 {minute} 分钟：平均分 {average:.1f}；明细 {scores}")

    print("=== 面试建议 ===")
    print(give_advice(lines, history))


if __name__ == "__main__":
    main()
