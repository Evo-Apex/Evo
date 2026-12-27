"""读总结页上两名队友的数据：名字、ID、击杀/助攻/击倒、伤害、生存时间、急救、重生。

总结页三张卡片版式相同，自己永远在中间，队友在左右两张（2026-10-17 用户决定记录队友，见 AGENTS.md 原则 7）。
区域写在 config/summary.json 的 "teammates"：数据项用中间卡片同名项的区域左右平移，读法和自己的一样（summary_page.read_field）；
名字用读自己玩家名的规则（player_name.pick_name）。
读不准的项（置信度低、格式不对、超出范围）留空，不写错的数字，也不因为队友把这一局标成待确认（原则 5）。
总结页没读全就切走、又切回来补全过的局，先读补全时那一帧，没读准的项再拿先前存下的那一帧补（read_teammates 的 fallback）。

检查截图：python code/teammates.py 截图1.png [截图2.png ...]
会顺便读自己那张卡片和小队总击杀，核对"三个人的击杀加起来 = 小队总击杀"。
游戏画面不是截图的比例时（比如 16:10 拉伸铺满 16:9 的屏幕）加 --aspect 16:10，和记录程序一样换算（见 layout.py）。
"""

import argparse
import re
from pathlib import Path

from game_aspect import CHOICES
from layout import Mapping, set_game_aspect
from ocr import SMALL_CROP_PARAMS, create_engine, crop, load_config, load_image
from player_name import pick_name
from storage import mmss, name_key
from summary_page import CONFIG_NAME, clean, read_field, read_summary, show, skip_fields, to_seconds
from ui_calibration.resolver import base_transform
from ui_calibration.teammates_roi import derive_teammate_rois

NAME_CONFIG = "player_name.json"  # 名字的置信度门槛、长度和读自己名字时一样


def shift(roi, dx):
    x, y, w, h = roi
    return [x + dx, y, w, h]


def read_name(engine, img, roi, cfg, name_cfg, *, pixel_roi=None):
    """读卡片上的名字，没读到或读不准返回 None。"""
    result = engine(crop(img, roi, cfg, pixel_roi=pixel_roi))
    if not result.txts:
        return None
    found = pick_name(result.boxes, result.txts, result.scores, name_cfg["min_score"])
    if found is None or not name_cfg["min_length"] <= len(name_key(found[0])) <= name_cfg["max_length"]:
        return None
    return found[0]


def read_player_id(engine, img, roi, cfg, length, *, pixel_roi=None):
    """读卡片下面的"ID：016045…"，返回数字串（开头的 0 要留着，所以不转成整数）。读不准返回 None。"""
    result = engine(crop(img, roi, cfg, pixel_roi=pixel_roi))
    for text, score in zip(result.txts or (), result.scores or ()):
        if score < cfg["min_score"]:
            continue
        # "ID" 里的 I 可能被修正成 1，所以取最长的那串数字
        digits = max(re.findall(r"\d+", clean(text, cfg["replace"])), key=len, default="")
        if length[0] <= len(digits) <= length[1]:
            return digits
    return None


def first_read(frames, read):
    """依次在几帧上读同一项，返回 (第一个读准的值, 它是第几帧)；都没读准返回 (None, None)。
    read(帧)：读准了返回值，没读准返回 None。"""
    for i, frame in enumerate(frames):
        value = read(frame)
        if value is not None:
            return value, i
    return None, None


def _read_with_margin(read, box, derived, *, name=False):
    value = read(box)
    if value is not None or box is None or not derived:
        return value
    # 旧校准框可能从数字或名字的中间开始，按字行高度补一点上下文。
    x, y, w, h = box
    for top_share in ((0.22, 0.60) if name else (0.25,)):
        top = round(h * top_share)
        value = read((x, y - top, w, h + top + round(h * 0.25)))
        if value is not None:
            return value
    return None


