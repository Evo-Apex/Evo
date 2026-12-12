"""录像按游戏账号隔离、跨 Evo 账户屏蔽、历史对局归属与未归属一键认领测试。"""

import json
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))
sys.path.insert(0, str(ROOT / "tests"))

from fake_game import report  # 先设临时数据目录，不碰真实 data/

import app_settings
import game_accounts
import highlights
import panel_app
import paths
import platform_account
import recorder
import recording_accounts
import storage


NOW = datetime(2026, 12, 10, 21, 0, 0)


def _ident(platform, raw_id, persona=None):
    return platform_account.PlatformIdentity(
        platform=platform,
        identity_key=platform_account.hash_identity(platform, raw_id),
        persona_hint=persona,
        source="test",
    )


def _make_video(base, started, label, *, duration=300, account=None, size=2048):
    month = base / started.strftime("%Y-%m")
    month.mkdir(parents=True, exist_ok=True)
    video = month / f"{started:%Y-%m-%d_%H%M%S}_{label}.mp4"
    video.write_bytes(b"\x00" * size)
    match_meta = {"legend": "恶灵"}
    if account is not None:
        match_meta["account"] = account
    meta = {
        "version": 1,
        "video": video.name,
        "started": started.isoformat(timespec="seconds"),
        "ended": (started + timedelta(seconds=duration)).isoformat(timespec="seconds"),
        "duration": duration,
        "first_frame": 0.0,
        "match": match_meta,
        "events": [{"t": 60.0, "kind": "kill", "count": 1}],
    }
    recorder.write_sidecar(video, meta)
    return video


def _make_clip(full, started, name="击杀1", *, account=None):
    hl_dir = full.parent.parent / "highlights"
    hl_dir.mkdir(parents=True, exist_ok=True)
    clip = hl_dir / f"{full.stem}_{name}.mp4"
    clip.write_bytes(b"\x00" * 512)
    match_meta = {"legend": "恶灵"}
    if account is not None:
        match_meta["account"] = account
    meta = {
        "version": 1,
        "video": clip.name,
        "started": started.isoformat(timespec="seconds"),
        "ended": (started + timedelta(seconds=20)).isoformat(timespec="seconds"),
        "duration": 20.0,
        "match": match_meta,
        "events": [{"t": 5.0, "kind": "kill", "count": 1}],
        "highlight": {
            "of": full.name,
            "of_dir": full.parent.name,
            "of_duration": 300.0,
            "name": name,
            "from": 50.0,
            "to": 70.0,
            "index": 1,
        },
    }
    recorder.write_sidecar(clip, meta)
    return clip


def _group_id(video):
    return f"{video.parent.name}/{video.stem}"


