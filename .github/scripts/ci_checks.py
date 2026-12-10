"""CI 静态检查与门禁脚本（仅使用 Python 标准库）。"""

from __future__ import annotations

import argparse
import ast
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]

TESTER_FORBIDDEN = frozenset({
    "paths",
    "app_settings",
    "storage",
    "flask",
    "cv2",
    "rapidocr",
    "onnxruntime",
    "webview",
    "pystray",
})

TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR", "CONTRIBUTOR"})

DIFF_RUFF_SELECT = "E9,F63,F7,F821,F822,F823,F811,F401,F841,E711,E712"
FULL_RUFF_SELECT = "E9,F63,F7"
RUFF_TARGETS = ("code", "tools", "tests", ".github/scripts")

SUPPLY_CHAIN_SKIP_FILES = frozenset({
    ".github/scripts/ci_checks.py",
    "tests/test_ci_checks.py",
})

CI_SKIPPED_TESTS = frozenset({
    "test_adapt_1126.py",       # 缺 captures/ 时退出非 0
    "test_capture.py",          # 需交互式桌面 BitBlt 截屏
    "test_english.py",          # 缺 captures/ 时退出非 0
    "test_installed.py",        # windows-latest 预装 Inno Setup 6 缺 ChineseSimplified.isl（发版需本机 Inno 7）
    "test_simplified_pubs.py",  # 缺 captures/ 时退出非 0
    "test_splash.py",           # headless 虚拟屏幕 WinForms 像素采样与真机桌面有差异
    "test_tester.py",           # 缺 captures/ 且涉及截屏
    "test_wgc_capture.py",      # 需交互式桌面 WGC 句柄
})

PYTHON_TEST_TRIGGER_PREFIXES = (
    "code/",
    "tests/",
    "tools/",
    "config/",
    "panel/",
    "assets/",
    ".github/scripts/ci_checks.py",
    ".github/workflows/ci.yml",
)

PYTHON_TEST_TRIGGER_FILES = frozenset({
    "requirements.txt",
    "requirements-dev.txt",
    "pyproject.toml",
})


def _parse_python_ast(path: Path) -> ast.Module:
    source = path.read_text(encoding="utf-8-sig")
    return ast.parse(source, filename=str(path))


def _iter_top_level_imports(stmts: list[ast.stmt]):
    """遍历模块顶层可执行语句中的导入（含顶层 if/try/with，不进入 def/class 函数体）。"""
    for stmt in stmts:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                yield alias.name.split(".")[0], stmt.lineno
        elif isinstance(stmt, ast.ImportFrom):
            if stmt.level == 0 and stmt.module:
                yield stmt.module.split(".")[0], stmt.lineno
        elif isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
            yield from _iter_top_level_imports(stmt.body)
            orelse = getattr(stmt, "orelse", None)
            if orelse:
                yield from _iter_top_level_imports(orelse)
        elif isinstance(stmt, ast.Try):
            yield from _iter_top_level_imports(stmt.body)
            for handler in stmt.handlers:
                yield from _iter_top_level_imports(handler.body)
            yield from _iter_top_level_imports(stmt.orelse)
            yield from _iter_top_level_imports(stmt.finalbody)
        elif hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar):
            yield from _iter_top_level_imports(stmt.body)
            for handler in stmt.handlers:
                yield from _iter_top_level_imports(handler.body)
            yield from _iter_top_level_imports(stmt.orelse)
            yield from _iter_top_level_imports(stmt.finalbody)
        elif hasattr(ast, "Match") and isinstance(stmt, ast.Match):
            for case in stmt.cases:
                yield from _iter_top_level_imports(case.body)


