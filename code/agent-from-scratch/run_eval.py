import json
import re
import time
from pathlib import Path

from main import run_agent

VALID_CHECKS = {"contains", "not_contains", "any_of", "tool_used", "no_tool"}
CASES_FILE = Path(__file__).resolve().parent / "eval" / "cases.json"

def load_cases() -> list[dict]:
    """读 eval/cases.json，校验后返回 20 条用例。"""
    with CASES_FILE.open(encoding="utf-8") as f:
        data = json.load(f)

    cases = data["cases"]
    seen: set[str] = set()
    for c in cases:
        cid = c.get("id", "?")
        # 四条校验……
        for k in ("id", "task", "check"):
            if k not in c:
                raise ValueError(f"{cid}: 缺少必填字段 {k}")

        if cid in seen:
            raise ValueError(f"重复用例 ID：{cid}")
        seen.add(cid)
        check = c.get("check")
        if check not in VALID_CHECKS:
            raise ValueError(f"无效的校验类型：{check}")

        exp = c.get("expected")
        if check == "any_of":
            if not isinstance(exp, list) or not exp:
                raise ValueError(f"{cid}: any_of 的 expected 必须是非空列表")
        elif check == "no_tool":
            if exp is not None:
                raise ValueError(f"{cid}: no_tool 的 expected 必须是 null")
        else:  # contains / not_contains / tool_used
            if not isinstance(exp, str):
                raise ValueError(f"{cid}: {check} 的 expected 必须是字符串")

    return cases


def run_cases(cases: list[dict]) -> list[dict]:
    """运行所有用例"""
    results: list[dict] = []
    start_time = time.perf_counter()

    for i, c in enumerate(cases, 1):
        this_task_start_time = time.perf_counter()
        task = c["task"]
        isError = False
        error = None
        try:
            answer, steps, completed, tools_used = run_agent(task)
        except Exception as e:  # noqa:BLE001
            error = f"{type(e).__name__}: {e}"
            answer = None
            isError = True
            steps = 0
            completed = False
            tools_used = []
        this_task_end_time = time.perf_counter()
        this_task_time = this_task_end_time - this_task_start_time
        print(f"第 {i}/{len(cases)} 条用例")
        print(f"    [ID] {c['id']}")
        print(f"    [结果] {answer}")
        print(f"    [用了几步] {steps}")
        print(f"    [是否完成] {completed}")
        print(f"    [工具调用] {tools_used}")
        print(f"    [耗时] {this_task_time:.2f} 秒")
        results.append(
            {
                "answer": answer,
                "isError": isError,
                "error": error,
                "id": c["id"],
                "steps": steps,
                "completed": completed,
                "tools_used": tools_used,
                "time": this_task_time,
            }
        )

    end_time = time.perf_counter()
    print(f"总耗时：{end_time - start_time:.2f} 秒")
    if cases:
        print(f"平均耗时：{(end_time - start_time) / len(cases):.2f} 秒")
    return results


_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _normalize(text: str) -> str:
    """比较前统一数字格式：去千分位逗号，去小数尾零（5504.50 == 5504.5）。"""

    def _fix(m: re.Match[str]) -> str:
        s = m.group(0)
        return s.rstrip("0").rstrip(".") if "." in s else s

    return _NUM_RE.sub(_fix, text.replace(",", ""))


def check(case: dict, result: dict) -> bool:
    """这条用例通过没有。"""
    # 硬失败：崩了、或步数耗尽没做完，后面不用判了
    if result["isError"] or not result["completed"]:
        return False

    answer = result["answer"] or ""

    # must_use_tool 是总闸：要求调工具却一个没调，直接失败
    if case.get("must_use_tool") and not result["tools_used"]:
        return False

    check_type = case["check"]
    exp = case.get("expected")

    if check_type == "contains":
        return _normalize(str(exp)) in _normalize(answer)
    if check_type == "not_contains":
        return _normalize(str(exp)) not in _normalize(answer)
    if check_type == "any_of":
        # case.get() 的类型是 Any | None，Pylance 不知道这里一定是列表
        # （load_cases 已经校验过）。isinstance 收窄后，下面的 for 循环才不报
        # reportOptionalIterable。
        if not isinstance(exp, list):
            raise ValueError(f"{case.get('id', '?')}: any_of 的 expected 必须是列表")
        norm = _normalize(answer)
        return any(_normalize(str(w)) in norm for w in exp)
    if check_type == "tool_used":
        return exp in result["tools_used"]
    if check_type == "no_tool":
        # 看的是"工具有没有真的被调用"，不是看 expected 是不是 None
        return not result["tools_used"]
    raise ValueError(f"无效的校验类型：{check_type}")



if __name__ == "__main__":
    cases = load_cases()
    results = run_cases(cases)
    out = Path(__file__).resolve().parent / "eval" / "results.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"结果已写入 {out}（{len(results)} 条）")

    # 逐条判定：按 id 配对（别靠位置，结果里带 id 就是为这个）
    by_id = {r["id"]: r for r in results}
    failed = [c["id"] for c in cases if not check(c, by_id[c["id"]])]
    print(f"\n通过 {len(cases) - len(failed)}/{len(cases)}")
    if failed:
        print("未通过：", ", ".join(failed))
