"""CI 安全加固与静态检查契约测试（不用截图，不依赖 dxcam）。"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / ".github" / "scripts"))
import ci_checks  # noqa: E402


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        [
            "git",
            "-c",
            "user.name=EvoTest",
            "-c",
            "user.email=test@example.com",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(repo: Path) -> str:
    _git(repo, "init")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _commit_all(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def test_code_no_tests(tmp: Path) -> dict[str, tuple[bool, object]]:
    repo_errs = ci_checks.check_code_no_tests(ROOT)

    bad_root = tmp / "code_no_tests_bad"
    (bad_root / "code" / "sub").mkdir(parents=True)
    (bad_root / "code" / "sub" / "bad.py").write_text("from tests import fake_game\n", encoding="utf-8")
    nested_errs = ci_checks.check_code_no_tests(bad_root)

    return {
        "当前仓库 code/ 不导入 tests/": (repo_errs == [], repo_errs),
        "code/sub/bad.py 嵌套导入 tests 必红": (
            len(nested_errs) == 1 and "code/sub/bad.py:1: from tests import" in nested_errs[0],
            nested_errs,
        ),
    }


def test_tester_isolation(tmp: Path) -> dict[str, tuple[bool, object]]:
    repo_errs = ci_checks.check_tester_isolation(ROOT)

    # 临时副本 A：tester_info 顶层/懒导入 paths 必红
    copy_a = tmp / "tester_iso_direct"
    shutil.copytree(ROOT / "code", copy_a / "code")
    tester_info = copy_a / "code" / "tester_info.py"
    tester_info.write_text(
        tester_info.read_text(encoding="utf-8") + "\ndef _bad():\n    import paths\n    return paths\n",
        encoding="utf-8",
    )
    errs_a = ci_checks.check_tester_isolation(copy_a)

    # 临时副本 B：game_aspect 顶层导入 paths 必红并打印完整依赖链
    copy_b = tmp / "tester_iso_transitive"
    shutil.copytree(ROOT / "code", copy_b / "code")
    game_aspect = copy_b / "code" / "game_aspect.py"
    game_aspect.write_text(
        "import paths\n" + game_aspect.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    errs_b = ci_checks.check_tester_isolation(copy_b)

    return {
        "当前仓库 evo_tester / tester_window 隔离闭包必绿": (repo_errs == [], repo_errs),
        "tester_info 懒导入 paths 必红": (
            any("tester_info.py" in e and "paths" in e for e in errs_a),
            errs_a,
        ),
        "game_aspect 顶层导入 paths 必红并带依赖链": (
            any(" -> game_aspect -> paths" in e for e in errs_b),
            errs_b,
        ),
    }


def test_supply_chain(tmp: Path) -> dict[str, tuple[bool, object]]:
    repo_errs = ci_checks.check_supply_chain(ROOT)

    # 根目录 setup.py 必红
    setup_root = tmp / "sc_setup"
    setup_root.mkdir()
    (setup_root / "setup.py").write_text("print('poison')\n", encoding="utf-8")
    setup_errs = ci_checks.check_supply_chain(setup_root)

    # 临时 git 仓库 diff 中加 extraheader 与 ==BUILD_OUT_ 超长载荷必红
    git_root = tmp / "sc_git"
    (git_root / "code").mkdir(parents=True)
    (git_root / "code" / "ok.py").write_text("x = 1\n", encoding="utf-8")
    base_sha = _init_git_repo(git_root)

    long_payload = "x = '" + ("A" * 4010) + "'  # base64\n"
    (git_root / "code" / "evil.py").write_text(
        'cmd = "git config --local http.https://github.com/.extraheader AUTHORIZATION"\n'
        'marker = "==BUILD_OUT_123"\n'
        + long_payload,
        encoding="utf-8",
    )
    head_sha = _commit_all(git_root, "add suspicious lines")
    diff_errs = ci_checks.check_supply_chain(git_root, base_sha, head_sha)

    return {
        "当前仓库供应链检查必绿": (repo_errs == [], repo_errs),
        "仓库根目录存在 setup.py 必红": (
            any("setup.py" in e for e in setup_errs),
            setup_errs,
        ),
        "diff 新增 extraheader / ==BUILD_OUT_ / 超长载荷必红": (
            any("extraheader" in e for e in diff_errs)
            and any("build marker" in e for e in diff_errs)
            and any("long obfuscated" in e for e in diff_errs),
            diff_errs,
        ),
    }


def test_ruff(tmp: Path) -> dict[str, tuple[bool, object]]:
    repo_errs = ci_checks.check_ruff(ROOT)

    git_root = tmp / "ruff_git"
    (git_root / "code").mkdir(parents=True)
    legacy_file = git_root / "code" / "legacy.py"
    legacy_file.write_text(
        "def old_fn():\n"
        "    return undefined_legacy_name\n"
        "\n"
        "def ok_fn():\n"
        "    return 1\n",
        encoding="utf-8",
    )
    base_sha = _init_git_repo(git_root)

    # 修改 ok_fn 引入新的 F821，但不触碰第 2 行的历史 F821
    legacy_file.write_text(
        "def old_fn():\n"
        "    return undefined_legacy_name\n"
        "\n"
        "def ok_fn():\n"
        "    return undefined_new_name\n",
        encoding="utf-8",
    )
    head_sha = _commit_all(git_root, "introduce new F821 on line 5")
    diff_errs = ci_checks.check_ruff(git_root, base_sha, head_sha)

    return {
        "当前仓库 ruff E9,F63,F7 必绿": (repo_errs == [], repo_errs),
        "临时 git 仓库仅新行 F821 报错且不误报历史未改动行": (
            len(diff_errs) == 1 and "line=5::[F821]" in diff_errs[0] and "line=2::" not in diff_errs[0],
            diff_errs,
        ),
    }


def test_claude_gate_and_yaml() -> dict[str, tuple[bool, object]]:
    labels_data = yaml.safe_load((ROOT / ".github" / "labels.yml").read_text(encoding="utf-8"))
    has_ai_review_label = isinstance(labels_data, list) and any(
        isinstance(item, dict) and item.get("name") == "ai-review" and item.get("color") == "1d76db"
        for item in labels_data
    )

    workflow_data = yaml.safe_load((ROOT / ".github" / "workflows" / "claude_review.yml").read_text(encoding="utf-8"))
    # PyYAML parses bare `on:` as boolean True
    on_block = workflow_data.get("on", workflow_data.get(True, {}))
    pr_types = (on_block.get("pull_request_target") or {}).get("types") or []
    review_steps = ((workflow_data.get("jobs") or {}).get("review") or {}).get("steps") or []
    checkout_with = (review_steps[0].get("with") or {}) if review_steps else {}

    gate_cases = [
        ("NONE", [], "opened", None, False),
        ("FIRST_TIME_CONTRIBUTOR", [], "opened", None, False),
        ("FIRST_TIME_CONTRIBUTOR", ["bug"], "labeled", "bug", False),
        ("FIRST_TIME_CONTRIBUTOR", ["ai-review"], "labeled", "ai-review", True),
        ("OWNER", [], "opened", None, True),
        ("CONTRIBUTOR", [], "synchronize", None, True),
    ]
    gate_results = [
        (assoc, labels, action, label, ci_checks.should_auto_review(assoc, labels, action, label)[0], expected)
        for assoc, labels, action, label, expected in gate_cases
    ]
    gate_ok = all(actual == expected for *_, actual, expected in gate_results)

    ci_raw_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ci_data = yaml.safe_load(ci_raw_text)
    ci_on = ci_data.get("on", ci_data.get(True, {})) if isinstance(ci_data, dict) else {}
    ci_pr_types = (ci_on.get("pull_request") or {}).get("types") or []
    ci_safe = (
        isinstance(ci_data, dict)
        and "pull_request" in ci_on
        and "edited" not in ci_pr_types
        and "pull_request_target" not in ci_on
        and "pull_request_target" not in ci_raw_text
        and "secrets." not in ci_raw_text
        and "python-tests" in (ci_data.get("jobs") or {})
    )

    return {
        "labels.yml 包含 ai-review 标签且 YAML 合法": (has_ai_review_label, labels_data),
        "claude_review.yml 合法且保留 labeled 触发与安全检出约束": (
            isinstance(workflow_data, dict)
            and "labeled" in pr_types
            and checkout_with.get("persist-credentials") is False,
            (pr_types, checkout_with),
        ),
        "ci.yml 合法且不含 pull_request_target 或 secrets.": (ci_safe, (ci_on, list((ci_data or {}).get("jobs", {})))),
        "should_auto_review 门禁矩阵符合预期": (gate_ok, gate_results),
    }


def test_run_python_tests(tmp: Path) -> dict[str, tuple[bool, object]]:
    # 1) 纯文档 diff 判定跳过，即使 tests/ 里有会失败的测试也不运行
    docs_repo = tmp / "py_tests_docs_only"
    (docs_repo / "tests").mkdir(parents=True)
    (docs_repo / "docs").mkdir(parents=True)
    (docs_repo / "tests" / "test_boom.py").write_text("raise AssertionError('should not run')\n", encoding="utf-8")
    (docs_repo / "docs" / "readme.md").write_text("# v1\n", encoding="utf-8")
    base_sha = _init_git_repo(docs_repo)
    (docs_repo / "docs" / "readme.md").write_text("# v2\n", encoding="utf-8")
    head_sha = _commit_all(docs_repo, "docs only")
    rc_docs_check = ci_checks.run_python_tests(docs_repo, base_sha, head_sha, check_only=True)
    rc_docs = ci_checks.run_python_tests(docs_repo, base_sha, head_sha, workers=2, timeout=30)

    # 2) 临时目录中正常测试通过，故意断言失败的测试必红
    pass_dir = tmp / "py_tests_pass"
    (pass_dir / "tests").mkdir(parents=True)
    (pass_dir / "tests" / "test_ok.py").write_text("assert 1 + 1 == 2\n", encoding="utf-8")
    rc_pass_check = ci_checks.run_python_tests(pass_dir, check_only=True)
    rc_pass = ci_checks.run_python_tests(pass_dir, workers=2, timeout=30)

    fail_dir = tmp / "py_tests_fail"
    (fail_dir / "tests").mkdir(parents=True)
    (fail_dir / "tests" / "test_ok.py").write_text("assert 1 + 1 == 2\n", encoding="utf-8")
    (fail_dir / "tests" / "test_bad.py").write_text("assert 1 + 1 == 3, 'intentional failure'\n", encoding="utf-8")
    rc_fail = ci_checks.run_python_tests(fail_dir, workers=2, timeout=30)

    # 3) 偶发并发抖动（首跑失败、串行复跑成功）返回 0，真实确定性失败仍返回 1
    flake_dir = tmp / "py_tests_flake"
    (flake_dir / "tests").mkdir(parents=True)
    marker = flake_dir / "seen.flag"
    (flake_dir / "tests" / "test_flaky.py").write_text(
        f"from pathlib import Path\np = Path({str(marker)!r})\nif not p.exists():\n    p.write_text('1', encoding='utf-8')\n    raise SystemExit(1)\n",
        encoding="utf-8",
    )
    rc_flake = ci_checks.run_python_tests(flake_dir, workers=2, timeout=30)

    return {
        "run-python-tests 纯文档 diff 直接跳过返回 0（--check-only 返回 2）": (
            rc_docs_check == 2 and rc_docs == 0,
            (rc_docs_check, rc_docs),
        ),
        "run-python-tests 正常测试绿、断言失败测试必红、偶发抖动串行复跑恢复": (
            rc_pass_check == 0 and rc_pass == 0 and rc_fail == 1 and rc_flake == 0,
            (rc_pass_check, rc_pass, rc_fail, rc_flake),
        ),
    }


def main() -> bool:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("CI 安全加固与静态检查契约测试")
    with tempfile.TemporaryDirectory(prefix="evo-ci-checks-") as tmp_dir:
        tmp = Path(tmp_dir)
        checks: dict[str, tuple[bool, object]] = {}
        checks.update(test_code_no_tests(tmp))
        checks.update(test_tester_isolation(tmp))
        checks.update(test_supply_chain(tmp))
        checks.update(test_ruff(tmp))
        checks.update(test_claude_gate_and_yaml())
        checks.update(test_run_python_tests(tmp))

    all_ok = True
    for name, (ok, detail) in checks.items():
        print(f"  {'✅' if ok else '❌'} {name}")
        if not ok:
            all_ok = False
            print(f"     detail={detail!r}")
    return all_ok


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
