"""测试员 11-04 用测试工具截的第 31 赛季画面：16:9（两位，2560×1440）和 4:3（一位，游戏 1920×1440 压到 1920×1080，手柄）。

截图从 bugs_test/ 里的诊断包解出来，放在 captures/testers/20261104_16x9_a、_16x9_b、_4x3（不在仓库里：有别的玩家的名字；
找不到就跳过）。frames 里的是缩到 1920 宽的 JPG，名字带 full_ 的是原尺寸（每分钟一张，更接近 Evo 实时读的原图）。
- 新地图"电力区域"（E-District）：开局横幅认得出
- 4:3 大厅的段内分数：原尺寸截图上"436/750 RP"会读成"436/750.RP""6817750 RP"（斜杠读错），照样读得出
- 对局中队友的名字：第 31 赛季起是逐字出来的动画，认出传奇 2 秒以后才裁；和总结页一个是另一个的开头时算同一个人、
  记长的（诊断包里没有动画中途的截图，把名字后半截涂掉来模拟）
- 自己的名字：总结页卡片上被游戏截短（"…dkaldad"），大厅读到完整的以后改记完整的
- 16:9 经验值页的段位常常没读到（原因还没查到）：日志里写出那两行读成了什么

运行：python tests/test_testers_1104.py
"""

import glob
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np

from fake_game import SHOTS, load, report  # 要在项目代码之前导入

import layout
import ranks
from hud import Hud
from in_match import MATE_NAME_DELAY, MATE_NAME_STEP, InMatchWatcher
from layout import Mapping
from lobby import LobbyReader, split_progress
from match_start import read_match_start
from ocr import SMALL_CROP_PARAMS, create_engine, load_config
from post_match import PostMatch, rank_text
import storage
from storage import truncated_of

FOLDERS = {name: SHOTS / "testers" / f"20261104_{name}" for name in ("16x9_a", "16x9_b", "4x3")}
# 4:3 大厅（白银 II）：原尺寸截图上斜杠读错的两种，和读得好好的一张
LOBBY_4X3 = {"full_224540": 436, "full_231152": 681, "full_231253": 681, "0985": 436}


def shot(folder, prefix):
    return load(glob.glob(str(FOLDERS[folder] / f"{prefix}*.jpg"))[0])


def text_checks():
    """不用截图：段内分数那一行斜杠读错时怎么拆（lobby.split_progress）。"""
    return {
        "白银一段 750 分、青铜 IV 500 分（ranks.division_size）":
            (ranks.division_size("白银", "II"), ranks.division_size("青铜", "IV")) == (750, 500),
        "'436/750.RP'（多读出一个点）→ 436": split_progress(["436/750.RP"], 750, [314]) == 436,
        "'6817750RP'（斜杠读成 7）→ 681，和右边'69 RP'对得上": split_progress(["6817750RP"], 750, [69]) == 681,
        "'436750RP'（斜杠没读出来）没法核对时不猜（436 还是 43）": split_progress(["436750RP"], 750) is None,
        "'436750RP' 有右边的'314 RP'核对 → 436": split_progress(["436750RP"], 750, [314]) == 436,
        "右边那行'69RP'本身不当作段内分数": split_progress(["69RP"], 750, [69]) is None,
        # 名字是编的（别的玩家的名字不进仓库）
        "名字被截短：'Abcd'是'Abcdefg'的开头 → 同一个人，记长的": truncated_of("Abcd", "Abcdefg") == "Abcdefg",
        "反过来、中文、不管空格也一样": (truncated_of("测试名字", "测试"), truncated_of("Ab Cd", "AbCdEf")) == ("测试名字", "AbCdEf"),
        "经验值页段位没读到：日志里写出那两行读成了什么":
            rank_text({"rank_tier": None, "raw": {"next_rank": "378 RP 黄金", "progress": "372RP"}})
            == "-（没读到：下一段位'378 RP 黄金'、段内进度'372RP'）",
        "一样的名字、只剩 1 个字、不是开头的：都不算截短":
            (truncated_of("名字A", "名字A"), truncated_of("A", "Abc"), truncated_of("Abcx", "Abcdefg")) == (None, None, None),
    }


