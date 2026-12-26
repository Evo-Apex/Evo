"""第十三把尺子：模板 `title=` ↔ 壳 `setToolTip` 覆盖表（第 202 轮）。

规矩跟第十二把（qt_qss）一样：尺子自带测试、挂 run_all。

## 这个面对什么账

`panel/templates/` 里每条 `title="…"` 都是网页那边的悬停提示；壳里对应的
等价物是 `setToolTip`（或委托的 `_tooltip`、paintEvent 手动 QToolTip）。
壳的规矩是**照抄模板文案**——所以拿 title 的头 8 个字（jinja 占位换成
`X` 之后）当指纹，去 `code/` 全语料里找：

- 找到 → 接上了（hit）
- 找不到、但登记在 `KNOWN_OK` → 人工判过的等价实现（f-string 拼接、
  聚合浮字、别的文案顶替……理由写在表里）
- 都没有 → **嫌疑**（suspect），尺子退出码 1

第 202 轮首跑：90 条 title、72 条指纹直命中、18 条嫌疑逐条判完全部
有着落（2 条第 201 轮刚接上、16 条进 KNOWN_OK）——这一面收编。

⚠ 指纹的坑（第 201 轮踩过）：
- jinja `{{ … }}` 里有空格的（`{{ b.map }}`）换完是 `X X` 这种怪串，
  照样能当键用
- 同一段文案在模板里出现两次（recordings_watch :110/:122 同款）只算一条
  指纹，KNOWN_OK 认一次就够
- KNOWN_OK 的键是**指纹**不是全文——全文带 jinja 尾巴，每行都不一样
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

#: 人工判过的 16 条等价实现（第 202 轮逐条判的）。
#: 键 = 指纹（jinja 换 X 后的头 8 字），值 = 壳里的等价物 + 理由。
KNOWN_OK: dict[str, str] = {
    "ID X": 'qt_detail.py:122 队友行名字 tooltip `f"ID {player_id}"`'
    '（matches.html:150-151 的 mate-row 和 _stats_mates.html:64 同一族）',
    "删除对局": "删除确认走 del_btn.setToolTip(delete_confirm(...))——壳用问句当浮字，"
    "模板那边是 data-evo-confirm-title 弹框标题",
    "收起右边的X": "qt_esports_watch / qt_watch f-string 拼接「收起右边的{side_name}」",
    "用浏览器打开 E": "esports_watch.html:131 brand link——壳的 watch 页没有这枚装饰链接",
    "这 X 秒没录到": "EventLane.gap_text（第 201 轮接的）——paintEvent 画的段，"
    "mouseMove 反查 + QToolTip.showText 手动出",
    "和这名队友一起打": "qt_stats.py:1288 表下 note「*一起打满 %d 局排位才画线；"
    "鼠标停在名字上看到 ID」顶了列头 title 的内容",
    "X X": "_maps.html:84 轮换 li——壳是 MapsSlot 单卡设计（当前那张 + 倒计时），"
    "不是逐项列表",
    "X：X（X）": "_predator.html:60 逐柱 title——壳 qt_overview 猎杀条**整根**一个聚合 "
    "setToolTip（「最近每天猎杀线的变化：…」），信息全在、聚合是 Qt 侧有意为之",
    "X：你 X · ": "RadarLabel.set_axis tooltip（qt_overview:1351）——"
    "「{full_label}：你 {you} · 平均 {avg} · 前 5% {top}」逐字照抄",
    "X 开始": "qt_scrims.py:154 game_head_title——「{time} 开始」没时间的列不给浮字，"
    "同款",
    "当前读取的是 X": "qt_side demo 档标签「当前读取的是 {db_name}，不是正式数据库」"
    "——f-string 拼接",
    "X · X": "settings.html:796 官方合作行 title 是**行内可见文字**的重复"
    "（「APEX DATA TOOLBOX · 薄荷佬」本来就画在行上）——浮字冗余，不算缺",
    "删除历史赛季": "删除确认句搬进 qt_seasons（:111 onsubmit confirm 那句 + SEASON_HELP）"
    "——和「删除对局」同族：模板是弹框标题、壳用问句浮字",
    "从 X 算起（按": "壳走 panel_ranges.range_titles（:65）——「第 N 赛季：MM/DD 起，到 …」"
    "换一套文案、同一个信息（从开赛那天算起）",
}

_TITLE_RE = re.compile(r'\btitle="([^"]{2,120})"')
_JINJA_RE = re.compile(r"\{\{[^}]+\}\}")


def fingerprint(text):
    """jinja 占位换 X、去首尾空格、头 8 字。同一族的 title 撞同一个键。"""
    stripped = _JINJA_RE.sub("X", text).strip()
    return stripped[:8] if len(stripped) >= 8 else stripped


def scan_templates(templates_dir):
    """[(file, line_no, title_text, fingerprint)]——注释里的 title= 不算
    （模板没有 HTML 注释块装 title，简单起见不剥注释）。"""
    root = Path(templates_dir)
    out = []
    for path in sorted(root.glob("*.html")):
        for line_no, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for match in _TITLE_RE.finditer(line):
                text = match.group(1)
                out.append((path.name, line_no, text, fingerprint(text)))
    return out


def code_corpus(code_dir):
    root = Path(code_dir)
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(root.glob("*.py")))


def audit(templates_dir, code_dir):
    """(hits, known, suspects)——suspects 是 [(file, line, text, fp, 理由提示)]。"""
    corpus = code_corpus(code_dir)
    hits, known, suspects = [], [], []
    seen_known = set()
    for name, line_no, text, fp in scan_templates(templates_dir):
        if fp and fp in corpus:
            hits.append((name, line_no, text))
        elif fp in KNOWN_OK:
            known.append((name, line_no, text, KNOWN_OK[fp]))
            seen_known.add(fp)
        else:
            suspects.append((name, line_no, text, fp))
    stale = sorted(set(KNOWN_OK) - seen_known)   # 表里登记了、模板里已经没了
    return hits, known, suspects, stale


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    repo = Path(argv[0]) if argv else Path(__file__).resolve().parent.parent
    hits, known, suspects, stale = audit(
        repo / "panel" / "templates", repo / "code")
    print(f"模板 title= 共 {len(hits) + len(known) + len(suspects)} 条："
          f"指纹直命中 {len(hits)}、登记等价 {len(known)}、嫌疑 {len(suspects)}")
    if suspects:
        print("\n嫌疑（模板有 title、code/ 里没同款、也没登记）：")
        for name, line_no, text, fp in suspects:
            print(f"  {name}:{line_no}  {text[:50]!r}  指纹 {fp!r}")
    if stale:
        print("\n登记了但模板里已经没了（可以清掉）：")
        for fp in stale:
            print(f"  {fp!r}")
    if suspects:
        return 1
    print("\n零嫌疑 ✅（新加 title= 的模板记得在壳里接上，接不上就登记进 KNOWN_OK）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())