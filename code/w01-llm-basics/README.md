# W1：LLM API 与成本基线

> 产出物不是"跑通几个 hello world"，而是 `notes/api-baseline.md` 里那张能回答"多少钱、多快、谁中文好"的表。

## 文件清单

| 文件 | 作用 |
|---|---|
| `hello_llm.py` | 最小调用（百炼），验证 key 和网络 |
| `bench.py` | 两家的延迟 / token / 成本测量（答案册，不是必跑） |
| `rate_test.py` | 限流实测：串行连发，看什么时候 429 |
| `safe_log.py` | 日志脱敏：入口打码 + handler 挂 Filter 两层防线 |
| `BL-test.py` / `DS-test.py` | 中文能力盲评用的最小脚本（各跑一家） |
| `results/baseline.csv` | 实测结果，追加写入。**提交进 git，是学习证据** |

> W2 的代码已拆到 `../w02-structured-tools/`。本目录只留 W1 的东西。

## 怎么跑

**环境不在本目录**，在上一层 `code/.venv`（W1/W2 共用，依赖相同）：

```powershell
cd "D:\DeepSeek Harness\project\Agents开发学习路线\code\w01-llm-basics"

..\.venv\Scripts\python.exe hello_llm.py
..\.venv\Scripts\python.exe bench.py
..\.venv\Scripts\ruff.exe check .
```

**为什么不 `Activate.ps1`**：本机 PowerShell 执行策略是 Restricted，脚本会被拦。直接调 `.exe` 效果一样，还少一层状态。

装新依赖：

```powershell
..\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## keys

`.env` 在上一层 `code\.env`。`load_dotenv()` 会从脚本目录**向上查找**，所以不用改代码。

```text
DASHSCOPE_API_KEY=...
DEEPSEEK_API_KEY=...
```

## 注意

- `.env` 已被 `.gitignore` 忽略，**每次 push 前亲眼确认一次**。
- 不要把 `.env` 发到聊天、截图或 GitHub。泄露了立刻去平台撤销重发。
- `results/` 会进 git（不忽略），这样每次重跑的对比都留得下。

## W1 的核心结论（复习用）

1. 比价格用**单价**，不用总价；比速度用 **tok/s**，不用总延迟
2. token 不能按字数折算：百炼固定开销约 61 token，DeepSeek 约 5，差 12 倍
3. 限流：串行循环压不出 429，要测真实阈值必须并发（W17）
4. 日志脱敏要两层：入口打码 + handler 挂 Filter（防的是"以后有人忘了打码"）
