"""CI 静态检查与门禁脚本（仅使用 Python 标准库）。"""

from __future__ import annotations

import argparse
import ast
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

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

DIFF_RUFF_SELECT = "E9,F63,F7,F821,F822,F823,F811,F401,F841,E711,E712"
FULL_RUFF_SELECT = "E9,F63,F7"
RUFF_TARGETS = ("code", "tools", "tests", ".github/scripts")

SUPPLY_CHAIN_SKIP_FILES = frozenset({
    ".github/scripts/ci_checks.py",
    "tests/test_ci_checks.py",
})

CI_COMMENT_MARKER = "<!-- evo-ci-review -->"
CI_REPORT_JOB_ORDER = ("server-tests", "repo-hygiene", "python-tests")
CI_REPORT_MAX_BYTES = 64 * 1024
CI_DETAILS_MAX_CHARS = 6000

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

TEST_SKIP_CODE = 3
CI_EXCLUDED_AGGREGATE_TESTS = frozenset({"test_packs.py"})

CI_CONTRACT_TESTS: tuple[str, ...] = (
    "test_ci_checks.py",
    "test_claude_review_redact.py",
)

CI_ONLY_TRIGGER_FILES = frozenset({
    ".github/workflows/ci_comment.yml",
    ".github/workflows/claude_review.yml",
    ".github/scripts/claude_review.py",
    ".github/labels.yml",
    "tests/test_ci_checks.py",
    "tests/test_claude_review_redact.py",
})

PYTHON_TEST_TRIGGER_PREFIXES = (
    "code/",
    "tests/",
    "tools/",
    "config/",
    "panel/",
    "assets/",
    "server/",
    "release/",
    ".github/scripts/ci_checks.py",
    ".github/workflows/ci.yml",
)