def merge_checks():
    """不用截图：对局中和总结页的队友名字，一边被截短了也对得上，记长的那个（名字是编的）。"""
    log = []
    p = PostMatch(storage.connect(":memory:"), log=log.append)
    match_id = storage.insert_match(p.conn, {"placement": 5, "ended_at": "2026-11-04 16:38:39"})
    storage.save_teammates(p.conn, match_id, [{"slot": "left", "name": "Abcdefg"}, {"slot": "right", "name": "测试名字"}])
    p.hud = {"mates": [{"slot": "hud1", "name": "测试名字很长", "legend": "亡灵"},  # 总结页上被游戏截短了
                       {"slot": "hud2", "name": "Ab", "legend": "万蒂奇"}]}  # 对局中赶上了动画
    p._merge_mates(match_id)
    got = [(r["slot"], r["name"], r["legend"]) for r in storage.teammates_of(p.conn, match_id)]
    return {f"对局中'Ab'、总结页'Abcdefg'（以前像不到 0.6，对不上、传奇丢了）；总结页被截短的'测试名字'：都对上，记长的（{got}）":
            got == [("left", "Abcdefg", "万蒂奇"), ("right", "测试名字很长", "亡灵")]}


def own_name_checks():
    """不用截图：自己的名字在总结页卡片上被游戏截短（名字是编的）。"""
    when = datetime(2026, 11, 4, 22, 33, 47)
    p = PostMatch(storage.connect(":memory:"), log=lambda line: None)
    p.on_player_name("Abcdef[ghijkl", when, "总结页")  # 截短的先读到
    first = storage.insert_match(p.conn, {"placement": 15, "ended_at": "2026-11-04 22:33:47", "player_name": p.player_name})
    p._wait_for_name(first)
    p.on_player_name("Abcdef[ghijklm]", when, "大厅")  # 后来大厅读到完整的
    renamed = storage.get_match(p.conn, first)["player_name"]
    p.on_player_name("Abcdef[ghijkl", when, "总结页")  # 再读到截短的
    after = p.player_name
    q = PostMatch(storage.connect(":memory:"), log=lambda line: None)
    q.on_player_name("Bob", when, "大厅")
    q.on_player_name("Bobby", when, "大厅")
    return {
        f"自己的名字：先读到截短的、大厅读到完整的 → 改记完整的，这次记录里已经存下的局也改过来（{renamed}）":
            renamed == "Abcdef[ghijklm]",
        f"之后再读到截短的：仍记完整的（{after}）": after == "Abcdef[ghijklm]",
        f"太短的不算截短（'Bob' 和 'Bobby' 可能真是两个账号，照旧当作换了账号：{q.player_name}）": q.player_name == "Bobby",
    }


def reveal(hud, frame, keep):
    """模拟第 31 赛季队友名字逐字出来的动画：两名队友名字条从左数 keep 个基准像素以后涂成名字条右端的底色。"""
    out, mates = frame.copy(), hud.cfg["teammates"]
    mapping = Mapping(out.shape, hud.base, mates.get("anchor"))
    for slot in mates["slots"]:
        x, y, w, h = slot["name"]
        x0, y0, x1, y1 = mapping.box([x + keep, y, w - keep, h])
        bx0, _, bx1, _ = mapping.box([x + w - 40, y, 30, h])
        out[y0:y1, x0:x1] = np.median(out[y0:y1, bx0:bx1].reshape(-1, 3), axis=0)
    return out


