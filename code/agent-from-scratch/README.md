# agent-from-scratch

> 项目 A：不依赖任何 Agent 框架，从零实现 ReAct 循环。
> 周期：W3–W4（2026-12-04 起）。作品集项目之一。

## 为什么做这个

证明我理解 Agent 的底层循环，而不是只会调框架。

一句话区别：

> **W2 是我决定"什么时候结束"，W3 是模型决定。**

## 架构

```
用户任务
   ↓
组装 prompt（system + 历史 + 工具清单）
   ↓
调模型
   ↓
┌──────────────┴──────────────┐
要调工具？                      不要
   ↓                            ↓
执行 + 参数校验              最终回答
   ↓
observation（结构化结果）
   ↓
步数 / 超时 / 预算检查 ──────→ 超限则终止
   ↓
（回到"调模型"）
```

## 3 个工具

| 工具 | 参数 | 为什么选它 |
| --- | --- | --- |
| `get_time` | `timezone` | 最简，验证链路 |
| `query_sqlite` | `sql` | 真业务感，且天然有参数错误（表名不存在、语法错） |
| `read_file` | `path` | 验证"权限边界"：只允许读指定目录 |

## DoD（完成清单）

- [ ] 核心循环不依赖 LangChain / LangGraph
- [ ] 3 个工具，参数用 Pydantic 校验，错误信息对模型友好
- [ ] 最大步数、单步超时、工具重试、预算上限
- [ ] 结构化日志：每步记录 `step / tool / args / latency / tokens / status`
- [ ] 20 例评测集，成功率 ≥80%，记录步数、成本、失败类型
- [ ] 单测覆盖工具边界和循环边界
- [ ] README：架构图、运行方式、评测结果、失败案例

## 目录规划（逐步成型，不一次建完）

```
agent-from-scratch/
├── README.md
├── requirements.txt
├── main.py          ← CLI 入口 + 循环（Day 1）
├── tools.py         ← 工具定义与实现（Day 1）
├── log.py           ← 结构化日志（Day 3）
└── tests/           ← 单测（W4）
```

## 运行

**环境不在本目录**，在上一层 `code/.venv`（与 W1/W2 共用）：

```powershell
cd "D:\DeepSeek Harness\project\Agents开发学习路线\code\agent-from-scratch"

..\.venv\Scripts\python.exe main.py
```

`sqlite`、`logging`、`json`、`pathlib` 都是标准库，不需要额外安装。

**什么时候该拆出独立环境**：当这个目录要单独做成 GitHub 仓库时。那时把 `requirements.txt` 带走，用 `python -m venv .venv` 重建即可。

## keys

`.env` 在上一层 `code\.env`，`load_dotenv()` 会向上查找。

## 待答的两个问题（W3 期间要有答案）

1. **为什么不用 LangGraph？** 这个场景下图能给我什么、我自己写不出来？
2. **`MAX_STEPS` 该设多少？** 为什么是这个数，太小和太大分别出什么事？
