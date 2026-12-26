#!/usr/bin/env python
"""第十四把尺子：`aria-label` 覆盖对账（模板 ↔ 壳）——第 204 轮。

模板里 186 个 `aria-label="…"`，壳里的对应物是 `setAccessibleName`（控件级读屏名）
或者 f-string 拼出来的同名句子。指纹 = jinja `{{…}}` 替成 `X`、strip、前 8 字。

三档：
- **hit**：指纹（前 8 字）原样出现在 `code/` 语料里——壳有同名读屏名或同一句话；
- **KNOWN_OK**：登记在案（动态族永远命不中——壳拿 f-string 拼同一句话，
  指纹对不上；JS 拼串、占位符、还没画的那几块也在这）；
- **suspect**：两边都没有——壳缺，或者模板改了字（exit 1）。

⚠ 跟第十三把（qt_titles）同一个脾气：**键是 8 字指纹不是全文**——写登记的时候
按 `fingerprint()` 算完再抄，差一个字就是幽灵条目。

跑法：`python tools/qt_aria.py`（仓库根）；`--templates` / `--code` 换目录。
"""

from __future__ import annotations

import pathlib
import re
import sys

_JINJA = re.compile(r"\{\{[^}]+\}\}")
_ARIA = re.compile(r'\baria-label="([^"]{2,100})"')


KNOWN_OK = {
    "X X 局的段位": "对局段——f-string（ranges/count）",
    "X · X，用浏": "数据伙伴链接——f-string（name/author）",
    "X 属于哪个游戏": "账号归属——f-string「{name} 属于哪个游戏账号」；账号归属（pending 行）——同上",
    "X 的录像": "标题——f-string「{title} 的录像」",
    "XX{% if ": "周榜行——f-string（label/games 条件串）",
    "XX，共 X 局": "KD 曲线名——f-string（传奇名）",
    "X的 15 个数": "赛季 15 项——f-string「{title}的 15 个数」",
    "X第 X 号对局": "队友展开——qt_matches :506 table.setAccessibleName + 第 207 轮 MatchModel.AccessibleTextRole「展开第 N 号对局的队友」",
    "X进度": "赛季进度——f-string「{s.name}进度」",
    "X（X），用浏览": "贡献者链接——f-string（dev.name/role）",
    "X，X X，X ": "赛事行——f-string（队名/星期/局数）",
    "X，X，X": "整卡提示——委托 card_tip() tooltip + 第 207 轮 RecordingModel.AccessibleTextRole/DescriptionRole",
    "X，X，从前 X": "事件跳转——f-string（label/clock/lead）",
    "X：X（在浏览器": "推广卡链接——f-string 拼 sponsor/domain",
    "X：X，在浏览器": "推广卡链接（侧栏那档）——同上",
    "X：事件前录几秒": "事件前录几秒——f-string「{e.name}：…」",
    "X：事件后录几秒": "事件后录几秒——同上",
    "六维图：你和X玩": "六维图说明——f-string（compare 玩家名）",
    "关掉这条X（X）": "推广卡关闭——f-string + promo_data.close",
    "关注 X": "关注按钮——f-string「关注 {name}」拼的",
    "关注了、不开直播": "关注列表区（壳关注页）",
    "关注我、官方合作": "侧栏小程序卡（壳 overview 推荐位）",
    "取消选择第 ' ": "JS 字符串拼 aria（取消选择第 N 段）",
    "在深色、中间色和": "准星预览说明（壳工具页长描述）",
    "屏幕宽度": "自选分辨率宽——壳设置页自绘输入框",
    "屏幕高度": "自选分辨率高——同上",
    "录像操作：X，X": "录像操作——card_tip 走 AccessibleDescriptionRole（第 207 轮）+ 委托「…」热区",
    "待适配页面": "校准提示区（壳校准页还没画那一块）",
    "待重新校准区域": "校准提示区（壳校准页还没画那一块）",
    "搜索主播": "主播搜索框（壳占位符）",
    "搜索反馈": "反馈搜索框（壳占位符）",
    "搬数据的进度": "搬数据进度——壳在迁移对话框里报",
    "收支明细": "收支明细区（壳财务块）",
    "收藏录像：X，X": "收藏星——第 207 轮 RecordingModel.AccessibleTextRole 整卡 + 委托星热区",
    "收藏第 X 号对": "收藏——第 207 轮 MatchModel.AccessibleTextRole（星在徽章格，editorEvent 收点击）",
    "收起右边的X": "收起侧栏——f-string「收起右边的{side_name}」",
    "校准画布": "CalibCanvas 自己那句「校准用原始截图」（CAL_IMAGE_ARIA）",
    "消息X": "铃铛未读数——f-string「消息{n}条没读」",
    "看名单和直播：X": "赛事行——f-string（队名/日期/时间）",
    "看第 X 号对局": "看录像——_tooltip REC_TIP + 第 207 轮 MatchModel.AccessibleTextRole「看第 N 号对局的录像」",
    "移出 X": "移出队员——f-string「移出 {name}」",
    "第 ' + n ": "merge chip 调序——MERGE_UP/DOWN_ARIA 常量 {count} 格式（qt_clips :242-244）",
    "第 X 名 X，": "贡献者链接——f-string（第 N 名/merged）；贡献者链接（另一档）——同上",
    "账户：XX": "账户 chip——f-string（chip_name/current_name）",
    "超过 X% 的玩": "百分位——f-string「超过 {beat}%」",
    "这局没有成绩": "空成绩格（壳画「—」）",
    "这局的事件（点了": "事件列表头——f-string",
    "选一场训练赛": "训练赛列表区（壳 scrims 页）",
    "选中第 ' + ": "JS 字符串拼 aria（选中第 N 段）",
    "选择 X 加入多": "加入多视角——f-string「选择 {name}」",
}

