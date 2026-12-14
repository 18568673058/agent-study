r"""结构化日志：一行一个 JSON（JSONL）。

跑法：
    被 main.py import，不单独运行。
    想快速看统计，直接跑这个文件：
        ..\.venv\Scripts\python.exe log.py

输出：
    logs/agent.jsonl

为什么不用 logging 模块：
    现在的目标是把数据拿到手、能分析，不是学 Handler / Formatter。
    格式定下来之后，换成 logging 只是替换 _write() 里那几行，别处不用动。

用法：
    from log import start_run, log_llm_call, log_tool_call, log_tool_result, log_final
    start_run("现在几点")
    log_llm_call(step=1, prompt_tokens=812, completion_tokens=12, ...)
    log_final(ok=True, steps_used=2, ...)
"""

import json
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_FILE = LOG_DIR / "agent.jsonl"

# 当前任务的 run_id。
# CLI 单任务场景够用；并发场景下会互相覆盖，W13 做服务化时要改成显式传参。
_current_run_id: str | None = None


def _now() -> str:
    """带时区偏移的 ISO 时间。

    用它做 ts，而不是 perf_counter：perf_counter 只适合算间隔
    （单调、不受系统时间调整影响），但它的值没有"真实时间"含义，
    没法用来对齐不同进程的日志。
    """
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _write(record: dict) -> None:
    """整个模块只有这一处碰磁盘，以后换存储后端只改这里。"""
    LOG_DIR.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        # ensure_ascii=False 必须加：不然中文变成 \u5dee\u65c5，日志没法读
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def log(**fields) -> None:
    """记一条。ts 和 run_id 自动带上，不用每次手动传。"""
    record = {"ts": _now(), "run_id": _current_run_id}
    record.update(fields)
    _write(record)


def start_run(task: str) -> str:
    """开一次任务，返回 run_id。一次任务只需在开头调一次。"""
    global _current_run_id
    _current_run_id = uuid.uuid4().hex[:8]
    log(event="task_start", task=task)
    return _current_run_id


# ── 下面四个是语义化包装 ──────────────────────────────
# 好处：事件类型和字段名集中在这一处，埋点的地方不容易写错。


def log_llm_call(
    step: int,
    prompt_tokens: int,
    completion_tokens: int,
    duration_ms: float,
    finish_reason: str | None,
) -> None:
    log(
        event="llm_call",
        step=step,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        duration_ms=round(duration_ms, 1),
        finish_reason=finish_reason,
    )


def log_tool_call(step: int, tool: str, args) -> None:
    # 参数可能是很长的 SQL。日志是给人排查用的，截断到 300 字符足够
    text = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    if len(text) > 300:
        text = text[:300] + "…"
    log(event="tool_call", step=step, tool=tool, args=text)


def log_tool_result(
    step: int,
    tool: str,
    ok: bool,
    duration_ms: float,
    error: str | None = None,
) -> None:
    record = {
        "event": "tool_result",
        "step": step,
        "tool": tool,
        "ok": ok,
        "duration_ms": round(duration_ms, 1),
    }
    if error:
        record["error"] = str(error)[:300]
    log(**record)


def log_tool_retry(step: int, tool: str, error: str | None, code: str | None) -> None:
    """记一次重试。

    单独一个事件类型，因为它回答的问题不一样：
    tool_result 说"这次成不成"，tool_retry 说"是不是重试过才成"。
    混在一起，你就看不出"成功率高是因为工具稳，还是因为重试救了它"。
    """
    log(
        event="tool_retry",
        step=step,
        tool=tool,
        first_error=str(error)[:200] if error else None,
        first_code=code,
    )


def log_final(
    ok: bool,
    steps_used: int,
    total_prompt_tokens: int,
    total_completion_tokens: int,
) -> None:
    log(
        event="final",
        ok=ok,
        steps_used=steps_used,
        total_prompt_tokens=total_prompt_tokens,
        total_completion_tokens=total_completion_tokens,
    )


# ── 顺手做个小报表：跑 python log.py 就能看，不用另写统计脚本 ──


def _load_all() -> list[dict]:
    if not LOG_FILE.exists():
        return []
    with LOG_FILE.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def report() -> None:
    records = _load_all()
    if not records:
        print(f"还没有日志：{LOG_FILE}")
        return

    finals = [r for r in records if r.get("event") == "final"]
    ok_count = sum(1 for r in finals if r.get("ok"))
    tool_results = [r for r in records if r.get("event") == "tool_result"]
    tool_fail = [r for r in tool_results if not r.get("ok")]

    print(f"日志文件：{LOG_FILE}")
    print(f"总事件数：{len(records)}")
    print(f"任务数　：{len(finals)}")
    if finals:
        print(f"成功数　：{ok_count}（{ok_count / len(finals):.0%}）")
        avg_steps = sum(r.get("steps_used", 0) for r in finals) / len(finals)
        avg_pt = sum(r.get("total_prompt_tokens", 0) for r in finals) / len(finals)
        print(f"平均步数：{avg_steps:.1f}")
        print(f"平均 prompt tokens：{avg_pt:.0f}")

    if tool_results:
        print(f"\n工具调用 {len(tool_results)} 次，失败 {len(tool_fail)} 次")
        for tool, n in Counter(r.get("tool") for r in tool_results).most_common():
            print(f"  {tool}: {n} 次")
        if tool_fail:
            print("\n失败原因：")
            for err, n in Counter(r.get("error", "?") for r in tool_fail).most_common(3):
                print(f"  [{n} 次] {str(err)[:80]}")


if __name__ == "__main__":
    report()
