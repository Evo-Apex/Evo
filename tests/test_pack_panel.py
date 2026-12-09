"""开箱库升级、保底、备份合并和开箱页（packs.html）的安全检查。"""

import re
from contextlib import closing
from unittest.mock import patch
from urllib.parse import quote

from fake_game import BLACK, report  # 先设临时数据目录

import cloud_backup
import pack_storage
import panel_app
import paths
import storage
from pack_storage import save_receipt_webp


def storage_checks(out, folder):
    db = folder / "upgrade.db"
    with closing(storage.connect(db)) as conn:
        storage.insert_match(conn, {"ended_at": "2026-11-01 20:00:00", "kills": 7})
        conn.executescript("DROP TABLE pack_batches; DROP TABLE pack_type_counts; PRAGMA user_version = 9;")
    with closing(storage.connect(db)) as conn:
        out["v9 升到 v10，保留原有对局并创建两张开箱表"] = (
            conn.execute("PRAGMA user_version").fetchone()[0] == 10
            and storage.get_match(conn, 1)["kills"] == 7 and pack_storage.pack_summary(conn)["total"] == 0)
        out["简体、繁体、英语的稀有度归一，活动箱保留活动名"] = (
            [pack_storage.normalize_pack_type(s) for s in ("稀有", " RARE ", "史詩", "epic", "傳說", "LEGENDARY", "测试活动箱")]
            == ["稀有", "稀有", "史诗", "史诗", "传说", "传说", "测试活动箱"])
        shared = "captures/packs/test.webp"
        rare = pack_storage.insert_pack_batch(conn, 6, "rare", qty_shot=shared, reward_shot=shared)
        pending = pack_storage.insert_pack_batch(conn, None, "史詩", status="pending", qty_shot=shared)
        pack_storage.insert_pack_batch(conn, 8, "测试活动箱", source="manual")
        summary = pack_storage.pack_summary(conn)
        out["已确认数量计入类型汇总，火花只累计三类，待核对数量留空"] = (
            (summary["total"], summary["spark_count"], summary["spark_remaining"], summary["pending_count"])
            == (14, 6, 494, 1)
            and pack_storage.pack_type_options(conn) == ["稀有", "史诗", "传说", "测试活动箱"]
            and pack_storage.list_pack_batches(conn, "epic", only_pending=True)[1] == 1)
        updated = pack_storage.update_pack_batch(conn, pending, 4, "LEGENDARY")
        out["编辑时确认流水并刷新汇总，删除只返回无其他引用的凭证"] = (
            updated and pack_storage.get_pack_batch(conn, pending)["edited"]
            and pack_storage.pack_summary(conn)["spark_count"] == 10
            and pack_storage.delete_pack_batch(conn, rare) == []
            and pack_storage.delete_pack_batch(conn, pending) == [shared]
            and pack_storage.pack_summary(conn)["total"] == 8)

    other = folder / "backup.db"
    stamp = "2026-11-02 12:00:00"
    with closing(storage.connect(db)) as conn:
        pack_storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp)
    with closing(storage.connect(other)) as conn:
        pack_storage.insert_pack_batch(conn, 2, "rare", recorded_at=stamp)
        pack_storage.insert_pack_batch(conn, 3, "史詩", recorded_at=stamp)
    archive, _ = cloud_backup.make_archive(other)
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        first = cloud_backup.merge("test-device", "2026-11-02", db)
        repeated = cloud_backup.merge("test-device", "2026-11-02", db)
    with closing(storage.connect(db)) as conn:
        summary = pack_storage.pack_summary(conn)
        out["云备份合并去重，重复合并不重复计入火花汇总"] = (
            first["packs"] == 1 and repeated["packs"] == 0
            and summary["batch_count"] == 3 and summary["spark_count"] == 5 and summary["total"] == 13)
    with patch.object(cloud_backup, "merge", return_value=first):
        client = panel_app.app.test_client()
        reply = client.post("/account/merge", data={"token": panel_app.app.config["TOKEN"]},
                            headers={"X-Requested-With": "XMLHttpRequest"}).get_json()
        out["只合并开箱记录时，账户页也显示实际加进来的批数"] = (
            reply["ok"] and "1 批开箱记录" in reply["text"])

    same_second = folder / "same-second.db"
    with closing(storage.connect(same_second)) as conn:
        pack_storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp, player_name="同秒账号一", qty_shot=shared)
        pack_storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp, player_name="同秒账号二", heirloom=True)
    archive, _ = cloud_backup.make_archive(same_second)
    merged = folder / "merged.db"
    with closing(storage.connect(merged)):
        pass
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        first = cloud_backup.merge("test-device", "2026-11-02", merged)
        repeated = cloud_backup.merge("test-device", "2026-11-02", merged)
    with closing(storage.connect(merged)) as conn:
        rows = conn.execute("SELECT player_name, heirloom FROM pack_batches ORDER BY batch_id").fetchall()
        summary = pack_storage.pack_summary(conn)
        out["同秒、同数量、同箱型的两批都写进空库，保留碎片，重复合并加零批"] = (
            (first["packs"], repeated["packs"]) == (2, 0)
            and [tuple(row) for row in rows] == [("同秒账号一", 0), ("同秒账号二", 1)]
            and (summary["total"], summary["spark_count"], summary["heirloom_count"]) == (4, 0, 1))

    with closing(storage.connect(same_second)) as conn:
        pack_storage.insert_pack_batch(conn, 2, "稀有", recorded_at=stamp, player_name="同秒账号一", qty_shot=shared)
    archive, _ = cloud_backup.make_archive(same_second)
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        first = cloud_backup.merge("test-device", "2026-11-02", merged)
        repeated = cloud_backup.merge("test-device", "2026-11-02", merged)
    with closing(storage.connect(merged)) as conn:
        out["全字段相同的流水按出现次数补齐，已有一次、备份两次只增一批"] = (
            (first["packs"], repeated["packs"]) == (1, 0)
            and pack_storage.pack_summary(conn)["batch_count"] == 3)