def fingerprint(text: str) -> str:
    """jinja 替 X → strip → 前 8 字。短于 8 字就整串。"""
    return _JINJA.sub("X", text).strip()[:8]


def scan_templates(templates_dir: pathlib.Path):
    """[(文件, 行, 原文, 指纹)] —— 一个 aria-label 一条。"""
    out = []
    for path in sorted(templates_dir.glob("*.html")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in _ARIA.finditer(line):
                raw = m.group(1)
                out.append((path.name, lineno, raw, fingerprint(raw)))
    return out


def _corpus(code_dir: pathlib.Path) -> str:
    """`code/*.py` 全拼一份（跟 qt_titles 一个口径）。"""
    parts = []
    for path in sorted(code_dir.glob("*.py")):
        parts.append(path.read_text(encoding="utf-8", errors="replace"))
    return "".join(parts)


def audit(templates_dir: pathlib.Path, code_dir: pathlib.Path):
    """→ (hits, known, suspects, stale)。suspects 空 = 壳齐了；stale 空 = 登记没有幽灵。"""
    corpus = _corpus(code_dir)
    hits, known, suspects = [], [], []
    referenced = set()
    for name, lineno, raw, key in scan_templates(templates_dir):
        if key and key in corpus:
            hits.append((name, lineno, raw))
            continue
        referenced.add(key)
        if key in KNOWN_OK:
            known.append((name, lineno, raw))
        else:
            suspects.append((name, lineno, raw))
    stale = sorted(set(KNOWN_OK) - referenced)
    return hits, known, suspects, stale


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    templates = pathlib.Path("panel/templates")
    code = pathlib.Path("code")
    if "--templates" in argv:
        templates = pathlib.Path(argv[argv.index("--templates") + 1])
    if "--code" in argv:
        code = pathlib.Path(argv[argv.index("--code") + 1])
    hits, known, suspects, stale = audit(templates, code)
    print(f"aria-label 对账：命中 {len(hits)} · 登记 {len(known)} · 嫌疑 {len(suspects)}")
    for name, lineno, raw in suspects:
        print(f"  嫌疑 {name}:{lineno}  {raw[:60]}")
    for key in stale:
        print(f"  幽灵登记 {key!r}（模板里没有引用了）")
    ok = not suspects and not stale
    print("全齐 ✅" if ok else "有缺口 ❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
