"""接线体检：`clicked.connect(self.X)` 那一族，X 的必填参数接不接得住。

第 148 轮（PR #297 评审）栽过两笔：`apply_btn.clicked.connect(self.apply_to_game)`
——`apply_to_game(self, requested=…)` 有必填参数，`clicked` 一按传进来
`checked=False`，`requested` 收到的是 False 而不是「没传」；`lock_button` 那笔同款。
两笔都是运行时才炸（TypeError），测试里没点到那条线就一直绿着。

这个工具静态扫 `code/qt_*.py`：凡是 `.clicked / .triggered / .toggled / .pressed /
.activated / .currentChanged / .textChanged / .valueChanged / .editFinished`
后面 `.connect(self.X)`，而 X 在同一个类里、有**不带默认值**的位置参数——列出来。

⚠ 有已知假阳性，看的时候自己分辨：
  - 自定义信号同名撞车——`StreamerCard.clicked = Signal(str)` 不是 QPushButton 那个
    `clicked(bool)`，参数个数按信号定义走（qt_esports / qt_seasons / qt_settings
    那几笔 `set_switch(key, on)` ← `toggled = Signal(str, bool)` 都是这类）；
  - 信号本来就传一个参数的（`toggled(bool)` → `def _toggled(self, on)`）——
    必填 1 个、信号给 1 个，对得上。
真正要抓的是**必填 ≥ 2 而信号只给 ≤ 1**、或者**信号给 bool 而方法要的是别的**
（`apply_to_game(requested)` 那种）。工具只列嫌疑，拍板靠人。

用法：`python tools/qt_wiring_scan.py`（仓库根目录跑；不碰设备、不起 Qt）。
"""
from __future__ import annotations

import argparse
import ast
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import code_path  # noqa: F401  先把 code/ 加进搜索路径

#: 这些信号名后面接 `self.X` 才看（Qt 内置里带参数的几个 + 项目里常用的自定义名）
SIGNALS = {"clicked", "triggered", "toggled", "pressed", "activated",
           "currentChanged", "textChanged", "valueChanged", "editFinished"}


def scan(code_dir: pathlib.Path) -> list[str]:
    hits: list[str] = []
    for path in sorted(code_dir.glob("qt_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            #: 这个类的方法签名：(方法名) -> (必填参数名列表, 有没有 *args)
            sigs = {}
            for item in cls.body:
                if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                args = item.args.args
                ndef = len(item.args.defaults)
                positional = args[1:] if args and args[0].arg == "self" else args
                required = [a.arg for a in positional[:len(positional) - ndef]] if ndef \
                    else [a.arg for a in positional]
                sigs[item.name] = (required, bool(item.args.vararg))
            for node in ast.walk(cls):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if not (isinstance(f, ast.Attribute) and f.attr == "connect"):
                    continue
                inner = f.value  # 信号那一截
                if not (isinstance(inner, ast.Attribute) and inner.attr in SIGNALS):
                    continue
                arg = node.args[0] if node.args else None
                if not (isinstance(arg, ast.Attribute) and isinstance(arg.value, ast.Name)
                        and arg.value.id == "self"):
                    continue
                if arg.attr not in sigs:
                    continue  # 别处的方法 / lambda / 偏函数
                required, vararg = sigs[arg.attr]
                if required and not vararg:
                    hits.append(f"{path.name}:{node.lineno}  {cls.name}.{arg.attr}"
                                f"  ← .{inner.attr}  必填 {required}")
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(description="壳里 clicked/toggled 接线体检")
    parser.add_argument("--code", default="code", help="code/ 目录（默认仓库根目录下那个）")
    args = parser.parse_args()
    hits = scan(pathlib.Path(args.code))
    for line in hits:
        print(line)
    print(f"-- {len(hits)} 处嫌疑（假阳性见文件头说明：自定义信号 / 单参数对得上）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())