def pity_checks(out, folder):
    db = folder / "pity.db"
    stamp = "2026-12-02 20:00:00"
    with closing(storage.connect(db)) as conn:
        rare = pack_storage.insert_pack_batch(conn, 100, "稀有", recorded_at=stamp)
        conn.execute("ALTER TABLE pack_batches DROP COLUMN heirloom")
    with closing(storage.connect(db)) as conn:
        before = pack_storage.pack_summary(conn)
        out["已有 v10 数据库幂等补列，保留原记录与保底累计"] = (
            conn.execute("PRAGMA user_version").fetchone()[0] == 10
            and pack_storage.get_pack_batch(conn, rare)["heirloom"] == 0
            and before["spark_count"] == before["spark_total"] == before["total"] == 100
            and before["heirloom_count"] == 0 and before["last_heirloom_at"] is None)
        drop = pack_storage.insert_pack_batch(conn, 12, "稀有", recorded_at=stamp, heirloom=True)
        after = pack_storage.pack_summary(conn)
        by_type = {row["pack_type"]: row["total"] for row in after["type_counts"]}
        out["确认碎片批次重置保底，出货批次 12 包仍计入历史累计和箱型汇总"] = (
            after["spark_count"] == after["spark_percent"] == 0 and after["spark_remaining"] == 500
            and after["spark_total"] == after["total"] == by_type["稀有"] == 112
            and after["batch_count"] == 2 and after["heirloom_count"] == 1 and after["last_heirloom_at"] == stamp)
        pack_storage.insert_pack_batch(conn, 5, "rare", recorded_at=stamp)
        pack_storage.insert_pack_batch(conn, 2, "哥斯拉活动箱", recorded_at=stamp)
        summary = pack_storage.pack_summary(conn)
        out["同秒按批次编号排序，活动箱不影响新一轮保底"] = (
            summary["spark_count"] == 5 and summary["spark_remaining"] == 495 and summary["spark_percent"] == 1.0
            and summary["spark_total"] == 117 and summary["total"] == 119 and summary["heirloom_count"] == 1)
        pending = pack_storage.insert_pack_batch(conn, None, "稀有", status="pending", heirloom=True)
        rows, count = pack_storage.list_pack_batches(conn, only_heirloom=True)
        summary = pack_storage.pack_summary(conn)
        out["待核对碎片可筛出，确认之前不参与保底重置"] = (
            count == 2 and {row["batch_id"] for row in rows} == {pending, drop}
            and summary["spark_count"] == 5 and summary["heirloom_count"] == 1 and summary["pending_count"] == 1)
        pack_storage.update_pack_batch(conn, drop, 12, "稀有", heirloom=False)
        out["取消原标记立即恢复保底累计"] = pack_storage.pack_summary(conn)["spark_count"] == 117
        pack_storage.update_pack_batch(conn, drop, 12, "稀有", heirloom=True)
        earlier = pack_storage.insert_pack_batch(conn, 3, "史诗", recorded_at="2026-12-01 20:00:00", heirloom=True)
        newer = pack_storage.insert_pack_batch(conn, 8, "传说", recorded_at="2026-12-03 20:00:00", heirloom=True)
        pack_storage.update_pack_batch(conn, newer, 8, "传说")
        out["编辑时省略标记则保留，较晚日期优先于批次编号"] = (
            earlier > drop and pack_storage.get_pack_batch(conn, newer)["heirloom"] == 1
            and pack_storage.pack_summary(conn)["last_heirloom_at"] == "2026-12-03 20:00:00")
        pack_storage.delete_pack_batch(conn, newer)
        summary = pack_storage.pack_summary(conn)
        out["删除最新碎片批次后按上一次碎片计算保底"] = (
            summary["last_heirloom_at"] == stamp and summary["heirloom_count"] == 2 and summary["spark_count"] == 5
            and summary["spark_total"] == 120 and summary["total"] == 122)


