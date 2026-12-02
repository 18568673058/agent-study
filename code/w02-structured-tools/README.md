# W2：结构化输出与工具调用

> 本周的产出不是"跑通几个 demo"，而是一个能对话、能调工具的 `cli_chat.py`。

## 文件清单

| 文件 | 学什么 | 状态 |
|---|---|---|
| `chat_stream.py` | 流式输出、首字延迟、生成速度 | ✅ |
| `chat_multi.py` | 多轮对话、上下文截断（整轮对齐） | ✅ |
| `structured.py` | 结构化输出、Pydantic 校验、失败重试 | ✅ |
| `structured_input.py` | 同上，交互式版本，每轮独立 | ✅ |
| `tool_call.py` | Function Calling：说明书 → tool_calls → 执行 → 回传 | ✅ |
| `cli_chat.py` | **本周交付**：多轮 + 工具 + 流式 | 🚧 进行中 |

## 怎么跑

**环境不在本目录**，在上一层 `code/.venv`（W1/W2 共用，依赖相同）。从本目录调用：

```powershell
cd "D:\DeepSeek Harness\project\Agents开发学习路线\code\w02-structured-tools"

..\.venv\Scripts\python.exe chat_stream.py
..\.venv\Scripts\python.exe tool_call.py
..\.venv\Scripts\ruff.exe check .
```

装新依赖：

```powershell
..\.venv\Scripts\python.exe -m pip install 包名
```

> **为什么共用环境**：W1 和 W2 依赖完全一样（openai / dotenv / pydantic），各建一份要装两遍。到 W3 的项目 A 会独立建自己的环境。

## keys

`.env` 在上一层 `code\.env`。`load_dotenv()` 会自动从脚本目录**向上查找**，所以不用改代码。

```text
DASHSCOPE_API_KEY=...
DEEPSEEK_API_KEY=...
```

## 本周踩过的坑（改代码前先看这节）

| 坑 | 后果 | 记住什么 |
|---|---|---|
| 计时变量放在循环内部 | 每次都是 0.00s | t0 在请求前、t1 在第一个字、t2 在循环后 |
| 一个变量既存"片段"又存"全文" | 屏幕打出"你你好你好！" | 片段和全文必须两个变量 |
| `t0` 放在 `create()` 之后 | 漏掉建连接的时间 | 计时起点在请求发出之前 |
| `usage` 只在"空 choices 的包"里找 | 永远是 None | OpenAI 和 DeepSeek 位置不同，每个包都查 |
| 上下文截断切掉 `messages[0]` | 聊十几轮后人设失效 | system 永远单独保留 |
| 判断用"轮"、截取用"条" | 以为留 10 轮实际留 6 轮 | `KEEP_ROUNDS * 2`，单位统一 |
| `api_key=os.getenv(...),` 多一个逗号 | 变成元组，密钥**静默泄露** | 输出带 `('...',)` 就查 `type()` |
| 只处理"调工具"分支 | 问"你好"直接崩 | `if not msg.tool_calls` 必须写 |
| 取 `msg.tool_calls[0]` | 漏掉并行的第二、三个调用 | 用 `for` 循环 |

## 三个必须记住的结论

1. **模型只保证 JSON 语法，不保证字段和内容** —— 校验是你的责任
2. **模型不执行工具** —— 它只"点菜"，做菜的全是你的代码
3. **工具定义本身很贵** —— 一个工具就让每次请求多 300+ token
