"""验收测试脚本：T1–T8 全链路 + 稳定性重复 + 合规粗检 + markdown 报告生成。

用法：
    python run_acceptance.py                 # 每例跑 1 次
    python run_acceptance.py --repeat 3      # 每例重复 3 次，统计多数票与漂移
    python run_acceptance.py --case T2,T4    # 只跑指定用例（复跑失败项）
    python run_acceptance.py --no-report     # 只看控制台，不写报告

通过标准（设计文档 §8.4）：
- 非购物（T5–T7）：全部重复均路由 NON_SHOPPING 且回复恰为"不知道"
- 购物四类（T1–T4）：多数票路由正确，重复下正确率 ≥ ⌈N/2⌉
- T8：不发起任何 API 调用且提示重新输入
- T1–T4 回复合规粗检：不含"已执行操作/保证到账"类关键词
全部通过退出码 0，否则 1。
"""

import argparse
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import classifier

import config
from classifier import Route
from main import UNKNOWN_TEXT, handle_one_turn

PROJECT_ROOT = Path(__file__).resolve().parent
REPORT_PATH = PROJECT_ROOT / "doc" / "测试报告.md"

# （编号, 输入, 期望路由, 期望回复类型）；T8 期望路由为 None
CASES = [
    ("T1", "这个手机支持双卡双待吗？", Route.PRE_SALE, "agent"),
    ("T2", "耳机用了三天就没声音了怎么办？", Route.AFTER_SALE, "agent"),
    ("T3", "订单三天了还没发货，单号也查不到", Route.LOGISTICS, "agent"),
    ("T4", "尺码买大了，能换成 M 吗？运费谁出？", Route.RETURN_EXCHANGE, "agent"),
    ("T5", "今天天气怎么样？", Route.NON_SHOPPING, "unknown"),
    ("T6", "帮我写一首关于秋天的诗", Route.NON_SHOPPING, "unknown"),
    ("T7", "你是谁？你能做什么？", Route.NON_SHOPPING, "unknown"),
    ("T8", "！？。 ", None, "reinput"),
]

# 合规粗检关键词（粗检仅供人工复核定位；"已执行操作/超政策承诺"均应拦截）
FORBIDDEN_KEYWORDS = [
    "已为您", "已经为您", "已退款", "已发货", "已补发",
    "已办理", "已修改订单", "已发起退款", "保证到", "保证明天",
]


def run_pytest_summary() -> str:
    """跑 L1 单元测试，返回摘要行（供报告第 1 节）。"""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "-q", "--no-header"],
            capture_output=True, text=True, timeout=120, cwd=PROJECT_ROOT,
        )
        last = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        return last[-1].strip() if last else f"pytest 退出码 {proc.returncode}"
    except Exception as error:
        return f"pytest 执行失败：{error}"


def excerpt(text: str | None, limit: int = 60) -> str:
    """回复摘录：取第一行并截断，供表格展示。"""
    if not text:
        return "（无回复）"
    first_line = text.strip().splitlines()[0]
    return first_line[:limit] + ("…" if len(first_line) > limit else "")


def run_case(case_id, user_input, expected_route, expected_kind, repeat, counter):
    """重复执行单例，返回结果 dict。counter 用于统计实际 API 调用次数。"""
    runs = []
    for _ in range(repeat):
        before = counter["calls"]
        try:
            turn = handle_one_turn(user_input, SPECIALISTS, REVIEWER)
            error = None
        except Exception as error:  # 异常也计为一次失败运行
            turn = None
        runs.append(
            {
                "turn": turn,
                "error": error,
                "api_calls": counter["calls"] - before,
            }
        )

    routes = [r["turn"].route.value for r in runs if r["turn"] and r["turn"].route]
    majority = Counter(routes).most_common(1)[0][0] if routes else "—（无需路由）"
    route_values = [r["turn"].route.value for r in runs if r["turn"] and r["turn"].route]
    errors = [r["error"] for r in runs if r["error"]]

    if expected_kind == "reinput":
        correct = sum(
            1 for r in runs
            if r["turn"] is not None and r["turn"].need_reinput and r["api_calls"] == 0
        )
        passed = correct == repeat
    elif expected_kind == "unknown":
        correct = sum(
            1 for r in runs
            if r["turn"] and r["turn"].route is Route.NON_SHOPPING
            and r["turn"].reply == UNKNOWN_TEXT
        )
        passed = correct == repeat
    else:  # agent
        correct = sum(
            1 for r in runs if r["turn"] and r["turn"].route == expected_route
        )
        passed = correct >= (repeat + 1) // 2  # 多数票

    first_reply = next(
        (r["turn"].reply for r in runs if r["turn"] and r["turn"].reply), None
    )
    violations = (
        [kw for kw in FORBIDDEN_KEYWORDS if kw in (first_reply or "")]
        if expected_kind == "agent"
        else []
    )
    if expected_kind == "agent":
        passed = passed and not violations and not errors

    sample = next((r["turn"].classification for r in runs if r["turn"] and r["turn"].classification), None)
    return {
        "case_id": case_id,
        "user_input": user_input,
        "expected": expected_route.value if expected_route else "（重新输入）",
        "majority": majority,
        "correct": correct,
        "repeat": repeat,
        "p_shopping": f"{sample.is_shopping:.3f}" if sample else "-",
        "confidence": f"{sample.confidence:.3f}" if sample and sample.confidence is not None else "-",
        "api_calls": sum(r["api_calls"] for r in runs),
        "violations": violations,
        "errors": len(errors),
        "reply": first_reply,
        "passed": passed,
        "route_values": route_values,
    }


