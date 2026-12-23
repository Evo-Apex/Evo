"""开箱库存池、活动名称和历史流水汇总。"""

from contextlib import closing

from fake_game import report

import pack_storage
import storage


def main():
    print("开箱库存池和活动名称")
    out = {}
    pool = pack_storage.pack_pool_key
    out["同一主题包、精通包的三语别名共用库存，不同包各自计数"] = (
        pool("恶灵组合包") == pool("惡靈組合包") == pool("Wraith Pack") == "thematic_wraith"
        and pool("动力小子组合包") == pool("Octane Pack") == "thematic_octane"
        and pool("R-301 卡宾枪") == pool("R-301 Carbine Pack") != pool("30-30"))
    for kind, labels in (
        ("稀有", ("APEX组合包", "APEX PACK", "APEX PACKS", "APEX組合包")),
        ("史诗", ("史诗级组合包", "史詩級組合包", "Epic Apex Pack", "Epic Apex Packs")),
        ("传说", ("传说级组合包", "傳說級組合包", "Legendary Apex Pack", "Legendary Apex Packs")),
    ):
        out[f"{kind}的简繁英和复数别名共用库存"] = {pool(label) for label in labels} == {pool(kind)}
    out["未知库存池只去空格和统一大小写"] = pool(" Test 自定义 2 ") == "TEST自定义2"
    normalize = pack_storage.normalize_pack_type
    out["中文相邻空格归一，保留英文词间空格和目录展示名"] = (
        pack_storage.match_pack_label("7 周年纪念") == normalize("7周年纪念") == "7周年纪念"
        and normalize("A 计划 2 号") == "A计划2号"
        and normalize("Apex Legends") == "Apex Legends" and normalize("7th Anniversary") == "7th Anniversary"
        and pack_storage.pack_group("Apex激流") == pack_storage.pack_group("Apex 激流") == "Apex 激流")
    with closing(storage.connect(":memory:")) as conn:
        for label in ("7 周年纪念", "7周年纪念"):
            pack_storage.insert_pack_batch(conn, 2, label)
        out["新流水写入统一活动名"] = (
            [row[0] for row in conn.execute("SELECT pack_type FROM pack_batches")] == ["7周年纪念"] * 2)
        old = conn.execute("""
            INSERT INTO pack_batches (recorded_at, quantity, pack_type) VALUES ('2026-12-12', 3, '7 周年纪念')
        """).lastrowid
        conn.execute("INSERT INTO pack_type_counts VALUES ('7 周年纪念', 3, 0)")
        pack_storage.insert_pack_batch(conn, 1, "7 周年纪念", status="pending")
        before = pack_storage.pack_summary(conn)
        pack_storage.rebuild_pack_type_counts(conn)
        out["历史分桶在查询、按账号筛选和重算时合并，待核对不累计"] = (
            before == pack_storage.pack_summary(conn, only_unowned=True) == pack_storage.pack_summary(conn)
            and before["type_counts"] == [{"pack_type": "7周年纪念", "total": 7, "counts_for_spark": 0}]
            and [tuple(row) for row in conn.execute("SELECT * FROM pack_type_counts")] == [("7周年纪念", 7, 0)]
            and pack_storage.list_pack_batches(conn, "7周年纪念")[1] == 4)
        pack_storage.update_pack_batch(conn, old, 1, "7周年纪念")
        out["重算后编辑旧流水扣回归一化的桶"] = (
            [tuple(row) for row in conn.execute("SELECT * FROM pack_type_counts")] == [("7周年纪念", 5, 0)])
    return report(out)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
