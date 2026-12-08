import json
import os
from typing import Any


from openai import OpenAI, OpenAIError
from dotenv import load_dotenv
from tools import TOOLS, TOOLS_IMPL, GetTimeArgs, QuerySQLArgs
from pydantic import ValidationError


load_dotenv()

API_KEY = os.getenv("DEEPSEEK_API_KEY")
BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-chat"
MAX_ROUNDS = 3  # 最多几轮「模型说话 → 我执行 → 再问」，防止死循环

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
def execute_tool_call(tc) -> dict:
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
    fn, args_model = spec
    try:
        parsed = args_model.model_validate(args)
    except ValidationError as e:
        detail = format_errors(e)
        print(f"    [校验失败] {detail}")
        return {"error": f"参数不合法：{detail}。请按格式输入"}

    print(f"    [校验通过] {parsed}")
    try:
        result = fn(**parsed.model_dump())
    except Exception as e:
        result = {"error": f"工具调用失败：{e}"}
    print(f"    [工具调用结果] {result}")
    return result


def run_agent(task: str) -> tuple[str | None, int, bool]:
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
    messages: list[Any] = [
        {"role": "system", "content": system_prompt.strip()},
        {"role": "user", "content": task},
    ]

    for step in range(1, MAX_ROUNDS + 1):
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=TOOLS,
            )
        except OpenAIError as e:
            print(f"  第 {step} 轮调用失败：{type(e).__name__}: {str(e)[:100]}")
            return (None, step, False)
        choice = response.choices[0]
        msg = choice.message
        if not msg.tool_calls:
            print(f"[step {step}/{MAX_ROUNDS}] 完成")
            print(msg.content)
            return (msg.content, step, True)
        messages.append(msg)
        for tc in msg.tool_calls:
            result = execute_tool_call(tc)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
    print(f"  跑满 {MAX_ROUNDS} 轮还没结束，放弃")
    return (None, MAX_ROUNDS, False)
if __name__ == "__main__":
    run_agent("你好")
