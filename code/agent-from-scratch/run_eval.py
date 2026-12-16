import json
from pathlib import Path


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


if __name__ == "__main__":
    cs = load_cases()
    print(f"{len(cs)} 条用例，首条：{cs[0]['id']} {cs[0]['task']}")