def main():
    print("录像按游戏账号与 Evo 账户隔离")
    out = {}
    folder = paths.DATA_DIR / "rec-accounts-tests"
    rec_dir = folder / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    db_a = folder / "evo_person_a.db"
    db_b = folder / "evo_person_b.db"

    steam_1 = _ident("steam", "76561198000010001", "Twin")
    steam_2 = _ident("steam", "76561198000010002", "Twin")
    ea_1 = _ident("ea", "1000000010003", "TwinEA")

    with closing(storage.connect(db_a)) as conn:
        acct_1 = game_accounts.resolve_platform_account(conn, steam_1, player_name="Twin")
        acct_2 = game_accounts.resolve_platform_account(conn, steam_2, player_name="Twin")
        acct_ea = game_accounts.resolve_platform_account(conn, ea_1, player_name="TwinEA")
        storage.insert_match(conn, {
            "started_at": "2026-12-10 18:00:00",
            "ended_at": "2026-12-10 18:05:00",
            "player_name": "Twin",
            "account_id": acct_1,
            "mode": "ranked",
            "map": "世界边缘",
            "legend": "恶灵",
            "placement": 1,
            "kills": 6,
            "damage": 1800,
        })
        storage.insert_match(conn, {
            "started_at": "2026-12-10 19:00:00",
            "ended_at": "2026-12-10 19:05:00",
            "player_name": "Twin",
            "account_id": acct_2,
            "mode": "ranked",
            "map": "奥林匹斯",
            "legend": "寻血猎犬",
            "placement": 5,
            "kills": 2,
            "damage": 700,
        })

    # 1. 带 sidecar 平台身份的 A1 / A2 / EA 录像
    meta_1 = recording_accounts.build_account_meta(acct_1, identity=steam_1, player_name="Twin", db_name=db_a.name)
    meta_2 = recording_accounts.build_account_meta(acct_2, identity=steam_2, player_name="Twin", db_name=db_a.name)
    meta_ea = recording_accounts.build_account_meta(acct_ea, identity=ea_1, player_name="TwinEA", db_name=db_a.name)

    vid_1 = _make_video(rec_dir, datetime(2026, 12, 10, 17, 0, 0), "A1", account=meta_1)
    vid_2 = _make_video(rec_dir, datetime(2026, 12, 10, 17, 30, 0), "A2", account=meta_2)
    vid_ea = _make_video(rec_dir, datetime(2026, 12, 10, 17, 45, 0), "EA", account=meta_ea)
    # 2. 老录像（无 sidecar account），靠 attach_matches 自动归属 acct_1
    vid_legacy = _make_video(rec_dir, datetime(2026, 12, 10, 18, 0, 0), "LegacyA1", account=None)
    # 3. 无归属老录像（无 sidecar account、无对局）+ 附带高光
    vid_unowned = _make_video(rec_dir, datetime(2026, 12, 10, 20, 0, 0), "Unowned", account=None)
    clip_unowned = _make_clip(vid_unowned, datetime(2026, 12, 10, 20, 0, 0), "击杀1", account=None)

    app_settings.set_value("recording_dir", str(rec_dir))
    app_settings.set_value("recording_enabled", True)

    with patch.dict(panel_app.app.config, {"DB": db_a}):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]

        def select(acct):
            return client.post("/account", data={"token": token, "account": str(acct), "next": "/recordings"},
                               follow_redirects=True).text

        html_1 = select(acct_1)
        html_2 = select(acct_2)
        out["同名双 Steam 账号录像严格隔离，历史录像自动通过战绩归属，未归属录像不串入具体账号"] = (
            _group_id(vid_1) in html_1
            and _group_id(vid_legacy) in html_1
            and _group_id(vid_2) not in html_1
            and _group_id(vid_unowned) not in html_1
            and _group_id(vid_2) in html_2
            and _group_id(vid_1) not in html_2
            and _group_id(vid_legacy) not in html_2
            and _group_id(vid_unowned) not in html_2
            and "未归属录像" in html_1
        )

        # 导出 JSON 严格限定在当前账号，且不泄露原始平台 ID 或本机路径
        select(acct_1)
        exp = client.get("/recordings/export")
        payload = json.loads(exp.get_data(as_text=True))
        raw_exp = exp.get_data(as_text=True)
        out["导出 JSON 遵守游戏账号隔离，绝不泄露原始 Steam/EA ID 与本机路径"] = (
            exp.status_code == 200
            and {r["group"] for r in payload["recordings"]} == {_group_id(vid_1), _group_id(vid_legacy)}
            and "76561198000010001" not in raw_exp
            and "1000000010003" not in raw_exp
            and str(rec_dir) not in raw_exp
        )

        # 按日期清理预览只命中当前账号（acct_1），绝不触及 acct_2
        dry = client.post("/recordings/delete-range", data={
            "token": token, "from": "2026-12-10", "to": "2026-12-10", "dry": "1",
        }, headers={"X-Evo-Fetch": "1"}).get_json()
        out["按日期清理仅作用于当前游戏账号，不误删其他账号录像"] = (
            set(dry["ids"]) == {_group_id(vid_1), _group_id(vid_legacy)}
            and _group_id(vid_2) not in dry["ids"]
        )

        # 按 ID 直达：在 acct_2 视图下拿 acct_1 录像的 id 看视频应 404、批量删除应跳过且文件还在
        select(acct_2)
        by_id_video = client.get(f"/recordings/video?v={_group_id(vid_1)}")
        client.post("/recordings/delete-many", data={"token": token, "g": _group_id(vid_1)})
        out["按 ID 直达录像按当前账号复核：他号视频 404、批量删除不越界删"] = (
            by_id_video.status_code == 404 and vid_1.is_file())

        # 未归属视图 + 一键认领（受 CSRF 保护，伪造他号 group_id 被拒绝，认领后连高光 sidecar 一并写入）
        unowned_html = client.get("/recordings?unowned=1").text
        denied = client.post("/recordings/claim-unowned", data={"account": str(acct_2)})
        forged = client.post("/recordings/claim-unowned", data={
            "token": token, "account": str(acct_2), "g": _group_id(vid_1), "next": "/recordings?unowned=1",
        })
        claimed = client.post("/recordings/claim-unowned", data={
            "token": token, "account": str(acct_2), "next": "/recordings",
        }, follow_redirects=True)
        html_2_after = select(acct_2)
        side_full = recording_accounts.extract_sidecar_account(highlights.read_meta(vid_unowned))
        side_clip = recording_accounts.extract_sidecar_account(highlights.read_meta(clip_unowned))
        out["未归属录像可单独查看并一键认领（连同高光 sidecar），拒绝越权认领其他账号录像"] = (
            _group_id(vid_unowned) in unowned_html
            and _group_id(vid_1) not in unowned_html
            and denied.status_code == 403
            and forged.status_code == 302
            and recording_accounts.extract_sidecar_account(highlights.read_meta(vid_1))["identity_short"] == steam_1.identity_key.split(":", 1)[1][:12]
            and "identity_key" not in recording_accounts.extract_sidecar_account(highlights.read_meta(vid_1))
            and claimed.status_code == 200
            and _group_id(vid_unowned) in html_2_after
            and side_full is not None and side_full["identity_short"] == steam_2.identity_key.split(":", 1)[1][:12]
            and side_clip is not None and side_clip["identity_short"] == steam_2.identity_key.split(":", 1)[1][:12]
            and "unowned-banner" not in html_2_after
        )

        # Steam + EA 手动合并后，EA 录像自动归入合并后的 Steam 主档案
        client.post("/accounts/merge", data={"token": token, "source": str(acct_ea), "target": str(acct_1)})
        html_1_merged = select(acct_1)
        out["合并 Steam 与 EA 账号后，原 EA 录像凭脱敏短指纹自动归入合并后的统一账号"] = (
            _group_id(vid_ea) in html_1_merged and _group_id(vid_1) in html_1_merged
        )

    # 切到另一位用户的 Evo 账户（独立 DB）：绝不显示甲账户的带标录像
    steam_other = _ident("steam", "76561198000099999", "PersonB")
    with closing(storage.connect(db_b)) as conn:
        acct_b = game_accounts.resolve_platform_account(conn, steam_other, player_name="PersonB")
        storage.insert_match(conn, {
            "started_at": "2026-12-10 20:30:00",
            "ended_at": "2026-12-10 20:35:00",
            "player_name": "PersonB",
            "account_id": acct_b,
            "mode": "ranked",
        })
    meta_b = recording_accounts.build_account_meta(acct_b, identity=steam_other, player_name="PersonB", db_name=db_b.name)
    vid_b = _make_video(rec_dir, datetime(2026, 12, 10, 20, 30, 0), "PersonB", account=meta_b)

    with patch.dict(panel_app.app.config, {"DB": db_b}):
        client_b = panel_app.app.test_client()
        html_b = client_b.get("/recordings").text
        out["同机切换不同 Evo 账户后，不显示另一位用户的带标录像"] = (
            _group_id(vid_b) in html_b
            and _group_id(vid_1) not in html_b
            and _group_id(vid_2) not in html_b
            and _group_id(vid_ea) not in html_b
            and _group_id(vid_unowned) not in html_b
        )

    # 隔离库视角：sidecar 标着别的库名（evo.db）时优先判外部，不被同身份短指纹认作自家；
    # 认领复核：短指纹命中他号（无 id）时不可认领（锁内复核同口径）。
    with closing(storage.connect(db_a)) as conn:
        accounts_a = storage.accounts(conn)
    resolver_iso = recording_accounts.AccountResolver(
        accounts_a, db_name=f"evo_{'b' * 32}.db", isolated=True)
    foreign_item = {
        "sidecar_account": {**meta_1, "evo_db": "evo.db"},
        "match_account": None,
    }
    out["隔离库里他库标记的录像判外部、不被同身份短指纹认作自家"] = (
        resolver_iso.resolve_item(foreign_item) == (None, True)
        and not recording_accounts._meta_claimable(
            {"match": {"account": {**meta_1}}}, resolver_iso, f"evo_{'b' * 32}.db", acct_2))

    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