def mate_name_checks(engine):
    """16:9 开局：队友名字刚出现的 2 秒里（每 0.3 秒一张）只露出前半截，之后才完整。"""
    hud = Hud(engine)
    left = hud.cfg["teammates"]["name_left"]
    full = shot("16x9_a", "0158")  # 名字完整的一张
    want = [hud.read_name(hud.mate_name_snip(full, s), left) for s in range(2)]
    half = reveal(hud, full, 50)  # 只露出前三四个字（Evo 当时的日志就是这样）
    early = [hud.read_name(hud.mate_name_snip(half, s), left) for s in range(2)]
    watcher = InMatchWatcher(hud, None, lambda *_: None, load_config("player_name.json"))
    t0 = datetime(2026, 11, 4, 16, 24, 43)
    seen = []
    times = [timedelta(seconds=0.3 * k) for k in range(7)] + [
        timedelta(seconds=2.1) + timedelta(seconds=MATE_NAME_STEP) * i for i in range(3)
    ]
    for k, dt in enumerate(times):  # 前 2.1 秒只露出前半截 2.1 秒露出一大半 之后按 MATE_NAME_STEP 间隔采满完整帧
        frame = half if k < 7 else reveal(hud, full, 80) if k == 7 else full
        watcher._vote_mates(frame, t0 + dt)
        seen.append(sum(len(n) for n in watcher.mate_names))
    got = [m["name"] for m in watcher._read_mates()]
    return {
        f"模拟动画中途：只读到名字的开头（读到 {[len(n or '') for n in early]} 个字，完整的 {[len(n) for n in want]} 个）":
            all(e and w and truncated_of(e, w) == w for e, w in zip(early, want)),
        f"认出队友 {MATE_NAME_DELAY} 秒以内不裁名字（每张以后留下的块数 {seen}）": seen[:7] == [0] * 7 and seen[-1] == 6,
        "留下的 3 块有一块赶上了动画，取读到最多的：两名队友都是完整的名字": got == want,
    }


def lobby_checks(engine):
    layout.set_game_aspect(4 / 3)
    reader = LobbyReader(engine)
    got = {}
    for prefix in LOBBY_4X3:
        r = reader.read(shot("4x3", prefix))
        got[prefix] = (r["tier"], r["division"], r["progress"])
    layout.set_game_aspect(None)
    want = {p: ("白银", "II", v) for p, v in LOBBY_4X3.items()}
    return {f"4:3 大厅：白银 II，原尺寸上斜杠读错的也读得出分数（{got}）": got == want}


def map_checks(engine):
    layout.set_game_aspect(4 / 3)
    start = read_match_start(engine, shot("4x3", "0016"), load_config("match_start.json"))
    layout.set_game_aspect(None)
    return {f"4:3 开局横幅：排位赛、电力区域（{start['mode']}、{start['map']}）":
            (start["mode"], start["map"]) == ("ranked", "电力区域")}


def _read_lobby(panel, emblem=None, lang="zh-CN", cfg=None):
    """不用截图：直接经 LobbyReader.read 走真实语言配置解析段位与段内分数。"""
    class _FakeLobbyReader(LobbyReader):
        def __init__(self, lines, mark, cfg):
            super().__init__(lambda _img: SimpleNamespace(boxes=None, txts=None, scores=None), cfg)
            self._panel_lines, self._emblem_mark = lines, mark

        def _lines(self, frame, spec, pixel_roi=None):
            if spec is self.cfg["panel"]:
                return [(text, 0.95) for text in self._panel_lines]
            return [(self._emblem_mark, 0.95)] if self._emblem_mark else []

    reader = _FakeLobbyReader(panel, emblem, cfg or load_config("lobby.json", lang))
    r = reader.read(np.zeros((1080, 1920, 3), np.uint8))
    return r["tier"], r["division"], r["progress"], r["score"]