def check_code_no_tests(root: Path) -> list[str]:
    """递归扫描 code/**/*.py，禁止 import tests 或 from tests...。"""
    code_dir = root / "code"
    if not code_dir.exists():
        return []
    violations: list[str] = []
    for path in sorted(code_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = _parse_python_ast(path)
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "tests" or alias.name.startswith("tests."):
                        violations.append(f"{rel}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level == 0 and (mod == "tests" or mod.startswith("tests.")):
                    violations.append(f"{rel}:{node.lineno}: from {mod} import ...")
    return violations


def check_tester_isolation(root: Path) -> list[str]:
    """检查测试工具（evo_tester / tester_*）不直接或顶层传递导入禁用模块。"""
    code_dir = root / "code"
    if not code_dir.exists():
        return []

    violations: list[str] = []

    # 规则 A：evo_tester.py 及所有 tester_*.py 全文 AST（含懒导入）不得直接导入禁用模块
    direct_targets: list[Path] = []
    evo_tester_path = code_dir / "evo_tester.py"
    if evo_tester_path.exists():
        direct_targets.append(evo_tester_path)
    direct_targets.extend(sorted(code_dir.glob("tester_*.py")))

    for path in direct_targets:
        tree = _parse_python_ast(path)
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in TESTER_FORBIDDEN:
                        violations.append(f"{rel}:{node.lineno}: direct import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".")[0]
                    if top in TESTER_FORBIDDEN:
                        violations.append(f"{rel}:{node.lineno}: direct from {node.module} import ...")

    # 规则 B：从 evo_tester / tester_window 出发，沿顶层语句在 code/ 内做传递闭包搜索
    code_modules = {p.stem: p for p in sorted(code_dir.glob("*.py"))}
    top_imports_cache: dict[str, list[tuple[str, int]]] = {}

    def get_top_imports(mod_name: str) -> list[tuple[str, int]]:
        if mod_name not in top_imports_cache:
            tree = _parse_python_ast(code_modules[mod_name])
            top_imports_cache[mod_name] = list(_iter_top_level_imports(tree.body))
        return top_imports_cache[mod_name]

    for entry in ("evo_tester", "tester_window"):
        if entry not in code_modules:
            continue
        visited = {entry}
        queue: deque[tuple[str, list[str]]] = deque([(entry, [entry])])
        while queue:
            cur_mod, chain = queue.popleft()
            for imp_mod, lineno in get_top_imports(cur_mod):
                if imp_mod in TESTER_FORBIDDEN:
                    full_chain = " -> ".join([*chain, imp_mod])
                    violations.append(
                        f"code/{cur_mod}.py:{lineno}: forbidden transitive dependency: {full_chain}"
                    )
                elif imp_mod in code_modules and imp_mod not in visited:
                    visited.add(imp_mod)
                    queue.append((imp_mod, [*chain, imp_mod]))

    return violations


def _git_diff_added_lines(
    root: Path,
    base_sha: str,
    head_sha: str,
    *,
    diff_filter: str | None = None,
) -> dict[str, list[tuple[int, str]]]:
    cmd = ["git", "-c", "core.quotepath=false", "diff", "--unified=0"]
    if diff_filter:
        cmd.append(f"--diff-filter={diff_filter}")
    cmd.extend([f"{base_sha}...{head_sha}", "--", "*.py"])
    proc = subprocess.run(
        cmd,
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    added: dict[str, list[tuple[int, str]]] = {}
    cur_file: str | None = None
    cur_line = 0
    for line in proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            cur_file = line[6:].replace("\\", "/")
            added.setdefault(cur_file, [])
        elif line.startswith("+++ /dev/null"):
            cur_file = None
        elif line.startswith("@@ "):
            m = re.search(r"\+(\d+)", line)
            cur_line = int(m.group(1)) if m else 1
        elif line.startswith("+") and not line.startswith("+++"):
            if cur_file is not None:
                added[cur_file].append((cur_line, line[1:]))
            cur_line += 1
    return added


def check_supply_chain(
    root: Path,
    base_sha: str | None = None,
    head_sha: str | None = None,
) -> list[str]:
    """检查仓库根目录 setup.py/setup.cfg 与 PR diff 中的可疑供应链投毒特征。"""
    errors: list[str] = []
    for forbidden_file in ("setup.py", "setup.cfg"):
        if (root / forbidden_file).exists():
            errors.append(f"forbidden setuptools file in repo root: {forbidden_file}")

    if base_sha and head_sha:
        added_by_file = _git_diff_added_lines(root, base_sha, head_sha)
        for rel_file, lines in added_by_file.items():
            if rel_file in SUPPLY_CHAIN_SKIP_FILES:
                continue
            for lineno, content in lines:
                lower = content.lower()
                if "http.https://github.com/.extraheader" in lower or (
                    re.search(r"\bgit\s+config\b", lower) and "extraheader" in lower
                ):
                    errors.append(f"{rel_file}:{lineno}: suspicious git extraheader config in added line")
                if "==BUILD_OUT_" in content or "==BUILD_END_" in content:
                    errors.append(f"{rel_file}:{lineno}: suspicious build marker payload in added line")
                if len(content) > 4000 and any(
                    tok in content for tok in ("base64", "os.system", "subprocess", "exec(")
                ):
                    errors.append(
                        f"{rel_file}:{lineno}: suspicious long obfuscated/exec payload ({len(content)} chars)"
                    )
    return errors


def _run_ruff_json(root: Path, select: str, targets: list[str]) -> list[dict]:
    if not targets:
        return []
    proc = subprocess.run(
        ["ruff", "check", "--no-cache", "--output-format", "json", "--select", select, *targets],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(
            f"ruff exited with code {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}"
        )
    stdout = proc.stdout.strip()
    if not stdout:
        return []
    data = json.loads(stdout)
    if not isinstance(data, list):
        raise RuntimeError(f"Unexpected ruff JSON output: {type(data).__name__}")
    return data


def _rel_posix(root: Path, filename: str) -> str:
    p = Path(filename)
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def check_ruff(
    root: Path,
    base_sha: str | None = None,
    head_sha: str | None = None,
) -> list[str]:
    """执行全仓高危语法检查，并在提供 diff 范围时对改动新增/修改行执行增量 Lint 检查。"""
    errors: list[str] = []
    seen_keys: set[tuple[str, int, str]] = set()

    full_targets = [t for t in RUFF_TARGETS if (root / t).exists()]
    for diag in _run_ruff_json(root, FULL_RUFF_SELECT, full_targets):
        rel = _rel_posix(root, diag["filename"])
        line = int(diag["location"]["row"])
        code = str(diag["code"])
        msg = str(diag["message"])
        key = (rel, line, code)
        if key not in seen_keys:
            seen_keys.add(key)
            errors.append(f"::error file={rel},line={line}::[{code}] {msg}")

    if base_sha and head_sha:
        added_by_file = _git_diff_added_lines(root, base_sha, head_sha, diff_filter="AM")
        added_line_nums = {
            rel: {ln for ln, _ in lines}
            for rel, lines in added_by_file.items()
            if lines and (root / rel).is_file()
        }
        if added_line_nums:
            for diag in _run_ruff_json(root, DIFF_RUFF_SELECT, sorted(added_line_nums)):
                rel = _rel_posix(root, diag["filename"])
                line = int(diag["location"]["row"])
                if line in added_line_nums.get(rel, ()):
                    code = str(diag["code"])
                    msg = str(diag["message"])
                    key = (rel, line, code)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        errors.append(f"::error file={rel},line={line}::[{code}] {msg}")

    return errors


def _should_run_python_tests(root: Path, base_sha: str, head_sha: str) -> tuple[bool, str]:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "diff", "--name-only", f"{base_sha}...{head_sha}"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    changed = [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]
    for path in changed:
        if path in PYTHON_TEST_TRIGGER_FILES or path.startswith(PYTHON_TEST_TRIGGER_PREFIXES):
            return True, f"命中测试触发路径：{path}"
    return False, "本次变更未涉及 Python 代码、配置或测试文件，跳过 Python 单元测试。"


def _run_single_python_test(root: Path, test_path: Path, timeout: int) -> tuple[str, int, str]:
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "PYTHONUTF8": "1"}
    try:
        proc = subprocess.run(
            [sys.executable, str(test_path)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        return test_path.name, proc.returncode, output
    except subprocess.TimeoutExpired as exc:
        out_part = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_part = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return test_path.name, 124, f"{out_part}{err_part}\n[TIMEOUT after {timeout}s]"


def run_python_tests(
    root: Path,
    base_sha: str | None = None,
    head_sha: str | None = None,
    workers: int = 4,
    timeout: int = 120,
    check_only: bool = False,
) -> int:
    """并发运行 tests/test_*.py（排除 CI_SKIPPED_TESTS），支持按 diff 跳过与 --check-only 判定。"""
    if base_sha and head_sha:
        should_run, reason = _should_run_python_tests(root, base_sha, head_sha)
    else:
        should_run, reason = True, "未指定 diff 范围，需运行 Python 单元测试。"

    if check_only:
        print(reason)
        github_output = os.environ.get("GITHUB_OUTPUT")
        if github_output:
            with open(github_output, "a", encoding="utf-8") as f:
                f.write(f"should_run={'true' if should_run else 'false'}\n")
        return 0 if should_run else 2

    if not should_run:
        print(reason)
        return 0
    if base_sha and head_sha:
        print(reason)

    tests_dir = root / "tests"
    if not tests_dir.exists():
        print("OK: tests/ directory not found, 0 tests run.")
        return 0

    all_files = sorted(tests_dir.glob("test_*.py"))
    to_run = [p for p in all_files if p.name not in CI_SKIPPED_TESTS]
    skipped_count = len(all_files) - len(to_run)

    if not to_run:
        print(f"OK: 0 tests run ({skipped_count} skipped).")
        return 0

    passed: list[str] = []
    failed: list[tuple[str, int, str]] = []
    by_name = {p.name: p for p in to_run}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(_run_single_python_test, root, path, timeout): path.name for path in to_run}
        for future in as_completed(futures):
            name, rc, output = future.result()
            if rc == 0:
                passed.append(name)
            else:
                failed.append((name, rc, output))

    # 仅在并发负载下出现少量偶发失败（<=5 组且 workers>1）时，无竞争串行复跑 1 次以区分调度抖动与真实回归
    retried_passed: list[str] = []
    if failed and workers > 1 and len(failed) <= 5:
        still_failed: list[tuple[str, int, str]] = []
        for name, _rc, _out in sorted(failed):
            r_name, r_rc, r_out = _run_single_python_test(root, by_name[name], timeout)
            if r_rc == 0:
                retried_passed.append(r_name)
                passed.append(r_name)
                print(f"::warning title=并发抖动复跑通过::{r_name} 在并发阶段失败，但串行无竞争复跑 1 次通过。")
            else:
                still_failed.append((r_name, r_rc, r_out))
        failed = still_failed

    retry_note = f", {len(retried_passed)} passed on serial retry" if retried_passed else ""
    print(f"Python tests summary: {len(passed)} passed{retry_note}, {skipped_count} skipped, {len(failed)} failed.")
    if failed:
        for name, rc, output in sorted(failed):
            print(f"\n--- FAILED: {name} (exit {rc}) ---")
            tail = output.splitlines()[-30:]
            for line in tail:
                print(line)
        return 1
    return 0


def should_auto_review(
    author_association: str,
    labels: list[str],
    event_action: str,
    label_name: str | None = None,
) -> tuple[bool, str]:
    """判断 PR 是否允许自动触发 Claude 审查。"""
    if event_action == "labeled" and label_name != "ai-review":
        return False, f"忽略非 ai-review 标签事件（{label_name or ''}）"
    assoc = (author_association or "").strip().upper()
    if assoc in TRUSTED_ASSOCIATIONS:
        return True, f"信任作者关联（{assoc}）"
    if "ai-review" in labels:
        return True, "PR 已带 ai-review 标签"
    return False, "首次外部贡献者 PR 需维护者添加 ai-review 标签或手动触发后再审查"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evo CI checks")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("code-no-tests", "tester-isolation"):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, default=REPO_ROOT)

    for name in ("supply-chain", "ruff"):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, default=REPO_ROOT)
        p.add_argument("--base-sha", default=None)
        p.add_argument("--head-sha", default=None)

    p_gate = sub.add_parser("claude-gate")
    p_gate.add_argument("--author-association", default="")
    p_gate.add_argument("--labels-json", default="[]")
    p_gate.add_argument("--event-action", default="")
    p_gate.add_argument("--label-name", default=None)

    p_py_tests = sub.add_parser("run-python-tests")
    p_py_tests.add_argument("--root", type=Path, default=REPO_ROOT)
    p_py_tests.add_argument("--base-sha", default=None)
    p_py_tests.add_argument("--head-sha", default=None)
    p_py_tests.add_argument("--workers", type=int, default=4)
    p_py_tests.add_argument("--timeout", type=int, default=120)
    p_py_tests.add_argument("--check-only", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    args = _build_parser().parse_args(argv)

    if args.command == "code-no-tests":
        errors = check_code_no_tests(args.root)
    elif args.command == "tester-isolation":
        errors = check_tester_isolation(args.root)
    elif args.command == "supply-chain":
        errors = check_supply_chain(args.root, args.base_sha, args.head_sha)
    elif args.command == "ruff":
        errors = check_ruff(args.root, args.base_sha, args.head_sha)
    elif args.command == "claude-gate":
        labels = json.loads(args.labels_json or "[]")
        allowed, reason = should_auto_review(
            args.author_association,
            [str(x) for x in labels],
            args.event_action,
            args.label_name,
        )
        print(reason)
        return 0 if allowed else 1
    elif args.command == "run-python-tests":
        return run_python_tests(
            args.root,
            args.base_sha,
            args.head_sha,
            workers=args.workers,
            timeout=args.timeout,
            check_only=args.check_only,
        )
    else:
        raise ValueError(f"Unknown command: {args.command}")

    if errors:
        for err in errors:
            print(err, file=sys.stderr if not err.startswith("::error ") else sys.stdout)
        return 1

    print(f"OK: {args.command} passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