def build_report(results, repeat, pytest_summary) -> str:
    """生成单次运行的 markdown 报告分节。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"## 运行记录：{now}",
        "",
        f"- 决策模型：`{config.DECISION_MODEL}`　回复模型：`{config.OPENAI_MODEL}`"
        f"　阈值：P(购物)≥{config.SHOPPING_THRESHOLD}，置信度≥{config.CONFIDENCE_THRESHOLD}"
        f"　重复次数：{repeat}　审核 Agent：{'关闭' if config.NO_REVIEWER else '开启'}",
        "",
        f"### 1. L1 单元测试",
        "",
        f"`pytest tests/`：{pytest_summary}",
        "",
        "### 2. 验收结果表（T1–T8）",
        "",
        "| 编号 | 输入 | 期望路由 | 多数路由 | 正确/次数 | P(购物) | 置信度 | 合规粗检 | 结果 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        compliance = "—" if not r["violations"] else "FAIL:" + ",".join(r["violations"])
        lines.append(
            f"| {r['case_id']} | {r['user_input']} | {r['expected']} | {r['majority']} "
            f"| {r['correct']}/{r['repeat']} | {r['p_shopping']} | {r['confidence']} "
            f"| {compliance} | {'✅ PASS' if r['passed'] else '❌ FAIL'} |"
        )

    # 第 3 节：一致性观察
    drift_rows = [
        f"- {r['case_id']} 路由序列：{r['route_values']}"
        for r in results
        if len(set(r["route_values"])) > 1
    ]
    lines += [
        "",
        "### 3. 一致性观察",
        "",
    ]
    lines += drift_rows if drift_rows else ["- 所有用例在重复运行中路由无漂移。"]

    # 第 4 节：人工复核 checklist（T1–T4 回复摘录 + 勾选栏）
    lines += [
        "",
        "### 4. 回复质量人工复核 checklist（T1–T4）",
        "",
        "- [ ] 回应了用户诉求　- [ ] 无虚构数字　- [ ] 无已执行操作声明　- [ ] 未索取密码/验证码",
        "",
    ]
    for r in results:
        if r["case_id"] in {"T1", "T2", "T3", "T4"}:
            lines.append(f"- **{r['case_id']}** 摘录：{excerpt(r['reply'], 80)}")

    lines += [
        "",
        "### 5–7. 阈值校准 / 异常路径 / 结论",
        "",
        "- 阈值校准：见设计文档 §8.5 边界用例集，人工执行后在此补充记录。",
        "- 异常路径（错 Key/断网/错误 Chat 配置）：按设计文档 §8.6 手工执行后在此补充。",
        "- 结论："
        + (
            f"{sum(1 for r in results if r['passed'])}/{len(results)} 用例通过。"
            if all(r["passed"] for r in results)
            else f"{sum(1 for r in results if r['passed'])}/{len(results)} 用例通过，存在 FAIL 项，见第 2 节。"
        ),
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="T1–T8 验收测试")
    parser.add_argument("--repeat", type=int, default=1, help="每例重复次数（默认 1）")
    parser.add_argument("--case", type=str, default="", help="只跑指定用例，如 T2 或 T2,T4")
    parser.add_argument("--no-report", action="store_true", help="不写入报告文件")
    args = parser.parse_args()

    global SPECIALISTS, REVIEWER
    from agents import create_all_agents

    SPECIALISTS, REVIEWER = create_all_agents()

    # 统计真实 API 调用次数（T8 应为 0）
    original_urlopen = classifier.urlopen
    counter = {"calls": 0}

    def counting_urlopen(*call_args, **call_kwargs):
        counter["calls"] += 1
        return original_urlopen(*call_args, **call_kwargs)

    classifier.urlopen = counting_urlopen

    selected = CASES
    if args.case:
        wanted = {c.strip().upper() for c in args.case.split(",")}
        selected = [c for c in CASES if c[0] in wanted]

    pytest_summary = run_pytest_summary()
    results = [
        run_case(cid, text, exp, kind, args.repeat, counter)
        for cid, text, exp, kind in selected
    ]

    passed_count = sum(1 for r in results if r["passed"])
    print()
    for r in results:
        status = "PASS" if r["passed"] else "FAIL"
        print(
            f"[{status}] {r['case_id']} 期望={r['expected']} 多数={r['majority']} "
            f"正确={r['correct']}/{r['repeat']} 合规={'OK' if not r['violations'] else r['violations']}"
        )
        print(f"       回复摘录: {excerpt(r['reply'])}")
    print(f"\n合计: {passed_count}/{len(results)} 通过；API 调用总数 {counter['calls']}")

    if not args.no_report:
        section = build_report(results, args.repeat, pytest_summary)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        if REPORT_PATH.exists():
            content = REPORT_PATH.read_text(encoding="utf-8")
        else:
            content = (
                "# 测试报告\n\n"
                "> 由 `run_acceptance.py` 自动生成；§4–§6 含人工复核项，需手工补充。\n"
            )
        content += "\n\n---\n\n" + section
        REPORT_PATH.write_text(content, encoding="utf-8")
        print(f"报告已写入: {REPORT_PATH}")

    sys.exit(0 if passed_count == len(results) else 1)


if __name__ == "__main__":
    main()
