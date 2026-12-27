"""自定义比赛。实拍图只放在本机 captures/界面适配/custom。"""

from unittest.mock import patch

from fake_game import MissingShots, load, report, run_collect, shot

import layout
import modes
from hud import Hud
from match_start import read_match_start
from ocr import SMALL_CROP_PARAMS, create_engine, load_config
from screens import GameScreens
from summary_page import read_summary


def main():
    checks = {"自定义局不算排位，不跳过急救和重生":
              modes.group("custom") == modes.CUSTOM and not modes.is_ranked("custom")
              and not modes.is_rotational("custom")}
    lang = "zh-TW"
    cfg = load_config("match_start.json", lang)

    def mode_of(title):
        with patch("match_start.read_text", side_effect=[title, "電流區"]):
            return read_match_start(None, None, cfg)["mode"]

    checks["全半角括号可以混用，完整标题才算自定义"] = (
        all(mode_of(s) == modes.CUSTOM for s in ("電流區（ALGS)", "電流區 (ALGS）", "世界邊緣（ALGS）"))
        and all(mode_of(s) is None for s in ("電流區", "ALGS", "電流區(ALGS", "未知(ALGS)")))
    try:
        images = {key: load(shot(f"界面适配/custom/{key}.png"))
                  for key in ("start", "hud", "summary", "summary_partial")}
    except MissingShots as exc:
        print(f"  ⏭ 缺少本机自定义样本：{exc}")
        return None if report(checks) else False

    layout.set_game_aspect(16 / 10)
    engine = create_engine(SMALL_CROP_PARAMS)
    detector = GameScreens(engine)
    checks["开局自动认出繁体中文"] = (
        detector.detect(images["start"]) == "match_start" and detector.lang == "zh-TW")
    reading = read_match_start(engine, images["start"], cfg)
    checks["ALGS 开局和地图"] = (reading["mode"], reading["map"]) == ("custom", "世界尽头")
    hud = Hud(engine, lang=lang)
    hud.match_mode = modes.CUSTOM
    top = hud.top_snip(images["hud"])
    kp = hud.kp_snip(images["hud"])
    hud.match_mode = modes.RANKED
    values, scores, _ = hud.read_top(top)
    checks["跨局延后读取保留自定义区域，不把伤害尾数读成 RP"] = (
        values == dict(squads_left=16, kills=0, assists=1, damage=300, participation=None, rp_delta=None)
        and scores.get("ranked_rp") is None and hud.read_kp(kp) == {"kills": 0, "assists": 1})
    checks["总结页没有 ALGS 标记，不单凭总结页判模式"] = all(
        detector.detect(images[key]) == "summary" for key in ("summary", "summary_partial"))
    summary, _ = read_summary(engine, images["summary_partial"], load_config("summary.json", lang))
    checks["名次未出现时，保留已读出的本人数据"] = (
        summary["placement"]["value"] is None and summary["kda"]["value"] == (2, 3, 2)
        and summary["damage"]["value"] == 1068 and summary["revives"]["value"] == 1)
    layout.set_game_aspect(None)

    # 不同局的实拍拼成测试序列，验证换局和落库，不用局中剩余队数推算这两张总结页的真实名次。
    seq = ["start"] * 2 + ["hud"] * 3 + ["summary"] * 4
    rows, _, _ = run_collect(seq, images.get, game_aspect="16:10")
    checks["实际采集流程：自定义开局、局内、总结页只存一局，无 RP 和段位"] = (
        len(rows) == 1 and tuple(rows[0][k] for k in
                                ("mode", "map", "placement", "kills", "assists", "knockdowns",
                                 "damage", "revives", "respawns", "rp_delta", "rank_tier"))
        == ("custom", "世界尽头", 12, 0, 0, 1, 542, 0, 0, None, None))
    rows, _, _ = run_collect(["start", "hud", "hud"], images.get, game_aspect="16:10")
    checks["漏结算时仍保存已识别的自定义局，保留待确认标记"] = (
        len(rows) == 1 and rows[0]["mode"] == "custom" and rows[0]["damage"] == 300
        and rows[0]["assists"] == 1 and rows[0]["rp_delta"] is None and rows[0]["needs_review"])
    try:
        images.update({key: load(shot(f"界面适配/custom/{key}.png"))
                       for key in ("room", "waiting", "landing", "select")})
    except MissingShots as exc:
        print(f"  ⏭ 缺少自定义组队大厅和选传奇样本：{exc}")
        return None if report(checks) else False

    layout.set_game_aspect(16 / 10)
    try:
        for key, screen in (("room", "custom_lobby"), ("waiting", "match_start"),
                            ("landing", "match_start"), ("select", "custom_select")):
            detector = GameScreens(engine)
            checks[f"{key} 单独启动即可识别画面与繁体中文"] = (
                detector.detect(images[key]) == screen and detector.locked and detector.lang == lang)
        for key in ("waiting", "landing", "select"):
            fields = cfg["custom_select"] if key == "select" else cfg["fields"]
            reading = read_match_start(engine, images[key], {**cfg, "fields": fields})
            checks[f"{key} 读取模式和地图，排除落点"] = (
                reading["mode"] == "custom" and reading["map"] == "世界尽头")
    finally:
        layout.set_game_aspect(None)

    rows, _, _ = run_collect(["room"] * 3, images.get, game_aspect="16:10")
    checks["只在组队大厅不记对局"] = not rows
    # 两段分别覆盖正常开局、漏掉大横幅，从选传奇才开始记录。第一局没有结算就回房。
    seq = ["room", "waiting", "landing", "select", "hud", "room", "select", "hud", "summary", "room"]
    rows, _, logs = run_collect([key for key in seq for _ in range(2)], images.get, game_aspect="16:10")
    checks["回房分局，重复横幅不重开，选传奇可独立补认"] = (
        len(rows) == 2 and all(r["mode"] == "custom" and r["map"] == "世界尽头"
                               and r["rp_delta"] is None and r["rank_tier"] is None for r in rows)
        and not any("多半是靶场" in line for line in logs)
        and any(r["damage"] == 300 and r["placement"] is None and r["needs_review"] for r in rows)
        and any(r["damage"] == 542 and r["placement"] == 12 for r in rows))

    banners = {"district": "电力区域", "storm": "风暴点"}
    seq = ["waiting", "hud", "room"]
    layout.set_game_aspect(16 / 10)
    try:
        for prefix, expected in banners.items():
            for stage in ("countdown", "landing"):
                key = f"{prefix}_{stage}"
                images[key] = load(shot(f"界面适配/custom/{key}.png"))
                detector = GameScreens(engine)
                reading = read_match_start(engine, images[key], cfg)
                checks[f"{key} 单独识别繁体开局，不把落点当地图"] = (
                    detector.detect(images[key]) == "match_start" and detector.locked and detector.lang == lang
                    and (reading["mode"], reading["map"]) == ("custom", expected))
                seq.append(key)
            seq.extend(["hud", "room"])
    except MissingShots as exc:
        print(f"  ⏭ 缺少自定义换图样本：{exc}")
        return None if report(checks) else False
    finally:
        layout.set_game_aspect(None)

    # 局内样本复用已有实拍，只验证换图、分局和模式传递。
    rows, _, _ = run_collect([key for key in seq for _ in range(2)], images.get, game_aspect="16:10")
    checks["三张地图各记一局，倒计时和分配落点不重复记"] = (
        [r["map"] for r in sorted(rows, key=lambda r: r["match_id"])] == ["世界尽头", *banners.values()]
        and all(r["mode"] == modes.CUSTOM and r["rp_delta"] is None for r in rows))
    return report(checks)


if __name__ == "__main__":
    raise SystemExit(0 if main() is not False else 1)
