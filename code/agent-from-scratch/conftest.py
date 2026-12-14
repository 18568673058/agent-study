"""pytest 的入口配置。

两个作用：
1. pytest 会把本文件所在目录加进 sys.path，tests/ 里的文件才能 `import tools`。
2. 提供一个 session 级 fixture，保证 expenses.db 存在。
"""

import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


@pytest.fixture(scope="session", autouse=True)
def ensure_db():
    """跑测试前确保数据库已生成。seed_db 是幂等的，重跑无副作用。"""
    if not (BASE / "expenses.db").exists():
        import seed_db

        seed_db.main()