def lobby_progress_validation_checks():
    """不用截图：大厅段内分数校验、箭头差值提取、同行合并文本与分母上界拦截。"""
    zh_arrow = _read_lobby(["白银II", "436750 RP", "▶ 314 RP"], "II", "zh-CN")
    tw_arrow = _read_lobby(["白銀II", "436750 RP", "▶ 314 RP"], "II", "zh-TW")
    en_arrow = _read_lobby(["Silver II", "436750 RP", "> 314 RP"], "II", "en")
    custom_cfg = load_config("lobby.json", "zh-CN")
    custom_cfg["patterns"] = {**custom_cfg["patterns"], "arrows": "→"}
    custom_arrow = _read_lobby(["白银II", "436750 RP → 314 RP"], "II", cfg=custom_cfg)
    merged = _read_lobby(["白银II", "436750 RP ▶ 314 RP"], "II", "zh-CN")
    contradict = _read_lobby(["白银II", "6897750 RP", "▶ 69 RP"], "II", "zh-CN")
    over_max = _read_lobby(["白银II", "1436/750 RP"], "II", "zh-CN")
    silver4_bad = _read_lobby(["白银IV", "688/750 RP"], "IV", "zh-CN")
    plat3_bad = _read_lobby(["白金III", "850/1000 RP"], "III", "zh-CN")
    unknown_div = _read_lobby(["白银", "688/750 RP"], None, "zh-CN")
    edge_zero = _read_lobby(["白银II", "0/750 RP"], "II", "zh-CN")
    edge_full = _read_lobby(["白银II", "750/750 RP"], "II", "zh-CN")
    return {
        f"简中/繁中/英文带 ▶ 或 > 前缀差值核对（{zh_arrow}、{tw_arrow}、{en_arrow}）":
            zh_arrow == tw_arrow == en_arrow == ("白银", "II", 436, 4436),
        f"配置 patterns.arrows 驱动箭头差值与同行切分（{custom_arrow}）":
            custom_arrow == ("白银", "II", 436, 4436),
        f"同行合并文本 '436750 RP ▶ 314 RP' 拆出 436 且活动文案不误匹配（{merged}）":
            merged == ("白银", "II", 436, 4436)
            and split_progress(["436750 RP ▶ 314 RP"], 750) == 436
            and split_progress(["活动奖励436750RP▶314RP"], 750) is None,
        f"矛盾 remaining 拒绝放行单候选（{contradict}）":
            split_progress(["6897750RP"], 750, [69]) is None
            and split_progress(["1500RP"], 500, [120]) is None
            and contradict[2:] == (None, None),
        f"分子越界、分母失配与未知段数全部拒绝（{over_max}、{silver4_bad}、{plat3_bad}、{unknown_div}）":
            over_max[2:] == silver4_bad[2:] == plat3_bad[2:] == unknown_div[2:] == (None, None),
        f"段内分数边界值 0 与满分合法放行（{edge_zero}、{edge_full}）":
            edge_zero == ("白银", "II", 0, 4000) and edge_full == ("白银", "II", 750, 4750),
    }


def lobby_master_score_checks():
    """不用截图：大师与猎杀者总分在多行整分下优先选取不低于 16000 的真实总分。"""
    multi_plain = _read_lobby(["大师", "62 RP", "16523 RP"], None, "zh-CN")
    multi_arrow = _read_lobby(["大师", "▶ 62 RP", "16523 RP"], None, "zh-CN")
    en_master = _read_lobby(["Master", "> 62 RP", "16523 RP"], None, "en")
    multi_small = _read_lobby(["大师", "62 RP", "120 RP"], None, "zh-CN")
    single_small = _read_lobby(["大师", "523 RP"], None, "zh-CN")
    return {
        f"大师多行整分优先选真实总分 16523（{multi_plain}、{multi_arrow}、{en_master}）":
            multi_plain == multi_arrow == en_master == ("大师", None, 16523, 16523),
        f"大师存在多个小于 16000 的整分时留空不误记（{multi_small}）":
            multi_small == ("大师", None, None, None),
        f"大师单个小数值兼容旧回退（{single_small}）":
            single_small == ("大师", None, 523, 16523),
    }


def main():
    print("测试员 11-04 的截图（第 31 赛季，16:9 和 4:3）")
    checks = text_checks()
    checks.update(merge_checks())
    checks.update(own_name_checks())
    checks.update(lobby_progress_validation_checks())
    checks.update(lobby_master_score_checks())
    missing = [str(f) for f in FOLDERS.values() if not f.is_dir()]
    if missing:
        print(f"  ⏭ 跳过截图部分：找不到 {'、'.join(missing)}（截图不在仓库里）")
        return report(checks)
    engine = create_engine(SMALL_CROP_PARAMS)
    checks.update(map_checks(engine))
    checks.update(lobby_checks(engine))
    checks.update(mate_name_checks(engine))
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
