"""测试路径引导模块（tests/_bootstrap.py）与 14 个工具测试文件的去重收口。

运行：py -3.14 tests/test_bootstrap.py
"""

import ast
import importlib
import sys
from pathlib import Path

import _bootstrap

MIGRATED_TESTS = (
    "test_changelog.py",
    "test_contributors.py",
    "test_finance.py",
    "test_installed.py",
    "test_mirrorchyan.py",
    "test_pool_backfill.py",
    "test_pool_sync.py",
    "test_promo.py",
    "test_publish_site.py",
    "test_release_card.py",
    "test_replay_recordings.py",
    "test_sounds.py",
    "test_team_publish.py",
    "test_train_data.py",
)


def _has_hardcoded_tools_sys_path_insert(path: Path) -> bool:
    """Return True if the AST contains a sys.path.insert(...) call referencing 'tools'."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr == "insert"
            and isinstance(func.value, ast.Attribute)
            and func.value.attr == "path"
            and isinstance(func.value.value, ast.Name)
            and func.value.value.id == "sys"
        ):
            continue
        call_src = ast.unparse(node)
        if "tools" in call_src:
            return True
    return False


def check_bootstrap() -> dict[str, bool]:
    out = {}
    root = Path(__file__).resolve().parent.parent
    out["导出 ROOT / CODE / TOOLS 路径正确"] = (
        _bootstrap.ROOT == root
        and _bootstrap.CODE == root / "code"
        and _bootstrap.TOOLS == root / "tools"
    )

    tools_str = str(_bootstrap.TOOLS)
    before = list(sys.path)
    try:
        sys.path[:] = [p for p in sys.path if p != tools_str]
        first = _bootstrap.add_tools_path()
        second = _bootstrap.add_tools_path()
        out["add_tools_path() 返回 TOOLS 且连调两次幂等不重复"] = (
            first == _bootstrap.TOOLS
            and second == _bootstrap.TOOLS
            and sys.path.count(tools_str) == 1
        )
        mod = importlib.import_module("changelog")
        out["TOOLS 路径加入后可真实导入 tools/changelog.py"] = (
            Path(mod.__file__).resolve().parent == _bootstrap.TOOLS
        )
    finally:
        sys.path[:] = before
    return out


def check_migrated_tests() -> dict[str, bool]:
    tests_dir = Path(__file__).resolve().parent
    offenders = [
        name
        for name in MIGRATED_TESTS
        if _has_hardcoded_tools_sys_path_insert(tests_dir / name)
    ]
    return {
        f"AST 校验 {len(MIGRATED_TESTS)} 个测试文件均无 sys.path.insert 硬编码 tools": not offenders,
    }


def main() -> bool:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("测试路径引导（tests/_bootstrap.py）：幂等性与 AST 迁移校验")
    checks = {**check_bootstrap(), **check_migrated_tests()}
    for text, ok in checks.items():
        print(f"  {'✅' if ok else '❌'} {text}")
    return all(checks.values())


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