PYTHON_TEST_TRIGGER_FILES = frozenset({
    "requirements.txt",
    "requirements-dev.txt",
    "pyproject.toml",
    "CHANGELOG.md",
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


def _ruff_cmd() -> list[str]:
    # 优先走当前解释器的 -m ruff（不激活 .venv 也能跑），缺失时回退 PATH 中的 ruff
    if importlib.util.find_spec("ruff") is not None:
        return [sys.executable, "-m", "ruff"]
    if shutil.which("ruff"):
        return ["ruff"]
    return [sys.executable, "-m", "ruff"]


def _run_ruff_json(root: Path, select: str, targets: list[str]) -> list[dict]:
    if not targets:
        return []
    proc = subprocess.run(
        [*_ruff_cmd(), "check", "--no-cache", "--output-format", "json", "--select", select, *targets],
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


def _classify_python_test_scope(
    root: Path,
    base_sha: str | None,
    head_sha: str | None,
    base_ref: str = "",
) -> tuple[str, str]:
    """按目标分支与 diff 范围判定单测档位：full（全量）/ ci_only（仅 CI 契约测试）/ skip（跳过）。"""
    if str(base_ref or "").strip() == "main":
        return "full", "目标分支为 main（发版合入），强制运行全量 Python 单元测试。"
    if not (base_sha and head_sha):
        return "full", "未指定 diff 范围，需运行全量 Python 单元测试。"
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "diff", "--name-only", f"{base_sha}...{head_sha}"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return "full", "无法计算 diff，保守运行全量 Python 单元测试。"
    changed = [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]
    ci_only_hit: str | None = None
    for path in changed:
        if path in CI_ONLY_TRIGGER_FILES:
            ci_only_hit = ci_only_hit or path
            continue
        if path in PYTHON_TEST_TRIGGER_FILES or path.startswith(PYTHON_TEST_TRIGGER_PREFIXES):
            return "full", f"命中全量测试触发路径：{path}"
    if ci_only_hit is not None:
        return "ci_only", f"仅涉及附属 CI 文件：{ci_only_hit}"
    return "skip", "未涉及代码或配置，跳过 Python 单测"


def _run_single_python_test(
    root: Path,
    test_path: Path,
    timeout: int,
    *,
    use_run_all: bool = False,
) -> tuple[str, int, str]:
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if use_run_all:
        cmd = [sys.executable, str(root / "tests" / "run_all.py"), "--one", test_path.stem]
    else:
        cmd = [sys.executable, str(test_path)]
    try:
        proc = subprocess.run(
            cmd,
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


def _cap_details(items: list[str], max_chars: int = CI_DETAILS_MAX_CHARS) -> list[str]:
    """限制 details 列表总字符数，避免报告体积膨胀。"""
    capped: list[str] = []
    remaining = max_chars
    for item in items:
        if remaining <= 0:
            break
        text = str(item)
        if len(text) <= remaining:
            capped.append(text)
            remaining -= len(text)
        else:
            suffix = "\n... (truncated)"
            keep = max(0, remaining - len(suffix))
            if keep > 0:
                capped.append(text[:keep] + suffix)
            else:
                capped.append(text[:remaining])
            break
    return capped


def _write_python_test_report(
    report_json: Path | None,
    *,
    status: str,
    summary: str,
    duration_sec: float,
    details: list[str],
) -> None:
    if report_json is None:
        return
    payload = {
        "job": "python-tests",
        "name": "Python Unit Tests (Windows)",
        "status": status,
        "summary": summary,
        "duration_sec": round(duration_sec, 1),
        "details": _cap_details(details, CI_DETAILS_MAX_CHARS),
    }
    report_json.parent.mkdir(parents=True, exist_ok=True)
    report_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run_python_tests(
    root: Path,
    base_sha: str | None = None,
    head_sha: str | None = None,
    workers: int = 4,
    timeout: int = 120,
    check_only: bool = False,
    report_json: Path | None = None,
    base_ref: str = "",
) -> int:
    """并发运行 tests/test_*.py（排除 CI_SKIPPED_TESTS），支持三档范围判定（full/ci_only/skip）。"""
    t0 = time.monotonic()
    mode, reason = _classify_python_test_scope(root, base_sha, head_sha, base_ref=base_ref)
    should_run = mode != "skip"

    if check_only:
        print(reason)
        github_output = os.environ.get("GITHUB_OUTPUT")
        if github_output:
            with open(github_output, "a", encoding="utf-8") as f:
                f.write(f"should_run={'true' if should_run else 'false'}\n")
                f.write(f"mode={mode}\n")
        return 0 if should_run else 2

    if not should_run:
        print(reason)
        _write_python_test_report(
            report_json,
            status="skipped",
            summary=reason,
            duration_sec=time.monotonic() - t0,
            details=[],
        )
        return 0
    print(reason)

    tests_dir = root / "tests"
    if not tests_dir.exists():
        summary = "未发现 tests/ 目录，0 项测试运行"
        print(f"OK: {summary}")
        _write_python_test_report(
            report_json,
            status="passed",
            summary=summary,
            duration_sec=time.monotonic() - t0,
            details=[],
        )
        return 0

    use_run_all = mode == "full" and (tests_dir / "run_all.py").is_file()
    if mode == "ci_only":
        to_run = [tests_dir / name for name in CI_CONTRACT_TESTS if (tests_dir / name).is_file()]
        static_skipped_count = 0
    else:
        # 排除手动聚合入口 test_packs.py 与 tests/run_all.py 保持一致
        all_files = [
            p for p in sorted(tests_dir.glob("test_*.py"))
            if p.name not in CI_EXCLUDED_AGGREGATE_TESTS
        ]
        to_run = [p for p in all_files if p.name not in CI_SKIPPED_TESTS]
        static_skipped_count = len(all_files) - len(to_run)

    if not to_run:
        summary = f"0 项测试运行（{static_skipped_count} 跳过）"
        print(f"OK: {summary}")
        _write_python_test_report(
            report_json,
            status="passed",
            summary=summary,
            duration_sec=time.monotonic() - t0,
            details=[],
        )
        return 0

    passed: list[str] = []
    runtime_skipped: list[str] = []
    failed: list[tuple[str, int, str]] = []
    by_name = {p.name: p for p in to_run}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(_run_single_python_test, root, path, timeout, use_run_all=use_run_all): path.name
            for path in to_run
        }
        for future in as_completed(futures):
            name, rc, output = future.result()
            if rc == 0:
                passed.append(name)
            elif rc == TEST_SKIP_CODE:
                runtime_skipped.append(name)
            else:
                failed.append((name, rc, output))

    # 仅在并发负载下出现少量偶发失败（<=5 组且 workers>1）时，无竞争串行复跑 1 次以区分调度抖动与真实回归
    retried_passed: list[str] = []
    if failed and workers > 1 and len(failed) <= 5:
        still_failed: list[tuple[str, int, str]] = []
        for name, _rc, _out in sorted(failed):
            r_name, r_rc, r_out = _run_single_python_test(root, by_name[name], timeout, use_run_all=use_run_all)
            if r_rc == 0:
                retried_passed.append(r_name)
                passed.append(r_name)
                print(f"::warning title=并发抖动复跑通过::{r_name} 在并发阶段失败，但串行无竞争复跑 1 次通过。")
            elif r_rc == TEST_SKIP_CODE:
                runtime_skipped.append(r_name)
                print(f"::warning title=并发抖动复跑跳过::{r_name} 在并发阶段失败，但串行无竞争复跑返回跳过（exit {TEST_SKIP_CODE}）。")
            else:
                still_failed.append((r_name, r_rc, r_out))
        failed = still_failed

    total_skipped = static_skipped_count + len(runtime_skipped)
    if runtime_skipped:
        print(f"Runtime skipped ({len(runtime_skipped)}): {', '.join(sorted(runtime_skipped))}")

    retry_note = f"（含 {len(retried_passed)} 项串行复跑通过）" if retried_passed else ""
    if mode == "ci_only":
        skip_part = f"，{total_skipped} 跳过" if total_skipped else ""
        summary = f"仅运行 CI 契约测试：{len(passed)} 通过{retry_note}{skip_part}，{len(failed)} 失败"
    else:
        summary = f"{len(passed)} 通过{retry_note}，{total_skipped} 跳过，{len(failed)} 失败"
    print(f"Python tests summary: {summary}")

    details: list[str] = []
    for name in sorted(retried_passed):
        details.append(f"[抖动复跑通过] {name}")
    if failed:
        for name, rc, output in sorted(failed):
            print(f"\n--- FAILED: {name} (exit {rc}) ---")
            tail_lines = output.splitlines()[-20:]
            for line in output.splitlines()[-30:]:
                print(line)
            details.append(f"[失败] {name} (exit {rc}):\n" + "\n".join(tail_lines))
        _write_python_test_report(
            report_json,
            status="failed",
            summary=summary,
            duration_sec=time.monotonic() - t0,
            details=details,
        )
        return 1

    _write_python_test_report(
        report_json,
        status="passed",
        summary=summary,
        duration_sec=time.monotonic() - t0,
        details=details,
    )
    return 0


CI_JOB_DISPLAY_NAMES: dict[str, str] = {
    "server-tests": "Server Worker Tests (Node)",
    "repo-hygiene": "Repo Hygiene & Static Checks",
    "python-tests": "Python Unit Tests (Windows)",
}
CI_JOB_NAME_TO_ID: dict[str, str] = {
    "Server Worker Tests (Node)": "server-tests",
    "Repo Hygiene & Static Checks": "repo-hygiene",
    "Python Unit Tests (Windows, No-Captures)": "python-tests",
    "Python Unit Tests (Windows)": "python-tests",
}


def _parse_iso_duration(started_at: object, completed_at: object) -> float | None:
    if not isinstance(started_at, str) or not isinstance(completed_at, str) or not started_at or not completed_at:
        return None
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        end = datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
        delta = (end - start).total_seconds()
    except (ValueError, TypeError):
        return None
    return max(0.0, round(delta, 1))


def reports_from_github_jobs(jobs: list[dict]) -> list[dict]:
    """将 GitHub Actions Jobs API 响应转为标准 CI 报告（用于无报告产物或部分缺失时兜底）。"""
    conclusion_map = {
        "success": ("passed", "已通过"),
        "skipped": ("skipped", "已跳过"),
        "failure": ("failed", "检查失败，详见 View run"),
        "timed_out": ("failed", "运行超时"),
        "action_required": ("failed", "等待审批"),
        "cancelled": ("cancelled", "运行已取消，非代码失败"),
    }
    reports: list[dict] = []
    seen: set[str] = set()
    for item in jobs:
        if not isinstance(item, dict):
            continue
        job_id = CI_JOB_NAME_TO_ID.get(str(item.get("name") or ""))
        if not job_id or job_id in seen:
            continue
        seen.add(job_id)
        raw_conclusion = str(item.get("conclusion") or "").strip().lower()
        status, summary = conclusion_map.get(raw_conclusion, ("unknown", f"状态：{raw_conclusion or 'unknown'}"))
        reports.append({
            "job": job_id,
            "name": CI_JOB_DISPLAY_NAMES[job_id],
            "status": status,
            "summary": summary,
            "duration_sec": _parse_iso_duration(item.get("started_at"), item.get("completed_at")),
            "details": [],
        })
    return reports


def fetch_run_job_reports(repo: str, run_id: str) -> list[dict]:
    """无报告产物或部分缺失时通过 GitHub Jobs API 兜底拉取子任务状态。"""
    clean_run_id = str(run_id or "").strip()
    if not repo or not re.fullmatch(r"[0-9]+", clean_run_id):
        return []
    try:
        proc = subprocess.run(
            ["gh", "api", f"repos/{repo}/actions/runs/{clean_run_id}/jobs?per_page=100"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"::warning::拉取 Jobs API 失败：{exc}", file=sys.stderr)
        return []
    if proc.returncode != 0:
        print(f"::warning::拉取 Jobs API 失败：{proc.stderr.strip()[:200]}", file=sys.stderr)
        return []
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    return reports_from_github_jobs(jobs) if isinstance(jobs, list) else []


def _sanitize_markdown_text(text: str) -> str:
    """转义可破坏折叠块、注入脚本或伪造评论锚点的 HTML 片段。"""
    cleaned = str(text or "")
    cleaned = cleaned.replace("<!--", "&lt;!--").replace("-->", "--&gt;")
    cleaned = re.sub(r"</details\s*>", "&lt;/details&gt;", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<script", "&lt;script", cleaned, flags=re.IGNORECASE)
    return cleaned


def _sanitize_inline_markdown(text: str, max_len: int = 160) -> str:
    """净化来自外部 PR 的行内文本，阻断钓鱼链接、图片外链、HTML 注入与 @提及 骚扰。"""
    single_line = " ".join(_sanitize_markdown_text(text).splitlines()).strip()
    single_line = single_line.replace("@", "@\u200b")
    single_line = re.sub(r"(?i)(https?)(://)", lambda m: f"{m.group(1)}\u200b{m.group(2)}", single_line)
    for ch, rep in (("<", "&lt;"), (">", "&gt;"), ("[", "\\["), ("]", "\\]"), ("!", "\\!"), ("|", "\\|")):
        single_line = single_line.replace(ch, rep)
    if len(single_line) > max_len:
        return single_line[: max_len - 1] + "…"
    return single_line


def _sanitize_commit_subject(subject: str, max_len: int = 100) -> str:
    cleaned = _sanitize_inline_markdown(subject, max_len=max_len)
    return cleaned or "(no commit message)"


def _format_duration(seconds: object) -> str:
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return "-"
    total = int(round(seconds))
    if total < 60:
        return f"{total}s"
    minutes, secs = divmod(total, 60)
    return f"{minutes}m {secs}s"


def find_sticky_comment_id(comments: list[dict], marker: str = CI_COMMENT_MARKER) -> int | None:
    """仅匹配 github-actions[bot] 且包含锚点的最新一条评论 ID，防止他人评论伪造劫持。"""
    for comment in reversed(comments):
        if not isinstance(comment, dict):
            continue
        user = comment.get("user")
        login = user.get("login") if isinstance(user, dict) else None
        body = comment.get("body")
        if login == "github-actions[bot]" and isinstance(body, str) and marker in body:
            cid = comment.get("id")
            if isinstance(cid, int) and not isinstance(cid, bool):
                return cid
    return None


def load_ci_reports(reports_dir: Path) -> list[dict]:
    """从目录递归加载 ci-report-*.json（单文件上限 64 KB，损坏或超限安全跳过）。"""
    if not reports_dir.exists():
        return []
    reports: list[dict] = []
    for path in sorted(reports_dir.rglob("ci-report-*.json")):
        try:
            if not path.is_file() or path.stat().st_size > CI_REPORT_MAX_BYTES:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            reports.append(data)
    return reports


def render_ci_comment(
    reports: list[dict],
    *,
    head_sha: str,
    commit_subject: str,
    run_url: str,
    repo: str,
    workflow_conclusion: str = "",
) -> str:
    """渲染固定动态编辑的 CI Review 评论正文。"""
    order_map = {job: idx for idx, job in enumerate(CI_REPORT_JOB_ORDER)}
    trusted_reports = [r for r in reports if str(r.get("job", "")) in CI_JOB_DISPLAY_NAMES]
    ordered = sorted(
        trusted_reports,
        key=lambda r: (order_map.get(str(r.get("job", "")), len(order_map)), str(r.get("job", ""))),
    )

    short_sha = (head_sha or "")[:7] or "unknown"
    clean_subject = _sanitize_commit_subject(commit_subject)
    commit_url = f"https://github.com/{repo}/commit/{head_sha}" if repo and head_sha else run_url

    statuses = [str(r.get("status", "")).lower() for r in ordered]
    conclusion = (workflow_conclusion or "").strip().lower()
    if any(s == "failed" for s in statuses) or conclusion in ("failure", "timed_out"):
        status_heading = "### Failed"
    elif ordered and all(s in ("passed", "skipped") for s in statuses) and conclusion in ("", "success"):
        status_heading = "### Passed"
    else:
        status_heading = "### ℹ️ Info"

    status_labels = {
        "passed": "通过",
        "failed": "失败",
        "skipped": "跳过",
        "cancelled": "已取消",
    }

    lines = [
        CI_COMMENT_MARKER,
        "## CI Review ૮₍ ˃̵ᴗ˂̵₎ა",
        f"<sub>ran on [`{short_sha}`]({commit_url}) — {clean_subject} · [View run]({run_url})</sub>",
        "",
        status_heading,
        "",
        "| 检查项 | 状态 | 摘要 | 耗时 |",
        "| --- | --- | --- | --- |",
    ]

    detail_blocks: list[str] = []
    debug_durations: list[str] = []

    if not ordered:
        lines.append("| CI 报告 | 未知 | 未收集到子任务报告 | - |")
    else:
        for r in ordered:
            job_id = str(r.get("job", ""))
            name = CI_JOB_DISPLAY_NAMES[job_id]
            st = str(r.get("status", "")).lower()
            st_text = status_labels.get(st, "未知")
            summary = _sanitize_inline_markdown(str(r.get("summary") or ""), max_len=160) or "-"
            dur = _format_duration(r.get("duration_sec"))
            lines.append(f"| {name} | {st_text} | {summary} | {dur} |")
            debug_durations.append(f"- {name}: {dur}（{st_text}）")

            raw_details = r.get("details")
            if isinstance(raw_details, list) and raw_details:
                sanitized_items = [_sanitize_markdown_text(str(d)) for d in raw_details if str(d).strip()]
                if sanitized_items:
                    detail_blocks.append(f"[{name}]\n" + "\n".join(sanitized_items))

    if detail_blocks:
        joined_details = "\n\n".join(detail_blocks).replace("```", "` ` `")
        lines.extend([
            "",
            "<details><summary>展开失败与告警明细</summary>",
            "",
            "```text",
            joined_details,
            "```",
            "",
            "</details>",
        ])

    skipped_list = ", ".join(f"`{name}`" for name in sorted(CI_SKIPPED_TESTS))
    lines.extend([
        "",
        "<details><summary>调试信息 · 耗时与跳过说明</summary>",
        "",
        *debug_durations,
        f"- CI 默认跳过本地截图/桌面环境测试（{len(CI_SKIPPED_TESTS)} 组）：{skipped_list}",
        "",
        "</details>",
    ])
    return "\n".join(lines) + "\n"


def _parse_gh_paginated_json(raw: str) -> list[dict]:
    decoder = json.JSONDecoder()
    items: list[dict] = []
    idx = 0
    length = len(raw)
    while idx < length:
        while idx < length and raw[idx].isspace():
            idx += 1
        if idx >= length:
            break
        obj, idx = decoder.raw_decode(raw, idx)
        if isinstance(obj, list):
            items.extend(x for x in obj if isinstance(x, dict))
        elif isinstance(obj, dict):
            items.append(obj)
    return items


def find_pr_number_by_sha(pulls: list[dict], head_sha: str) -> int | None:
    """从开放 PR 列表中按 head.sha 精确匹配 PR 编号（Fork PR 兜底）。"""
    target = (head_sha or "").strip().lower()
    if not target:
        return None
    for pull in pulls:
        if not isinstance(pull, dict):
            continue
        head = pull.get("head")
        sha = head.get("sha") if isinstance(head, dict) else None
        if isinstance(sha, str) and sha.strip().lower() == target:
            num = pull.get("number")
            if isinstance(num, int) and not isinstance(num, bool):
                return num
    return None


def upsert_ci_comment(
    *,
    repo: str,
    pr_number: int | None,
    head_sha: str = "",
    body_file: Path,
) -> int:
    """查找并更新或新建 PR 的固定 CI Review 评论。"""
    resolved_pr = pr_number
    if resolved_pr is None:
        if not head_sha.strip():
            print("INFO: no PR number or head SHA provided, skipping sticky comment.")
            return 0
        pulls_proc = subprocess.run(
            ["gh", "api", "--paginate", f"repos/{repo}/pulls?state=open&per_page=100"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if pulls_proc.returncode != 0:
            print(pulls_proc.stderr.strip() or pulls_proc.stdout.strip(), file=sys.stderr)
            return pulls_proc.returncode
        pulls = _parse_gh_paginated_json(pulls_proc.stdout)
        resolved_pr = find_pr_number_by_sha(pulls, head_sha)
        if resolved_pr is None:
            print(f"INFO: no open PR found matching head SHA {head_sha[:7]}, skipping sticky comment.")
            return 0

    list_proc = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{repo}/issues/{resolved_pr}/comments?per_page=100"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if list_proc.returncode != 0:
        print(list_proc.stderr.strip() or list_proc.stdout.strip(), file=sys.stderr)
        return list_proc.returncode

    comments = _parse_gh_paginated_json(list_proc.stdout)
    comment_id = find_sticky_comment_id(comments)
    if comment_id is not None:
        cmd = [
            "gh",
            "api",
            "-X",
            "PATCH",
            f"repos/{repo}/issues/comments/{comment_id}",
            "-F",
            f"body=@{body_file}",
        ]
        action = f"updated comment {comment_id}"
    else:
        cmd = [
            "gh",
            "api",
            "-X",
            "POST",
            f"repos/{repo}/issues/{resolved_pr}/comments",
            "-F",
            f"body=@{body_file}",
        ]
        action = "created sticky comment"

    post_proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if post_proc.returncode != 0:
        print(post_proc.stderr.strip() or post_proc.stdout.strip(), file=sys.stderr)
        return post_proc.returncode
    print(f"OK: {action} on {repo}#{resolved_pr}.")
    return 0


def should_auto_review(
    author_association: str,
    labels: list[str],
    event_action: str,
    label_name: str | None = None,
) -> tuple[bool, str]:
    """判断 PR 是否允许触发 Claude 审查（仅 ai-review 打标事件或批量扫描已打标 PR 放行）。"""
    _ = author_association
    if event_action == "labeled":
        if label_name != "ai-review":
            return False, f"忽略非 ai-review 标签事件（{label_name or ''}）"
        if "ai-review" not in labels:
            return False, "PR 当前未带 ai-review 标签"
        return True, "维护者已添加 ai-review 标签"
    if event_action == "batch":
        if "ai-review" in labels:
            return True, "PR 已带 ai-review 标签"
        return False, "未带 ai-review 标签的 PR 在批量审查中跳过"
    return False, f"已关闭非打标自动审查（{event_action or 'unknown'}），需维护者添加 ai-review 标签或手动触发"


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
    p_py_tests.add_argument("--base-ref", default="")
    p_py_tests.add_argument("--workers", type=int, default=4)
    p_py_tests.add_argument("--timeout", type=int, default=120)
    p_py_tests.add_argument("--check-only", action="store_true")
    p_py_tests.add_argument("--report-json", type=Path, default=None)

    p_render = sub.add_parser("render-ci-comment")
    p_render.add_argument("--reports-dir", type=Path, required=True)
    p_render.add_argument("--head-sha", required=True)
    p_render.add_argument("--commit-subject", default="")
    p_render.add_argument("--run-url", required=True)
    p_render.add_argument("--repo", required=True)
    p_render.add_argument("--run-id", default="")
    p_render.add_argument("--conclusion", default="")
    p_render.add_argument("--out", type=Path, default=None)

    p_upsert = sub.add_parser("upsert-ci-comment")
    p_upsert.add_argument("--repo", required=True)
    p_upsert.add_argument("--pr-number", default="")
    p_upsert.add_argument("--head-sha", default="")
    p_upsert.add_argument("--body-file", type=Path, required=True)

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
            report_json=args.report_json,
            base_ref=args.base_ref,
        )
    elif args.command == "render-ci-comment":
        reports = load_ci_reports(args.reports_dir)
        existing_ids = {str(r.get("job", "")) for r in reports if str(r.get("job", "")) in CI_JOB_DISPLAY_NAMES}
        if args.run_id and len(existing_ids) < len(CI_JOB_DISPLAY_NAMES):
            for fb in fetch_run_job_reports(args.repo, args.run_id):
                if fb["job"] not in existing_ids:
                    reports.append(fb)
                    existing_ids.add(fb["job"])
        body = render_ci_comment(
            reports,
            head_sha=args.head_sha,
            commit_subject=args.commit_subject,
            run_url=args.run_url,
            repo=args.repo,
            workflow_conclusion=args.conclusion,
        )
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(body, encoding="utf-8")
        else:
            print(body, end="")
        return 0
    elif args.command == "upsert-ci-comment":
        raw_pr = str(args.pr_number or "").strip()
        pr_num = int(raw_pr) if raw_pr.isdigit() else None
        return upsert_ci_comment(
            repo=args.repo,
            pr_number=pr_num,
            head_sha=args.head_sha,
            body_file=args.body_file,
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