def read_teammates(engine, img, cfg, mode=None, fallback=None, *, roi_overrides=None):
    """返回队友列表（左边的在前），每人一个字典：slot（left / right）、name、player_id、kills、assists、knockdowns、
    damage、survival_time（秒）、revives、respawns，读不准的为 None；problems：哪几项没读准（写日志用）；
    patched：哪几项是在 fallback 那一帧上补到的（写日志用）。
    名字、ID、击杀/助攻/击倒一项都没读到的卡片（可能没有这个队友）不算。
    mode：这一局认出的轮换玩法（如 "wildcard"）。这种玩法的总结页上最后两行不是急救、重生
    （config/summary.json 里这个玩法的 skip_fields）：那几项留空，不读、不当作 0；普通的局照旧读。
    fallback：同一局先前存下的那一帧（总结页没读全就切走、又切回来补全过的局，见
    live_collect.SummaryWatcher._upgrade_if_same_page）。img 是补全时那一帧，先读它；哪一项在它上面没读准，
    才在 fallback 上再读这一项，读准了就用（2026-12-06 用户定的：新的优先，新的没读准再用旧的补）。
    两帧都读准时只用 img 的，平时（fallback 为 None）不多读。
    roi_overrides：已启用的总结页像素框，缺少的队友字段沿用官方区域。"""
    team, name_cfg = cfg["teammates"], load_config(NAME_CONFIG)
    skip = set(skip_fields(cfg, mode))
    frames = [img] if fallback is None else [img, fallback]
    # 补读帧尺寸不同时，不能直接照搬当前截图的像素坐标。
    boxes = (derive_teammate_rois(
        roi_overrides, img.shape[1::-1], cfg,
        base_transform=base_transform(Mapping(img.shape, cfg["base_resolution"], cfg.get("anchor"))))
        if roi_overrides else {})
    mates = []
    for slot, dx in team["offsets"].items():
        prefix = f"teammate_{slot}_"

        def pixel_roi(frame, name):
            return boxes.get(prefix + name) if boxes and frame.shape[:2] == img.shape[:2] else None

        values, problems, patched = {}, [], []
        for name in team["fields"]:
            if name in skip:  # 外卡：最后两行不是普通的急救、重生，不读
                values[name] = None
                continue
            spec = {**cfg["fields"][name], "roi": shift(cfg["fields"][name]["roi"], dx)}

            def field(frame, name=name, spec=spec):
                box = pixel_roi(frame, name)

                def read(roi):
                    options = {"pixel_roi": roi, "strict": True} if roi is not None else {}
                    r = read_field(engine, frame, name, spec, cfg, False, **options)
                    # 官方框放大后读全了但置信度低，按配置里的基准尺寸复核。三项必须完全一致。
                    if roi is None and name == "kda" and r["status"] == "low_score" and cfg["upscale"] > 1:
                        retry_cfg = {**cfg, "upscale": 1}
                        retry = read_field(engine, frame, name, spec, retry_cfg, False, strict=True)
                        if retry["status"] == "ok" and retry["value"] == r["value"]:
                            return retry["value"]
                    return r["value"] if r["status"] == "ok" else None

                return _read_with_margin(read, box, prefix + name not in (roi_overrides or {}))

            values[name], index = first_read(frames, field)
            if values[name] is None:
                problems.append(spec["label"])
            elif index:
                patched.append(spec["label"])
        name_roi, id_roi = shift(team["name"]["roi"], dx), shift(team["player_id"]["roi"], dx)
        def read_mate_name(frame):
            return _read_with_margin(
                lambda roi: read_name(engine, frame, name_roi, cfg, name_cfg, pixel_roi=roi),
                pixel_roi(frame, "name"), prefix + "name" not in (roi_overrides or {}), name=True)

        mate_name, name_index = first_read(frames, read_mate_name)
        player_id, id_index = first_read(
            frames, lambda frame: read_player_id(engine, frame, id_roi, cfg, team["player_id"]["length"],
                                                 pixel_roi=pixel_roi(frame, "id")))
        patched += [label for label, index in (("名字", name_index), ("ID", id_index)) if index]
        kills, assists, knockdowns = values["kda"] or (None, None, None)
        mate = {
            "slot": slot,
            "name": mate_name,
            "player_id": player_id,
            "kills": kills,
            "assists": assists,
            "knockdowns": knockdowns,
            "damage": values["damage"],
            "survival_time": to_seconds(values["survival_time"]),
            "revives": values["revives"],
            "respawns": values["respawns"],
        }
        mate["problems"] = problems + [label for key, label in (("name", "名字"), ("player_id", "ID")) if mate[key] is None]
        mate["patched"] = patched
        if mate["name"] or mate["player_id"] or values["kda"]:
            mates.append(mate)
    return mates


def describe(mate):
    """日志里的一行，如：队友名（ID 0160…1234）0/3/1，伤害 613，生存 9:22，急救 0，重生 0"""
    pid = f"{mate['player_id'][:4]}…{mate['player_id'][-4:]}" if mate["player_id"] else "-"
    kda = "/".join(show(mate[k]) for k in ("kills", "assists", "knockdowns"))
    text = (f"{mate['name'] or '名字没读到'}（ID {pid}）{kda}，伤害 {show(mate['damage'])}，"
            f"生存 {mmss(mate['survival_time'])}，急救 {show(mate['revives'])}，重生 {show(mate['respawns'])}")
    if mate.get("patched"):
        text += f"；{'、'.join(mate['patched'])}是用先前存下的那一帧补上的"
    return text + (f"；没读准：{'、'.join(mate['problems'])}" if mate["problems"] else "")


def main():
    parser = argparse.ArgumentParser(description="读总结页截图上两名队友的数据")
    parser.add_argument("images", type=Path, nargs="+", help="总结页截图")
    parser.add_argument("--aspect", choices=tuple(CHOICES), help="游戏画面的比例（不写 = 和截图一样）")
    args = parser.parse_args()
    if args.aspect:
        set_game_aspect(CHOICES[args.aspect])

    cfg = load_config(CONFIG_NAME)
    engine = create_engine(SMALL_CROP_PARAMS)
    for path in args.images:
        img = load_image(path)
        own, _ = read_summary(engine, img, cfg)
        mates = read_teammates(engine, img, cfg)
        print(f"{path.parent.name}/{path.name}")
        for mate in mates:
            print(f"  {'左' if mate['slot'] == 'left' else '右'}  {describe(mate)}")
        if not mates:
            print("  没有读到队友")
        # 核对：三个人的击杀加起来应该等于小队总击杀
        kills = [own["kda"]["value"][0] if own["kda"]["value"] else None] + [m["kills"] for m in mates]
        squad = own["squad_kills"]["value"]
        if squad is not None and None not in kills:
            mark = "✓" if sum(kills) == squad else "✗ 对不上"
            print(f"  小队总击杀 {squad}，三人击杀 {' + '.join(map(str, kills))} = {sum(kills)}  {mark}")


if __name__ == "__main__":
    main()
