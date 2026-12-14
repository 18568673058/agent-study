"""重试策略与注册表结构测试。不调大模型。"""

import pytest

import main

# ═══════════ should_retry：表驱动 ═══════════
# 每一行就是一条规则。加规则就在这里加一行，不用改逻辑。

@pytest.mark.parametrize(
    ("retryable", "result", "expected"),
    [
        # 临时状态 → 重试
        (True, {"error": "忙", "code": "locked"}, True),
        (True, {"error": "IO", "code": "io_error"}, True),
        # 永久失败 → 不重试
        (True, {"error": "超时", "code": "timeout"}, False),
        (True, {"error": "语法错", "code": "invalid_sql"}, False),
        (True, {"error": "不存在", "code": "not_found"}, False),
        (True, {"error": "越界", "code": "path_outside"}, False),
        (True, {"error": "未知", "code": "tool_error"}, False),
        # 工具自己不允许重试 → 一律不重试（哪怕错误是临时的）
        (False, {"error": "忙", "code": "locked"}, False),
        # 成功了不需要重试
        (True, {"rows": []}, False),
        # 没有 code 字段 → 保守不重试
        (True, {"error": "没有分类的错"}, False),
    ],
)
def test_should_retry(retryable, result, expected):
    assert main.should_retry(retryable, result) is expected


# ═══════════ 注册表结构 ═══════════


def test_every_tool_declares_three_fields():
    """加工具时忘写 retryable，这里会立刻报错，而不是运行时崩。"""
    for name, spec in main.TOOLS_IMPL.items():
        assert isinstance(spec, tuple), f"{name} 应该是元组"
        assert len(spec) == 3, f"{name} 缺第三个值（retryable）"
        fn, _args_model, retryable = spec
        assert callable(fn), f"{name} 的第一个值应该是函数"
        assert isinstance(retryable, bool), f"{name} 的 retryable 必须是 bool"


def test_tools_schema_matches_registry():
    """给模型看的 TOOLS 和真正注册的实现，名字必须一一对应。"""
    schema_names = {t["function"]["name"] for t in main.TOOLS}
    impl_names = set(main.TOOLS_IMPL)
    assert schema_names == impl_names