def merge_overlap_checks(out, folder):
    old_bak = folder / "old-pack-bak.db"
    cur_db = folder / "cur-pack.db"
    t_same = "2026-12-02 21:00:00"
    with closing(storage.connect(old_bak)) as src:
        pack_storage.insert_pack_batch(src, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q1.webp", reward_shot="r1.webp")
        pack_storage.insert_pack_batch(src, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q2.webp", reward_shot="r2.webp")
        pack_storage.insert_pack_batch(src, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q3.webp", reward_shot="r3.webp", heirloom=False)
        pack_storage.insert_pack_batch(src, None, "稀有", status="pending", recorded_at="2026-12-02 21:01:00", player_name="A", qty_shot="q4.webp", reward_shot="r4.webp")
    with closing(storage.connect(cur_db)) as dst:
        # 本地已有同秒最后一批（且本地已补记碎片），以及已确认的 q4
        pack_storage.insert_pack_batch(dst, 25, "稀有", recorded_at=t_same, player_name="A", qty_shot="q3.webp", reward_shot="r3-heirloom.webp", heirloom=True)
        pack_storage.insert_pack_batch(dst, 2, "稀有", status="confirmed", recorded_at="2026-12-02 21:01:00", player_name="A", qty_shot="q4.webp", reward_shot="r4.webp")
    archive, _ = cloud_backup.make_archive(old_bak)
    with patch.object(cloud_backup.game_detect, "game_running", return_value=False), \
         patch.object(cloud_backup.account, "call", return_value=archive):
        merged = cloud_backup.merge("test-device", "2026-12-02", cur_db)
        merged_again = cloud_backup.merge("test-device", "2026-12-02", cur_db)
    with closing(storage.connect(cur_db)) as dst:
        s = pack_storage.pack_summary(dst)
    out["云合并跳过旧备份的已核对/已标碎片批次，同秒补入较早批次仍保持保底顺序"] = (
        merged["packs"] == 2 and merged_again["packs"] == 0
        and (s["batch_count"], s["total"], s["pending_count"], s["heirloom_count"], s["spark_count"]) == (4, 77, 0, 1, 2))


def panel_checks(out, folder):
    db = folder / storage.DB_PATH.name
    frame = BLACK[:24, :48]
    shots_dir = paths.CAPTURES_DIR / "packs"
    qty = save_receipt_webp(frame, shots_dir)
    reward = save_receipt_webp(frame + 50, shots_dir)
    outside = paths.CAPTURES_DIR / "outside.webp"
    outside.write_bytes(paths.data_absolute(qty).read_bytes())
    with closing(storage.connect(db)) as conn:
        pending = pack_storage.insert_pack_batch(conn, None, "史詩", status="pending", qty_shot=qty, reward_shot=reward)
        shared = pack_storage.insert_pack_batch(conn, 1, "稀有", qty_shot=qty)
        unsafe = pack_storage.insert_pack_batch(conn, 1, "稀有", qty_shot="captures/packs/../outside.webp")
        for _ in range(19):
            pack_storage.insert_pack_batch(conn, 1, "史诗")
    with patch.dict(panel_app.app.config, DB=db, TESTING=True):
        client = panel_app.app.test_client()
        token = panel_app.app.config["TOKEN"]
        response = client.get("/packs")
        html = response.get_data(as_text=True)
        out["开箱页渲染 Evo 卡片、火花进度、筛选和原生弹窗，每页 20 批"] = (
            response.status_code == 200 and len(re.findall(r'id="pack-\d+"', html)) == 20
            and all(label in html for label in ("开箱 · Evo", "火花保底进度", "开箱概览", "箱型分类统计",
                                                "开箱记录", 'id="pack-manual-dialog"', 'id="pack-shot-dialog"',
                                                'href="/packs?pending=1"', 'href="/packs?page=2"')))
        toggle_links = re.findall(r'class="detail-toggle" href="([^"]+)"', html)
        out["详情链接保留普通导航，脚本原地更新表体和地址"] = (
            len(toggle_links) == 20 and all(url.startswith("/packs?open=") and "#" not in url for url in toggle_links)
            and all(code in html for code in ('fetch(link.href, { credentials: "same-origin" })',
                                             'querySelector(".packs-table tbody")',
                                             "table.tBodies[0].replaceWith(tbody)",
                                             'history.replaceState(null, "", link.href)')))
        html = client.get(f"/packs?type=epic&pending=1&open={pending}").get_data(as_text=True)
        out["箱型与待核对筛选可叠加，展开待核对记录能看两张截图和确认表单"] = (
            len(re.findall(r'id="pack-\d+"', html)) == 1
            and 'class="detail-row"' in html and "确认保存" in html
            and f'/packs/shot/{pending}/qty' in html and f'/packs/shot/{pending}/reward' in html)
        filtered_url = f"/packs?type={quote('史诗')}&amp;pending=1"
        out["收起链接和核对表单返回地址都没有跳转锚点"] = (
            f'class="detail-toggle" href="{filtered_url}" aria-expanded="true"' in html
            and html.count(f'name="next" value="{filtered_url}&amp;open={pending}"') == 2
            and not re.search(r'#pack-\d+', html))
        out["过大页码回到最后一页"] = (
            len(re.findall(r'id="pack-\d+"', client.get("/packs?page=999999999999999999999").text)) == 2)
        fields = {"quantity": "3", "pack_type": "", "custom_type": "活动箱", "next": "/packs?pending=1"}
        denied = client.post("/packs/manual", data=fields)
        manual = client.post("/packs/manual", data={**fields, "token": token})
        invalid = client.post("/packs/manual", data={**fields, "token": token, "quantity": "10000",
                                                     "next": "//another.host/packs"})
        out["手动补记检查 CSRF、数量范围和返回地址"] = (
            denied.status_code == 403 and manual.status_code == 302 and manual.location == "/packs?pending=1"
            and invalid.status_code == 302 and invalid.location == "/packs")
        edit = client.post(f"/packs/{pending}/edit", data={"quantity": "4", "pack_type": "LEGENDARY", "token": token})
        with closing(storage.connect(db)) as conn:
            rows, total = pack_storage.list_pack_batches(conn, "活动箱")
            row = pack_storage.get_pack_batch(conn, pending)
            out["补记生成手动已确认批次，编辑能确认原待核对记录"] = (
                total == 1 and rows[0]["source"] == "manual" and rows[0]["status"] == "confirmed"
                and rows[0]["app_version"] == storage.APP_VERSION == "0.8.5"
            and edit.status_code == 302 and (row["pack_type"], row["quantity"], row["status"]) == ("传说", 4, "confirmed"))
        with client.get(f"/packs/shot/{pending}/qty") as preview:
            out["凭证返回 WebP，越界路径和非法截图类型返回 404"] = (
                preview.status_code == 200 and preview.mimetype == "image/webp" and preview.data[8:12] == b"WEBP"
                and client.get(f"/packs/shot/{unsafe}/qty").status_code == 404
                and client.get(f"/packs/shot/{pending}/other").status_code == 404)
        deleted = client.post(f"/packs/{pending}/delete", data={"token": token})
        out["删除只清理无其他引用的截图，保留共用截图"] = (
            deleted.status_code == 302 and paths.data_absolute(qty).is_file()
            and not paths.data_absolute(reward).exists()
            and client.get(f"/packs/shot/{pending}/qty").status_code == 404)
        client.post(f"/packs/{shared}/delete", data={"token": token})
        client.post(f"/packs/{unsafe}/delete", data={"token": token})
        out["最后一条引用删除后清理 WebP，越界文件不被删除"] = (
            not paths.data_absolute(qty).exists() and outside.is_file())

        fields = {"quantity": "2", "pack_type": "稀有", "heirloom": "1", "token": token, "next": "/packs?heirloom=1"}
        manual = client.post("/packs/manual", data=fields)
        with closing(storage.connect(db)) as conn:
            rows, count = pack_storage.list_pack_batches(conn, only_heirloom=True)
            drop = rows[0]["batch_id"]
        html = client.get("/packs?heirloom=1&pending=1").text
        out["手动标记生效，传家宝单独筛选并标出红色行、碎片徽标与重置说明"] = (
            manual.status_code == 302 and manual.location == "/packs?heirloom=1" and count == 1
            and re.findall(r'id="pack-(\d+)"', html) == [str(drop)]
            and all(label in html for label in ('class="pack-row heirloom"', '<span class="tag-heirloom">传家宝碎片</span>',
                                                '已出 1 次传家宝', '后已重置保底 · 历史累计常规箱',
                                                'href="/packs?heirloom=1" class="on"')))
        html = client.get(f"/packs?heirloom=1&open={drop}").text
        out["详情表单预勾选碎片，手动表单的同一选项默认不勾选"] = (
            html.count('name="heirloom" value="1"') == 2 and html.count('name="heirloom" value="1" checked') == 1)
        edit = client.post(f"/packs/{drop}/edit", data={key: value for key, value in fields.items() if key != "heirloom"})
        out["详情取消勾选后从传家宝筛选消失"] = (
            edit.status_code == 302 and "没有符合条件的开箱记录" in client.get(edit.location).text)
        edit = client.post(f"/packs/{drop}/edit", data=fields)
        out["详情重新勾选立即恢复传家宝标记"] = (
            edit.status_code == 302 and f'id="pack-{drop}"' in client.get(edit.location).text)

        out["开箱页沿用面板的防嵌入、安全响应头和本机访问检查"] = (
            response.headers.get("X-Frame-Options") == "DENY"
            and response.headers.get("Content-Security-Policy") == "frame-ancestors 'none'"
            and response.headers.get("X-Content-Type-Options") == "nosniff"
            and response.headers.get("Referrer-Policy") == "no-referrer"
            and client.get("/packs", headers={"Host": "other.example"}).status_code == 403
            and client.get("/packs", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
            and client.post("/packs/manual", data=fields,
                            headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
            and client.post(f"/packs/{drop}/edit", data={**fields, "token": "错"}).status_code == 403
            and client.post(f"/packs/{drop}/delete").status_code == 403)

        label = '<pack data-label="纪念箱">'
        with closing(storage.connect(db)) as conn:
            escaped = pack_storage.insert_pack_batch(conn, 1, label, qty_shot=save_receipt_webp(frame, shots_dir))
        html = client.get(f"/packs?open={escaped}").text
        out["自定义箱型在列表和详情中经过 HTML 转义"] = (
            "&lt;pack data-label=&#34;纪念箱&#34;&gt;" in html and label not in html)
        source_shots = folder / "source-captures"
        source_receipt = save_receipt_webp(frame, source_shots / "packs")
        with closing(storage.connect(db)) as conn:
            source_batch = pack_storage.insert_pack_batch(conn, 1, "稀有", qty_shot=source_receipt)
            malformed = pack_storage.insert_pack_batch(conn, 1, "稀有", qty_shot=b"captures/packs/invalid.webp")
        with patch.object(paths, "CAPTURES_DIR", source_shots):
            with client.get(f"/packs/shot/{escaped}/qty") as installed, \
                 client.get(f"/packs/shot/{source_batch}/qty") as source:
                out["源码指定截图目录时，两处开箱凭证都可读取并收到安全响应头"] = (
                    installed.status_code == source.status_code == 200
                    and installed.headers.get("X-Content-Type-Options") == "nosniff"
                    and source.headers.get("X-Frame-Options") == "DENY")
        out["备份中非文本的凭证路径不可读取或删除对应文件"] = (
            client.get(f"/packs/shot/{malformed}/qty").status_code == 404
            and client.post(f"/packs/{malformed}/delete", data={"token": token}).status_code == 302)


def main():
    print("开箱库升级、保底、备份合并和面板安全")
    out = {}
    folder = paths.DATA_DIR / "pack-panel-tests"
    folder.mkdir()
    storage_checks(out, folder)
    pity_checks(out, folder)
    merge_overlap_checks(out, folder)
    panel_checks(out, folder)
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
