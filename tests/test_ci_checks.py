"""CI 安全加固与静态检查契约测试（不用截图，不依赖 dxcam）。"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap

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

    dev_req_text = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    has_dev_ruff = any(
        line.strip().lower().startswith("ruff") and not line.strip().startswith("#")
        for line in dev_req_text.splitlines()
    )
    ruff_cmd_ok = (
        hasattr(ci_checks, "_ruff_cmd")
        and ci_checks._ruff_cmd() in ([sys.executable, "-m", "ruff"], ["ruff"])
        and '"-m", "ruff"' in (ROOT / ".github" / "scripts" / "ci_checks.py").read_text(encoding="utf-8")
    )

    return {
        "当前仓库 ruff E9,F63,F7 必绿": (repo_errs == [], repo_errs),
        "临时 git 仓库仅新行 F821 报错且不误报历史未改动行": (
            len(diff_errs) == 1 and "line=5::[F821]" in diff_errs[0] and "line=2::" not in diff_errs[0],
            diff_errs,
        ),
        "requirements-dev.txt 包含 ruff 且 ci_checks 支持 python -m ruff 调用": (
            has_dev_ruff and ruff_cmd_ok,
            (has_dev_ruff, ci_checks._ruff_cmd() if hasattr(ci_checks, "_ruff_cmd") else None),
        ),
    }


def _translate_glob(pat):
    """GitHub paths-ignore 的语义：/ 分隔、* 不跨 /、** 跨、? 一个字符、[abc] 一类。

    第 54 轮加的。原来用 PurePosixPath.full_match，但那个方法在 3.13 的 PurePosixPath 上不存在，
    hasattr 永远假、退回 match（前缀锚定）→ "code/**/*.py" 匹配不上 "code/panel_app.py"，
    ci_beta_push_ok 那 14 个子条件第 5 个就挂，整条假红。
    """
    out = []
    i = 0
    while i < len(pat):
        c = pat[i]
        if c == "*":
            if pat.startswith("**/", i):
                out.append("(?:.+/)?")
                i += 3
                continue
            if pat.startswith("/**", i):
                out.append("/.+")
                i += 2
                continue
            if i + 1 < len(pat) and pat[i + 1] == "*":
                out.append(".+")
                i += 2
                continue
            out.append("[^/]*")
            i += 1
            continue
        if c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pat.find("]", i + 1)
            out.append(pat[i:j + 1] if j > 0 else re.escape(c))
            i = (j + 1) if j > 0 else i + 1
            continue
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def test_claude_gate_and_yaml() -> dict[str, tuple[bool, object]]:
    labels_data = yaml.safe_load((ROOT / ".github" / "labels.yml").read_text(encoding="utf-8"))
    has_ai_review_label = isinstance(labels_data, list) and any(
        isinstance(item, dict) and item.get("name") == "ai-review" and item.get("color") == "1d76db"
        for item in labels_data
    )

    workflow_raw = (ROOT / ".github" / "workflows" / "claude_review.yml").read_text(encoding="utf-8")
    workflow_data = yaml.safe_load(workflow_raw)
    # PyYAML parses bare `on:` as boolean True
    on_block = workflow_data.get("on", workflow_data.get(True, {}))
    pr_types = (on_block.get("pull_request_target") or {}).get("types") or []
    resolve_if = str(((workflow_data.get("jobs") or {}).get("resolve") or {}).get("if") or "")
    review_steps = ((workflow_data.get("jobs") or {}).get("review") or {}).get("steps") or []
    checkout_with = (review_steps[0].get("with") or {}) if review_steps else {}

    gate_cases = [
        ("NONE", [], "opened", None, False),
        ("FIRST_TIME_CONTRIBUTOR", [], "opened", None, False),
        ("OWNER", [], "opened", None, False),
        ("OWNER", ["ai-review"], "opened", None, False),
        ("CONTRIBUTOR", ["ai-review"], "synchronize", None, False),
        ("OWNER", ["bug"], "labeled", "bug", False),
        ("FIRST_TIME_CONTRIBUTOR", ["bug"], "labeled", "bug", False),
        ("FIRST_TIME_CONTRIBUTOR", ["ai-review"], "labeled", "ai-review", True),
        ("OWNER", ["ai-review"], "labeled", "ai-review", True),
        ("OWNER", [], "labeled", "ai-review", False),
        ("OWNER", [], "batch", None, False),
        ("OWNER", ["ai-review"], "batch", None, True),
        ("FIRST_TIME_CONTRIBUTOR", ["ai-review"], "batch", None, True),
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

# 第 54 轮：yaml.safe_load 按 YAML 1.1 把 on: 解析成布尔 True，上面那些 .get("on") or .get(True)
# 就是为这个 —— 少一处就有一条断言读不到 on 而假红（ci.yml 那个 beta push 兜底那条）。
    ci_push = ci_on.get("push") if isinstance(ci_on, dict) else None
    ci_push_branches = (ci_push or {}).get("branches") if isinstance(ci_push, dict) else None
    ci_push_ignore = (ci_push or {}).get("paths-ignore") if isinstance(ci_push, dict) else None
    ci_conc = ci_data.get("concurrency") if isinstance(ci_data, dict) else None
    conc_group = str((ci_conc or {}).get("group") or "") if isinstance(ci_conc, dict) else ""
    conc_cancel = (ci_conc or {}).get("cancel-in-progress") if isinstance(ci_conc, dict) else None
    cc_data = yaml.safe_load((ROOT / ".github" / "workflows" / "ci_comment.yml").read_text(encoding="utf-8"))
    cc_comment_if = str(((cc_data or {}).get("jobs") or {}).get("comment", {}).get("if") or "")
    def _matches_ignore(sample: str, pat: object) -> bool:
        # 第 54 轮：PurePosixPath 没有 full_match（那是 pathlib.PurePath 在 Python 3.13 才有的），
        # 原来那句 hasattr(pp, "full_match") 永远假、退回 pp.match(p) —— match 是从头锚定的前缀匹配，
        # "code/**/*.py" 对 "code/panel_app.py" 匹配不上，14 个子条件里第 5 个就挂，整条假红。
        # 用 fnmatch 的 translate 语义：* 不跨 /，** 跨。
        p = str(pat or "").strip()
        if not p or p.startswith("!"):
            return False
        if p.endswith("/"):
            return sample.startswith(p)
        regex = _translate_glob(p)
        return re.fullmatch(regex, sample) is not None

    protected_push_samples = (
        "CHANGELOG.md",
        "code/panel_app.py",
        "code/sub/mod.py",
        "server/stats/worker.js",
        "release/更新内容.txt",
        ".github/workflows/ci.yml",
    )
    ignored_protected = [
        (sample, pat)
        for sample in protected_push_samples
        for pat in (ci_push_ignore or [])
        if _matches_ignore(sample, pat)
    ]
    ci_beta_push_ok = (
        ci_push_branches == ["beta"]
        and isinstance(ci_push_ignore, list)
        and any(_matches_ignore("docs/测试SOP.md", pat) for pat in ci_push_ignore)
        and any(_matches_ignore("README.md", pat) for pat in ci_push_ignore)
        and not ignored_protected
        and _matches_ignore("code/panel_app.py", "code/**/*.py")
        and _matches_ignore("CHANGELOG.md", "**/CHANGELOG.md")
        and "github.event.pull_request.number" in conc_group
        and "github.ref" in conc_group
        and "github.run_id" in conc_group
        and isinstance(conc_cancel, str)
        and "pull_request" in conc_cancel
        and "push" in conc_cancel
        and "github.event.workflow_run.event == 'pull_request'" in cc_comment_if
    )

    return {
        "labels.yml 包含 ai-review 标签且 YAML 合法": (has_ai_review_label, labels_data),
        "claude_review.yml 合法且仅保留 ai-review 打标与手动触发及安全检出约束": (
            isinstance(workflow_data, dict)
            and pr_types == ["labeled"]
            and "github.event.action == 'labeled'" in resolve_if
            and "github.event.label.name == 'ai-review'" in resolve_if
            and "action != 'labeled'" not in resolve_if
            and "TRUSTED_ASSOCIATIONS" not in workflow_raw
            and checkout_with.get("persist-credentials") is False,
            (pr_types, resolve_if, checkout_with),
        ),
        "ci.yml 合法且不含 pull_request_target 或 secrets.": (ci_safe, (ci_on, list((ci_data or {}).get("jobs", {})))),
        "ci.yml 配置 beta push 合后兜底（保留 CHANGELOG/代码触发）、分事件 concurrency 且 ci_comment 仅响应 PR": (
            ci_beta_push_ok,
            (ci_push, ignored_protected, ci_conc, cc_comment_if),
        ),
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
    rc_docs_check = ci_checks.run_python_tests(docs_repo, base_sha, head_sha, check_only=True, base_ref="beta")
    rc_docs = ci_checks.run_python_tests(docs_repo, base_sha, head_sha, workers=2, timeout=30, base_ref="beta")
    # 1b) 目标分支为 main（发版 PR）即使纯文档 diff 也强制跑全量
    mode_main, _ = ci_checks._classify_python_test_scope(docs_repo, base_sha, head_sha, base_ref="main")

    # 1c) 跨目录依赖（server/、CHANGELOG.md、release/）保守命中 full；纯附属 CI 文件命中 ci_only 且仅跑 CI 契约测试
    scope_repo = tmp / "py_tests_scope"
    (scope_repo / "tests").mkdir(parents=True)
    (scope_repo / ".github" / "workflows").mkdir(parents=True)
    (scope_repo / "server" / "pool").mkdir(parents=True)
    (scope_repo / "release").mkdir(parents=True)
    (scope_repo / "tests" / "test_boom.py").write_text("raise AssertionError('business test should not run in ci_only')\n", encoding="utf-8")
    (scope_repo / "tests" / "test_ci_checks.py").write_text("assert 1 + 1 == 2\n", encoding="utf-8")
    (scope_repo / "tests" / "test_claude_review_redact.py").write_text("assert 2 + 2 == 4\n", encoding="utf-8")
    (scope_repo / ".github" / "workflows" / "ci_comment.yml").write_text("name: v1\n", encoding="utf-8")
    (scope_repo / "server" / "pool" / "schema.sql").write_text("-- v1\n", encoding="utf-8")
    (scope_repo / "CHANGELOG.md").write_text("# v1\n", encoding="utf-8")
    (scope_repo / "release" / "note.txt").write_text("v1\n", encoding="utf-8")
    scope_base = _init_git_repo(scope_repo)

    (scope_repo / ".github" / "workflows" / "ci_comment.yml").write_text("name: v2\n", encoding="utf-8")
    sha_ci_only = _commit_all(scope_repo, "ci comment only")
    mode_ci_only, _ = ci_checks._classify_python_test_scope(scope_repo, scope_base, sha_ci_only, base_ref="beta")
    ci_only_rep = tmp / "ci_only_report.json"
    rc_ci_only = ci_checks.run_python_tests(
        scope_repo, scope_base, sha_ci_only, workers=2, timeout=30, report_json=ci_only_rep, base_ref="beta",
    )
    ci_only_data = json.loads(ci_only_rep.read_text(encoding="utf-8")) if ci_only_rep.exists() else {}

    (scope_repo / "server" / "pool" / "schema.sql").write_text("-- v2\n", encoding="utf-8")
    sha_server = _commit_all(scope_repo, "server change")
    mode_server, _ = ci_checks._classify_python_test_scope(scope_repo, sha_ci_only, sha_server, base_ref="beta")

    (scope_repo / "CHANGELOG.md").write_text("# v2\n", encoding="utf-8")
    sha_changelog = _commit_all(scope_repo, "changelog change")
    mode_changelog, _ = ci_checks._classify_python_test_scope(scope_repo, sha_server, sha_changelog, base_ref="beta")

    (scope_repo / "release" / "note.txt").write_text("v2\n", encoding="utf-8")
    sha_release = _commit_all(scope_repo, "release change")
    mode_release, _ = ci_checks._classify_python_test_scope(scope_repo, sha_changelog, sha_release, base_ref="beta")

    scope_ok = (
        mode_main == "full"
        and mode_ci_only == "ci_only"
        and rc_ci_only == 0
        and ci_only_data.get("summary") == "仅运行 CI 契约测试：2 通过，0 失败"
        and mode_server == "full"
        and mode_changelog == "full"
        and mode_release == "full"
    )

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
        "run-python-tests 三档范围（main 强制全量、server/CHANGELOG/release 走全量、纯附属 CI 走轻量 2 组）": (
            scope_ok,
            (mode_main, mode_ci_only, rc_ci_only, ci_only_data, mode_server, mode_changelog, mode_release),
        ),
        "run-python-tests 正常测试绿、断言失败测试必红、偶发抖动串行复跑恢复": (
            rc_pass_check == 0 and rc_pass == 0 and rc_fail == 1 and rc_flake == 0,
            (rc_pass_check, rc_pass, rc_fail, rc_flake),
        ),
    }


def test_ci_comment_and_reports(tmp: Path) -> dict[str, tuple[bool, object]]:
    # 1) render_ci_comment 三态渲染（Passed / Failed / ℹ️ Info）与零多余 emoji + 反注入转义
    green_reports = [
        {"job": "python-tests", "name": "Python Unit Tests (Windows)", "status": "passed", "summary": "18 通过，8 跳过，0 失败", "duration_sec": 74.2, "details": []},
        {"job": "server-tests", "name": "Server Worker Tests (Node)", "status": "passed", "summary": "5 个服务端测试入口全部通过", "duration_sec": 8.0, "details": []},
        {"job": "repo-hygiene", "name": "Repo Hygiene & Static Checks", "status": "passed", "summary": "6 项静态与规范检查全部通过", "duration_sec": 192.4, "details": []},
    ]
    green_md = ci_checks.render_ci_comment(
        green_reports,
        head_sha="1234567890abcdef",
        commit_subject="ci: add sticky review comment",
        run_url="https://github.com/org/repo/actions/runs/42",
        repo="org/repo",
        workflow_conclusion="success",
    )
    forbidden_emojis = ("✅", "❌", "⚠️", "⏭")
    green_ok = (
        ci_checks.CI_COMMENT_MARKER in green_md
        and "## CI Review ૮₍ ˃̵ᴗ˂̵₎ა" in green_md
        and "### Passed" in green_md
        and "展开失败与告警明细" not in green_md
        and "调试信息 · 耗时与跳过说明" in green_md
        and "| 检查项 | 状态 | 摘要 | 耗时 |" in green_md
        and not any(em in green_md for em in forbidden_emojis)
        and "ℹ️" not in green_md
        and green_md.index("Server Worker Tests (Node)") < green_md.index("Repo Hygiene & Static Checks") < green_md.index("Python Unit Tests (Windows)")
    )

    bad_reports = [
        {
            "job": "python-tests",
            "name": "Python Unit Tests (Windows)",
            "status": "failed",
            "summary": "1 失败 </details><script>alert(1)</script>",
            "duration_sec": 12.5,
            "details": ["[失败] test_bad.py:\n<!-- fake -->\n</details><script>evil()</script>"],
        },
    ]
    bad_md = ci_checks.render_ci_comment(
        bad_reports,
        head_sha="abcdef1234567890",
        commit_subject="fix: test </details><!-- spoof -->\nsecond line",
        run_url="https://github.com/org/repo/actions/runs/99",
        repo="org/repo",
        workflow_conclusion="failure",
    )
    marker_count = bad_md.count(ci_checks.CI_COMMENT_MARKER)
    bad_ok = (
        "### Failed" in bad_md
        and "展开失败与告警明细" in bad_md
        and "| Python Unit Tests (Windows) | 失败 |" in bad_md
        and not any(em in bad_md for em in forbidden_emojis)
        and "ℹ️" not in bad_md
        and marker_count == 1
        and "<!-- fake -->" not in bad_md
        and "<!-- spoof -->" not in bad_md
        and "<script" not in bad_md.lower()
        and bad_md.count("</details>") == 2
    )

    info_md = ci_checks.render_ci_comment(
        [],
        head_sha="9999888877776666",
        commit_subject="chore: cancelled run",
        run_url="https://github.com/org/repo/actions/runs/100",
        repo="org/repo",
        workflow_conclusion="cancelled",
    )
    info_ok = (
        "### ℹ️ Info" in info_md
        and info_md.count("ℹ️") == 1
        and "| CI 报告 | 未知 | 未收集到子任务报告 | - |" in info_md
        and not any(em in info_md for em in forbidden_emojis)
    )

    phish_md = ci_checks.render_ci_comment(
        [
            {"job": "unknown-evil", "name": "[click](https://evil.test)", "status": "passed", "summary": "ignored"},
            {
                "job": "repo-hygiene",
                "name": "FORGED [link](https://evil.test)",
                "status": "failed",
                "summary": "![img](https://evil.test/x.png) @AugustHuangMX https://evil.test",
                "duration_sec": 3,
            },
        ],
        head_sha="deadbeef1234",
        commit_subject="fix: ping @everyone [click](https://evil.test)",
        run_url="https://github.com/org/repo/actions/runs/101",
        repo="org/repo",
        workflow_conclusion="failure",
    )
    phish_ok = (
        "unknown-evil" not in phish_md
        and "FORGED" not in phish_md
        and "| Repo Hygiene & Static Checks | 失败 |" in phish_md
        and "@AugustHuangMX" not in phish_md
        and "@everyone" not in phish_md
        and "https://evil.test" not in phish_md
        and "![img](" not in phish_md
    )

    # 2) find_sticky_comment_id 仅认 github-actions[bot] + 锚点，拒绝人类与 Claude 评论
    comments = [
        {"id": 101, "user": {"login": "octocat"}, "body": f"{ci_checks.CI_COMMENT_MARKER}\nspoofed human"},
        {"id": 102, "user": {"login": "claude[bot]"}, "body": f"{ci_checks.CI_COMMENT_MARKER}\nclaude"},
        {"id": 103, "user": {"login": "github-actions[bot]"}, "body": "unrelated bot comment"},
        {"id": 104, "user": {"login": "github-actions[bot]"}, "body": f"{ci_checks.CI_COMMENT_MARKER}\nold"},
        {"id": 105, "user": {"login": "github-actions[bot]"}, "body": f"{ci_checks.CI_COMMENT_MARKER}\nlatest"},
        {"id": 106, "user": {"login": "evil-user"}, "body": f"{ci_checks.CI_COMMENT_MARKER}\nlatest spoof"},
    ]
    sticky_id = ci_checks.find_sticky_comment_id(comments)
    sticky_none = ci_checks.find_sticky_comment_id(comments[:3])

    # 3) ci_comment.yml YAML 合法、仅触发 workflow_run、不含 secrets. 且 persist-credentials: false
    cc_raw = (ROOT / ".github" / "workflows" / "ci_comment.yml").read_text(encoding="utf-8")
    cc_data = yaml.safe_load(cc_raw)
    cc_on = cc_data.get("on", cc_data.get(True, {})) if isinstance(cc_data, dict) else {}
    cc_steps = ((cc_data.get("jobs") or {}).get("comment") or {}).get("steps") or [] if isinstance(cc_data, dict) else []
    cc_checkout_with = (cc_steps[0].get("with") or {}) if cc_steps else {}
    cc_ok = (
        isinstance(cc_data, dict)
        and list(cc_on.keys()) == ["workflow_run"]
        and "secrets." not in cc_raw
        and "pull_request_target" not in cc_raw
        and "length(" not in cc_raw
        and "--run-id" in cc_raw
        and "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333" in cc_raw
        and cc_checkout_with.get("persist-credentials") is False
    )

    fallback_jobs = [
        {
            "name": "Server Worker Tests (Node)",
            "conclusion": "success",
            "started_at": "2026-12-10T10:44:40Z",
            "completed_at": "2026-12-10T10:44:48Z",
        },
        {
            "name": "Repo Hygiene & Static Checks",
            "conclusion": "failure",
            "started_at": "2026-12-10T10:44:40Z",
            "completed_at": "2026-12-10T10:44:52Z",
        },
        {
            "name": "Unknown Evil Job",
            "conclusion": "success",
            "started_at": "2026-12-10T10:44:40Z",
            "completed_at": "2026-12-10T10:44:41Z",
        },
    ]
    fb_reports = ci_checks.reports_from_github_jobs(fallback_jobs)
    fb_md = ci_checks.render_ci_comment(
        fb_reports,
        head_sha="55853be01234",
        commit_subject="perf(account): stream backup",
        run_url="https://github.com/org/repo/actions/runs/48389513608",
        repo="org/repo",
        workflow_conclusion="failure",
    )
    fb_ok = (
        len(fb_reports) == 2
        and "### Failed" in fb_md
        and "| Server Worker Tests (Node) | 通过 | 已通过 | 8s |" in fb_md
        and "| Repo Hygiene & Static Checks | 失败 | 检查失败，详见 View run | 12s |" in fb_md
        and "Jobs API" not in fb_md
        and "Unknown Evil Job" not in fb_md
    )

    cancel_only_reports = ci_checks.reports_from_github_jobs([
        {
            "name": "Server Worker Tests (Node)",
            "conclusion": "success",
            "started_at": "2026-12-10T10:44:40Z",
            "completed_at": "2026-12-10T10:44:43Z",
        },
        {
            "name": "Python Unit Tests (Windows, No-Captures)",
            "conclusion": "cancelled",
            "started_at": "2026-12-10T10:44:40Z",
            "completed_at": "2026-12-10T10:44:58Z",
        },
    ])
    cancel_only_md = ci_checks.render_ci_comment(
        cancel_only_reports,
        head_sha="abc123456789",
        commit_subject="fix: layout",
        run_url="https://github.com/org/repo/actions/runs/500",
        repo="org/repo",
        workflow_conclusion="cancelled",
    )
    cancel_with_fail_reports = ci_checks.reports_from_github_jobs([
        {
            "name": "Repo Hygiene & Static Checks",
            "conclusion": "failure",
            "started_at": "2026-12-10T10:44:40Z",
            "completed_at": "2026-12-10T10:44:49Z",
        },
        {
            "name": "Python Unit Tests (Windows, No-Captures)",
            "conclusion": "cancelled",
            "started_at": "2026-12-10T10:44:40Z",
            "completed_at": "2026-12-10T10:44:52Z",
        },
    ])
    cancel_with_fail_md = ci_checks.render_ci_comment(
        cancel_with_fail_reports,
        head_sha="abc123456789",
        commit_subject="fix: broken",
        run_url="https://github.com/org/repo/actions/runs/501",
        repo="org/repo",
        workflow_conclusion="failure",
    )
    ci_raw_for_cancel = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    cancel_ok = (
        "### ℹ️ Info" in cancel_only_md
        and "| Python Unit Tests (Windows) | 已取消 | 运行已取消，非代码失败 | 18s |" in cancel_only_md
        and "| 未知 |" not in cancel_only_md
        and "### Failed" in cancel_with_fail_md
        and "| Repo Hygiene & Static Checks | 失败 | 检查失败，详见 View run | 9s |" in cancel_with_fail_md
        and "| Python Unit Tests (Windows) | 已取消 | 运行已取消，非代码失败 | 12s |" in cancel_with_fail_md
        and "Install CI test dependencies" in ci_raw_for_cancel
        and "mode == 'ci_only'" in ci_raw_for_cancel
        and "--base-ref" in ci_raw_for_cancel
        and 'status = "cancelled"' in ci_raw_for_cancel
    )

    pulls_sample = [
        {"number": 120, "head": {"sha": "aaaa1111"}},
        {"number": 127, "head": {"sha": "bbbb2222"}},
    ]
    pr_match_ok = (
        ci_checks.find_pr_number_by_sha(pulls_sample, "bbbb2222") == 127
        and ci_checks.find_pr_number_by_sha(pulls_sample, "cccc3333") is None
        and ci_checks.find_pr_number_by_sha(pulls_sample, "") is None
    )

    # 4) run_python_tests(..., report_json=...) 产出合法 JSON 报告
    rep_dir = tmp / "py_report_repo"
    (rep_dir / "tests").mkdir(parents=True)
    (rep_dir / "tests" / "test_ok.py").write_text("assert 2 + 2 == 4\n", encoding="utf-8")
    (rep_dir / "tests" / "test_fail.py").write_text("assert False, 'boom'\n", encoding="utf-8")
    rep_path = tmp / "out" / "ci-report-python.json"
    rc_rep = ci_checks.run_python_tests(rep_dir, workers=2, timeout=30, report_json=rep_path)
    rep_data = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.exists() else {}
    rep_ok = (
        rc_rep == 1
        and rep_data.get("job") == "python-tests"
        and rep_data.get("status") == "failed"
        and isinstance(rep_data.get("duration_sec"), (int, float))
        and isinstance(rep_data.get("details"), list)
        and len(rep_data["details"]) == 1
        and "test_fail.py" in rep_data["details"][0]
    )

    return {
        "render_ci_comment 三态（Passed/Failed/ℹ️ Info）、零多余 emoji 与反注入转义符合预期": (
            green_ok and bad_ok and info_ok and phish_ok,
            (green_ok, bad_ok, info_ok, phish_ok),
        ),
        "find_sticky_comment_id 仅匹配 github-actions[bot] 最新锚点评论": (
            sticky_id == 105 and sticky_none is None,
            (sticky_id, sticky_none),
        ),
        "ci_comment.yml 合法、仅触发 workflow_run、不含 length()、零 secrets 且 persist-credentials: false": (
            cc_ok,
            (cc_on, cc_checkout_with),
        ),
        "find_pr_number_by_sha 精确匹配 head.sha 兜底 Fork PR": (
            pr_match_ok,
            (ci_checks.find_pr_number_by_sha(pulls_sample, "bbbb2222"),),
        ),
        "run_python_tests --report-json 产出合法 JSON 报告": (rep_ok, (rc_rep, rep_data)),
        "reports_from_github_jobs 在无产物时按白名单兜底渲染真实 job 状态与耗时": (fb_ok, (fb_reports, fb_md)),
        "cancelled 状态统一展示 ℹ️ Info 与已取消，同批存在失败时优先显示 Failed": (cancel_ok, (cancel_only_md, cancel_with_fail_md)),
    }


def test_dev_deps_precommit_and_ci_timeouts(tmp: Path) -> dict[str, tuple[bool, object]]:
    # 1) requirements-dev.txt 必须对齐 pyyaml / ruff / pre-commit
    dev_req_lines = [
        line.strip().lower()
        for line in (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    has_pyyaml = any(line.startswith("pyyaml>=6,<7") for line in dev_req_lines)
    has_ruff = any(line.startswith("ruff") for line in dev_req_lines)
    has_pre_commit = any(line.startswith("pre-commit") for line in dev_req_lines)
    dev_deps_ok = has_pyyaml and has_ruff and has_pre_commit

    # 2) .pre-commit-config.yaml 语法合法且包含 ruff 与本地 ci_checks.py 架构门禁钩子
    precommit_path = ROOT / ".pre-commit-config.yaml"
    precommit_data = (
        yaml.safe_load(precommit_path.read_text(encoding="utf-8"))
        if precommit_path.is_file()
        else None
    )
    repos = precommit_data.get("repos") if isinstance(precommit_data, dict) else None
    all_hooks = [
        (repo.get("repo"), hook)
        for repo in (repos or [])
        if isinstance(repo, dict)
        for hook in (repo.get("hooks") or [])
        if isinstance(hook, dict)
    ]
    ruff_hooks = [
        hook for _, hook in all_hooks
        if "ruff" in str(hook.get("id") or "").lower()
    ]
    ruff_hook_ok = bool(ruff_hooks) and all(
        "--fix" not in str(h.get("entry") or "")
        and "--fix" not in " ".join(str(a) for a in (h.get("args") or []))
        for h in ruff_hooks
    )
    local_hooks = [
        hook
        for repo_url, hook in all_hooks
        if repo_url == "local"
    ]
    local_entries = [str(hook.get("entry") or "") for hook in local_hooks]
    required_subcmds = ("code-no-tests", "tester-isolation", "supply-chain")
    local_hooks_ok = all(
        any(
            ".github/scripts/ci_checks.py" in str(hook.get("entry") or "")
            and cmd in str(hook.get("entry") or "")
            and hook.get("pass_filenames") is False
            and not hook.get("types")
            for hook in local_hooks
        )
        for cmd in required_subcmds
    )
    precommit_ok = isinstance(precommit_data, dict) and isinstance(repos, list) and ruff_hook_ok and local_hooks_ok

    # 3) ci.yml 所有作业均声明正整数 timeout-minutes
    ci_raw = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ci_data = yaml.safe_load(ci_raw)
    jobs = ci_data.get("jobs") if isinstance(ci_data, dict) else {}
    job_timeouts = {
        job_id: job_cfg.get("timeout-minutes") if isinstance(job_cfg, dict) else None
        for job_id, job_cfg in (jobs or {}).items()
    }
    timeouts_ok = (
        {"server-tests", "repo-hygiene", "python-tests"}.issubset(job_timeouts.keys())
        and all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in job_timeouts.values())
    )

    # 4) server-tests 全量执行所有服务端测试入口并在 ci-report-server.json 汇总全部失败项
    server_steps = ((jobs or {}).get("server-tests") or {}).get("steps") or []
    server_run_script = ""
    for step in server_steps:
        if isinstance(step, dict) and step.get("id") == "tests":
            server_run_script = str(step.get("run") or "")
            break
    no_fail_fast = "sys.exit(proc.returncode)" not in server_run_script
    m_py = re.search(r"python3\s+-\s+<<'PY'\s*\n(.*?)\n\s*PY\s*$", server_run_script, re.DOTALL)
    sim_ok = False
    sim_detail: object = "missing inline python script"
    if m_py and no_fail_fast:
        py_code = textwrap.dedent(m_py.group(1))
        if shutil.which("node"):
            sim_dir = tmp / "server_tests_multi_fail"
            for rel_path, content in (
                ("server/account/test.mjs", "console.error('account fail detail'); process.exit(2);\n"),
                ("server/community/test.mjs", "console.log('community ok');\n"),
                ("server/pool/test.mjs", "console.error('pool fail detail'); process.exit(3);\n"),
                ("server/team/test.mjs", "console.log('team ok');\n"),
            ):
                target = sim_dir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-c", py_code],
                cwd=sim_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            report_path = sim_dir / "ci-report-server.json"
            report_data = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
            details = report_data.get("details") if isinstance(report_data, dict) else []
            sim_ok = (
                proc.returncode != 0
                and report_data.get("status") == "failed"
                and isinstance(details, list)
                and len(details) == 2
                and any("server/account/test.mjs" in d and "account fail detail" in d for d in details)
                and any("server/pool/test.mjs" in d and "pool fail detail" in d for d in details)
            )
            sim_detail = (proc.returncode, report_data)
        else:
            sim_ok = True
            sim_detail = "node unavailable, verified static non-fail-fast contract"

    return {
        "requirements-dev.txt 对齐声明 pyyaml、ruff 与 pre-commit": (
            dev_deps_ok,
            (has_pyyaml, has_ruff, has_pre_commit, dev_req_lines),
        ),
        ".pre-commit-config.yaml 合法且配置 ruff 与 ci_checks.py 本地门禁钩子": (
            precommit_ok,
            (precommit_path.is_file(), ruff_hook_ok, local_hooks_ok, local_entries),
        ),
        "ci.yml 全部作业均声明有效 timeout-minutes": (
            timeouts_ok,
            job_timeouts,
        ),
        "ci.yml server-tests 全量执行并在 ci-report-server.json 汇总全部失败套件": (
            no_fail_fast and sim_ok,
            (no_fail_fast, sim_detail),
        ),
    }


def test_run_all_contract(tmp: Path) -> dict[str, tuple[bool, object]]:
    import contextlib
    import importlib.util
    import io

    # 直接加载真实 tests/run_all.py 顶层仅依赖标准库 可在 ci_only 无 cv2 环境下直测契约
    run_all_path = ROOT / "tests" / "run_all.py"
    spec = importlib.util.spec_from_file_location("_evo_run_all_under_test", run_all_path)
    assert spec is not None and spec.loader is not None
    run_all_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_all_mod)

    # 真实 result_to_exit_code 按类型严格映射 0 通过 3 跳过 其余非 0 失败并兼容 bool 与 None
    has_mapper = callable(getattr(run_all_mod, "result_to_exit_code", None))
    mapper_cases = [
        (0, 0),
        (1, 1),
        (3, 3),
        (2, 1),
        (-1, 1),
        (256, 1),
        (True, 0),
        (False, 1),
        (None, 3),
        ("ok", 1),
        ([1], 1),
    ]
    err_buf = io.StringIO()
    with contextlib.redirect_stderr(err_buf):
        mapper_results = (
            [(val, run_all_mod.result_to_exit_code(val), exp) for val, exp in mapper_cases]
            if has_mapper
            else []
        )
    mapper_err = err_buf.getvalue()
    mapper_ok = (
        has_mapper
        and all(actual == exp for _, actual, exp in mapper_results)
        and "str" in mapper_err
        and "list" in mapper_err
    )

    run_all_tree = ast.parse(run_all_path.read_text(encoding="utf-8-sig"), filename=str(run_all_path))
    run_one_fn = next(
        (n for n in run_all_tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_one"),
        None,
    )
    run_one_wired = run_one_fn is not None and any(
        isinstance(n, ast.Return)
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Name)
        and n.value.func.id == "result_to_exit_code"
        for n in ast.walk(run_one_fn)
    )

    # 轻量 run_all 桩复用真实 result_to_exit_code 避免在 ci_only 无 cv2 环境下触发重依赖
    stub_run_all = (
        "import importlib, importlib.util, sys\n"
        f"_spec = importlib.util.spec_from_file_location('_real_run_all', {str(run_all_path)!r})\n"
        "_mod = importlib.util.module_from_spec(_spec)\n"
        "_spec.loader.exec_module(_mod)\n"
        "if len(sys.argv) >= 3 and sys.argv[1] == '--one':\n"
        "    ok = importlib.import_module(sys.argv[2]).main()\n"
        "    raise SystemExit(_mod.result_to_exit_code(ok))\n"
        "raise SystemExit(2)\n"
    )

    # 1) main() 返回 None 计入跳过而非通过 且排除聚合入口 test_packs.py
    skip_repo = tmp / "py_run_all_skip"
    (skip_repo / "tests").mkdir(parents=True)
    (skip_repo / "tests" / "run_all.py").write_text(stub_run_all, encoding="utf-8")
    (skip_repo / "tests" / "test_skip_none.py").write_text(
        "def main():\n"
        "    return None\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(0)\n",
        encoding="utf-8",
    )
    (skip_repo / "tests" / "test_packs.py").write_text(
        "def main():\n"
        "    raise AssertionError('test_packs should be excluded in full mode')\n",
        encoding="utf-8",
    )
    skip_rep = tmp / "run_all_skip_report.json"
    rc_skip = ci_checks.run_python_tests(skip_repo, workers=2, timeout=30, report_json=skip_rep)
    skip_data = json.loads(skip_rep.read_text(encoding="utf-8")) if skip_rep.exists() else {}
    skip_summary = str(skip_data.get("summary") or "")
    skip_none_ok = (
        rc_skip == 0
        and skip_data.get("status") == "passed"
        and skip_summary == "0 通过，1 跳过，0 失败"
    )

    # 整数退出码 0 通过 3 跳过 1 失败并兼容 bool
    int_pass_repo = tmp / "py_run_all_int_pass"
    (int_pass_repo / "tests").mkdir(parents=True)
    (int_pass_repo / "tests" / "run_all.py").write_text(stub_run_all, encoding="utf-8")
    (int_pass_repo / "tests" / "test_int_zero.py").write_text(
        "def main():\n"
        "    return 0\n",
        encoding="utf-8",
    )
    (int_pass_repo / "tests" / "test_int_skip.py").write_text(
        "def main():\n"
        "    return 3\n",
        encoding="utf-8",
    )
    (int_pass_repo / "tests" / "test_bool_true.py").write_text(
        "def main():\n"
        "    return True\n",
        encoding="utf-8",
    )
    int_pass_rep = tmp / "run_all_int_pass_report.json"
    rc_int_pass = ci_checks.run_python_tests(int_pass_repo, workers=2, timeout=30, report_json=int_pass_rep)
    int_pass_data = json.loads(int_pass_rep.read_text(encoding="utf-8")) if int_pass_rep.exists() else {}
    int_pass_ok = (
        rc_int_pass == 0
        and int_pass_data.get("status") == "passed"
        and int_pass_data.get("summary") == "2 通过，1 跳过，0 失败"
    )

    int_fail_repo = tmp / "py_run_all_int_fail"
    (int_fail_repo / "tests").mkdir(parents=True)
    (int_fail_repo / "tests" / "run_all.py").write_text(stub_run_all, encoding="utf-8")
    (int_fail_repo / "tests" / "test_int_one.py").write_text(
        "def main():\n"
        "    return 1\n",
        encoding="utf-8",
    )
    int_fail_rep = tmp / "run_all_int_fail_report.json"
    rc_int_fail = ci_checks.run_python_tests(int_fail_repo, workers=1, timeout=30, report_json=int_fail_rep)
    int_fail_data = json.loads(int_fail_rep.read_text(encoding="utf-8")) if int_fail_rep.exists() else {}
    int_fail_ok = (
        rc_int_fail == 1
        and int_fail_data.get("status") == "failed"
        and any("test_int_one.py" in item for item in (int_fail_data.get("details") or []))
    )

    # 2) 缺少顶层 main() 的测试在 run_all --one 契约下必须失败
    no_main_repo = tmp / "py_run_all_no_main"
    (no_main_repo / "tests").mkdir(parents=True)
    (no_main_repo / "tests" / "run_all.py").write_text(stub_run_all, encoding="utf-8")
    (no_main_repo / "tests" / "test_no_main.py").write_text(
        "if __name__ == '__main__':\n"
        "    raise SystemExit(0)\n",
        encoding="utf-8",
    )
    no_main_rep = tmp / "run_all_no_main_report.json"
    rc_no_main = ci_checks.run_python_tests(no_main_repo, workers=2, timeout=30, report_json=no_main_rep)
    no_main_data = json.loads(no_main_rep.read_text(encoding="utf-8")) if no_main_rep.exists() else {}
    no_main_ok = (
        rc_no_main == 1
        and no_main_data.get("status") == "failed"
        and any("test_no_main.py" in item for item in (no_main_data.get("details") or []))
    )

    # 3) 无 run_all.py 轻量模式下仍识别 SKIP_CODE = 3 退出码为跳过
    lite_repo = tmp / "py_lite_skip"
    (lite_repo / "tests").mkdir(parents=True)
    (lite_repo / "tests" / "test_exit_skip.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
    lite_rep = tmp / "lite_skip_report.json"
    rc_lite = ci_checks.run_python_tests(lite_repo, workers=2, timeout=30, report_json=lite_rep)
    lite_data = json.loads(lite_rep.read_text(encoding="utf-8")) if lite_rep.exists() else {}
    lite_skip_ok = rc_lite == 0 and lite_data.get("summary") == "0 通过，1 跳过，0 失败"

    # 4) 当前仓库全部 tests/test_*.py 均须具备顶层 def main() 入口
    missing_main: list[str] = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        has_main = any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "main"
            for node in tree.body
        )
        if not has_main:
            missing_main.append(path.name)

    return {
        "run_all.result_to_exit_code 按类型区分 int 退出码与 bool/None 且 run_one 已接入": (
            mapper_ok and run_one_wired,
            (mapper_results, run_one_wired),
        ),
        "run-python-tests 经 run_all --one 将 main() 返回 None 计为跳过且排除 test_packs.py": (
            skip_none_ok,
            (rc_skip, skip_data),
        ),
        "run-python-tests 经 run_all --one 将整数 0 判通过、3 判跳过、1 判失败并兼容 bool": (
            int_pass_ok and int_fail_ok,
            (rc_int_pass, int_pass_data, rc_int_fail, int_fail_data),
        ),
        "run-python-tests 经 run_all --one 拦截缺少顶层 main() 的测试": (
            no_main_ok,
            (rc_no_main, no_main_data),
        ),
        "run-python-tests 轻量无 run_all.py 模式仍识别退出码 3 为跳过": (
            lite_skip_ok,
            (rc_lite, lite_data),
        ),
        "当前仓库全部 tests/test_*.py 均具备顶层 main() 入口": (
            missing_main == [],
            missing_main,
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
        checks.update(test_run_all_contract(tmp))
        checks.update(test_ci_comment_and_reports(tmp))
        checks.update(test_dev_deps_precommit_and_ci_timeouts(tmp))

    all_ok = True
    for name, (ok, detail) in checks.items():
        print(f"  {'✅' if ok else '❌'} {name}")
        if not ok:
            all_ok = False
            print(f"     detail={detail!r}")
    return all_ok


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
