import json
import os
import time
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from pydantic import ValidationError

from log import (
    log_final,
    log_llm_call,
    log_tool_call,
    log_tool_result,
    log_tool_retry,
    start_run,
)
from tools import TOOLS, TOOLS_IMPL

load_dotenv()

API_KEY = os.getenv("DEEPSEEK_API_KEY")
BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-chat"
MAX_ROUNDS = 8  # 最多几轮「模型说话 → 我执行 → 再问」，防止死循环

system_prompt = """
    你可以调用工具来完成任务。每一步先想清楚需要什么信息，
    需要时调用工具，拿到结果后再决定下一步。
    信息足够时直接回答，不要多余调用
"""
client = OpenAI(
    api_key=API_KEY,
    base_url=BASE_URL,
    max_retries=3,
    timeout=60,
)


def format_errors(exc: ValidationError) -> str:
    return "；".join(
        f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in exc.errors()
    )

# ═══════════════════════════════════════════════
# 3. 执行一个 tool_call：解析 → 校验 → 执行
# ═══════════════════════════════════════════════
# 只有「临时状态」才重试。默认不重试 —— 白名单比黑名单安全：
# 漏判一个可重试的错误，只是少一次自动恢复；
# 误判一个不可重试的错误，可能造成重复副作用（发两封邮件、退两次钱）。
RETRYABLE_CODES = {"locked", "io_error"}
MAX_TOOL_RETRIES = 1


def should_retry(retryable: bool, result: dict) -> bool:
    """两道判断：这个工具允许重试吗 × 这个错误值得重试吗。"""
    if not retryable or "error" not in result:
        return False
    return result.get("code") in RETRYABLE_CODES


def _run_tool(fn, kwargs: dict) -> dict:
    """调一次工具。这里是「工具边界」，任何异常都不能让 Agent 崩掉。"""
    try:
        return fn(**kwargs)
    except Exception as e:  # noqa: BLE001
        # 工具是黑盒：可能抛 sqlite3.Error、OSError、KeyError、TypeError……
        # 逐个列举一定会漏，漏掉的那个就会让整个进程退出。
        return {
            "error": f"工具调用失败：{type(e).__name__}: {e}",
            "code": "tool_error",
        }


def execute_tool_call(tc, step: int = 0) -> dict:
    name = tc.function.name
    raw_args = tc.function.arguments

    print(f"    [模型请求] {name}")
    print(f"    [原始参数] {raw_args}")
    print(f"    [参数类型] {type(raw_args).__name__}  ← 是字符串，必须 json.loads")

    try:
        args = json.loads(raw_args)
    except json.JSONDecodeError as e:
        return {"error": f"参数不是合法 JSON：{e}"}
    print(f"    [解析结果] {args}")
    
    spec = TOOLS_IMPL.get(name)
    
    """没有工具的时候"""
    if spec is None:
        return {"error": f"没有名为 {name} 的工具"}

    # 关键一步：模型给的参数不可信。schema 里写了枚举，它照样能给"交通"
    fn, args_model, retryable = spec
    try:
        parsed = args_model.model_validate(args)
    except ValidationError as e:
        detail = format_errors(e)
        print(f"    [校验失败] {detail}")
        return {"error": f"参数不合法：{detail}。请按格式输入"}

    print(f"    [校验通过] {parsed}")

    kwargs = parsed.model_dump()
    result = _run_tool(fn, kwargs)

    # 最多重试 MAX_TOOL_RETRIES 次。不要设 3 次：Agent 外层也会重试，
    # 两层叠加会放大成 N×M 次调用，排查时你会看到"一个工具莫名跑了 9 遍"。
    for attempt in range(1, MAX_TOOL_RETRIES + 1):
        if not should_retry(retryable, result):
            break
        print(f"    [重试 {attempt}] {name}（上次失败：{result.get('code')}）")
        log_tool_retry(step, name, result.get("error"), result.get("code"))
        first_error = result.get("error")
        result = _run_tool(fn, kwargs)
        result["retried"] = True
        if "error" in result:
            # 返回最后一次的错误，但保留第一次的，让模型知道"重试过还是不行"
            result["first_error"] = first_error

    print(f"    [工具调用结果] {result}")
    return result


def run_agent(task: str) -> tuple[str | None, int, bool,list[str]]:
    """
    运行智能体，完成任务。

    返回 (最终回答, 用了几步, 是否完成)：
        完成     -> (内容, step, True)
        超步数   -> (None, MAX_ROUNDS, False)
        调用失败 -> (None, step, False)
    三种情况形状一致，调用方不用先判断类型。
    """
    # list[Any]：这个列表里混了 dict（手写的消息）和 ChatCompletionMessage 对象
    # （模型原样返回的）。SDK 运行时两种都接受，但它的 TypedDict 联合类型
    # 描述不了"对象也能放"，所以这里用 Any 而不是硬套 ChatCompletionMessageParam。
    run_id = start_run(task)
    print(f"[run {run_id}] {task}")

    messages: list[Any] = [
        {"role": "system", "content": system_prompt.strip()},
        {"role": "user", "content": task},
    ]

    total_prompt = 0
    total_completion = 0
    tool_calls: list = []

    for step in range(1, MAX_ROUNDS + 1):
        t_llm = time.perf_counter()
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=TOOLS,
            )
        except OpenAIError as e:
            dur = (time.perf_counter() - t_llm) * 1000
            print(f"  第 {step} 轮调用失败：{type(e).__name__}: {str(e)[:100]}")
            log_llm_call(step, 0, 0, dur, "error")
            log_final(False, step - 1, total_prompt, total_completion)
            return (None, step, False, tool_calls)

        dur_llm = (time.perf_counter() - t_llm) * 1000
        choice = response.choices[0]
        msg = choice.message

        usage = response.usage
        p_tok = usage.prompt_tokens if usage else 0
        c_tok = usage.completion_tokens if usage else 0
        total_prompt += p_tok
        total_completion += c_tok
        log_llm_call(step, p_tok, c_tok, dur_llm, choice.finish_reason)

        if not msg.tool_calls:
            print(f"[step {step}/{MAX_ROUNDS}] 完成")
            print(msg.content)
            log_final(True, step, total_prompt, total_completion)
            return (msg.content, step, True, tool_calls)

        messages.append(msg)
        for tc in msg.tool_calls:
            # tool_calls 是联合类型：function 调用 和 custom 调用。
            # custom 那种没有 .function 属性，所以先按 type 收窄。
            # 运行时我们只注册了 function 类型工具，这里等于顺便做了个防御。
            if tc.type != "function":
                continue

            # 埋点放在这里而不是 execute_tool_call 里面：
            # 那个函数的职责是"执行一个工具"，不该知道 step 和日志。
            log_tool_call(step, tc.function.name, tc.function.arguments)
            t_tool = time.perf_counter()
            result = execute_tool_call(tc, step)
            dur_tool = (time.perf_counter() - t_tool) * 1000
            log_tool_result(
                step,
                tc.function.name,
                ok="error" not in result,
                duration_ms=dur_tool,
                error=result.get("error"),
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
            tool_calls.append(tc.function.name)
    print(f"  跑满 {MAX_ROUNDS} 轮还没结束，放弃")
    log_final(False, MAX_ROUNDS, total_prompt, total_completion)
    return (None, MAX_ROUNDS, False, tool_calls)
if __name__ == "__main__":
    run_agent("读一下README文件")
