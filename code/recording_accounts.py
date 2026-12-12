"""录像按游戏账号隔离与归属认领：把多账号录像归属逻辑从 panel_recordings.py 抽离为独立模块。

规则：
- 新录像 sidecar 只写账号标签和指纹前 12 位短摘要 不写明文 ID 也不写完整指纹 高光剪辑自动继承
- 历史录像先按指纹对齐 再按同库对局归属 最后按无歧义的名字回退 别库录像不混显
- 多账号视图下选中具体账号时严格只看该账号，未归属录像单独归入「未归属」（?unowned=1）并提供一键认领回写 sidecar。
- 硬盘上限（recording_limit_gb）仍按整机录像目录统一管理，不按账号拆算。
"""

from pathlib import Path

import highlights
import recorder
import storage


def build_account_meta(account_id=None, *, identity=None, player_name=None, db_name=None):
    """构造可安全写入录像 sidecar .json 的脱敏账号信息（不含原始平台 ID 与本机路径）。"""
    out = {}
    if isinstance(account_id, int):
        out["id"] = account_id
    if identity is not None:
        platform = getattr(identity, "platform", None) if not isinstance(identity, dict) else identity.get("platform")
        if platform in ("steam", "ea"):
            out["platform"] = platform
        # 只写指纹前 12 位 旧录像完整值读取时仍兼容
        ident_key = getattr(identity, "identity_key", None) if not isinstance(identity, dict) else identity.get("identity_key")
        if isinstance(ident_key, str) and ":" in ident_key:
            digest = ident_key.split(":", 1)[1]
            if len(digest) >= 12:
                out["identity_short"] = digest[:12]
    if isinstance(player_name, str) and player_name.strip():
        out["player_name"] = player_name.strip()
    if isinstance(db_name, str) and db_name.strip():
        out["evo_db"] = Path(db_name).name
    return out or None


def extract_sidecar_account(meta):
    """从录像 sidecar .json 读取脱敏账号信息，兼容 match.account 与顶层 account。"""
    if not isinstance(meta, dict):
        return None
    raw = (meta.get("match") or {}).get("account")
    if not isinstance(raw, dict):
        raw = meta.get("account")
    if not isinstance(raw, dict):
        return None
    out = {}
    if type(raw.get("id")) is int:
        out["id"] = raw["id"]
    if raw.get("platform") in ("steam", "ea"):
        out["platform"] = raw["platform"]
    ident_key = raw.get("identity_key")
    if isinstance(ident_key, str) and ":" in ident_key:
        out["identity_key"] = ident_key
    short = raw.get("identity_short")
    if isinstance(short, str) and len(short) == 12 and all(c in "0123456789abcdef" for c in short.lower()):
        out["identity_short"] = short.lower()
    player_name = raw.get("player_name")
    if isinstance(player_name, str) and player_name.strip():
        out["player_name"] = player_name.strip()
    evo_db = raw.get("evo_db")
    if isinstance(evo_db, str) and evo_db.strip():
        out["evo_db"] = Path(evo_db).name
    return out or None


class AccountResolver:
    """将磁盘上的录像卡片解析为当前 Evo 账户数据库中的 (account_id, is_foreign)。"""

    def __init__(self, accounts, *, db_name=None, isolated=False):
        self.db_name = Path(db_name).name if db_name else None
        # isolated 由面板显式传入 为真时对不上归属的无标记录像按外部处理
        self.isolated = bool(isolated)
        self.valid_ids = {a["id"] for a in accounts}
        self.ident_to_acct = {}
        self.ident_short_to_acct = {}
        self.name_to_accts = {}
        for acct in accounts:
            aid = acct["id"]
            for ident in acct.get("identities") or ():
                key = ident.get("identity_key")
                if key:
                    self.ident_to_acct[key] = aid
                    digest = key.split(":", 1)[1] if ":" in key else key
                    short = digest[:12]
                    # 短摘要撞多个账号记冲突 不猜
                    if short in self.ident_short_to_acct and self.ident_short_to_acct[short] != aid:
                        self.ident_short_to_acct.pop(short)
                        self.ident_short_to_acct[short] = None
                    elif short not in self.ident_short_to_acct:
                        self.ident_short_to_acct[short] = aid
            for raw in acct.get("raw") or ():
                nk = storage.name_key(raw)
                if nk:
                    self.name_to_accts.setdefault(nk, set()).add(aid)

    def resolve_item(self, item):
        """返回 (account_id | None, is_foreign: bool)。
        is_foreign=True 表示该录像明确带有其他 Evo 账户/未登记平台身份标记，应从当前 Evo 账户隐藏。"""
        side = item.get("sidecar_account")
        match_acct = item.get("match_account")

        # 隔离库视图先看 evo_db 标记 不是本库直接判外部 主库仍按身份优先
        if self.isolated and isinstance(side, dict) and side.get("evo_db") and self.db_name and side["evo_db"] != self.db_name:
            return None, True

        # 1 按平台指纹匹配 旧录像完整值 新录像短摘要
        if isinstance(side, dict) and (side.get("identity_key") or side.get("identity_short")):
            if side.get("identity_key"):
                matched = self.ident_to_acct.get(side["identity_key"])
            else:
                matched = self.ident_short_to_acct.get(side["identity_short"])
            if matched is not None:
                return matched, False
            # 带有明确平台身份但不在当前 Evo 库：若同库正好对上战绩则归战绩，否则判为外部账户录像
            if isinstance(match_acct, dict) and match_acct.get("account_id") in self.valid_ids:
                return match_acct["account_id"], False
            return None, True

        # 2. 若 sidecar 明确标记了另一个 Evo 账户数据库文件，判为外部录像
        if isinstance(side, dict) and side.get("evo_db") and self.db_name and side["evo_db"] != self.db_name:
            return None, True

        # 3. 同库对局匹配（attach_matches）自带的 account_id（自动归属老录像）
        if isinstance(match_acct, dict) and match_acct.get("account_id") in self.valid_ids:
            return match_acct["account_id"], False

        # 4. sidecar 里的本地 account_id（仅限同库或无 evo_db 标记的记录）
        if isinstance(side, dict) and side.get("id") in self.valid_ids:
            return side["id"], False

        # 5. 无歧义的 player_name 回退（若多个账号同名则绝不猜错，留给未归属）
        for raw_name in (
            match_acct.get("player_name") if isinstance(match_acct, dict) else None,
            side.get("player_name") if isinstance(side, dict) else None,
        ):
            if raw_name:
                candidates = self.name_to_accts.get(storage.name_key(raw_name), set())
                if len(candidates) == 1:
                    return next(iter(candidates)), False
        return None, self.isolated

    def resolve_card(self, card):
        """整局卡片若主文件没归属，再检查其高光片段，取首个确定归属。"""
        acct_id, foreign = self.resolve_item(card)
        if acct_id is not None or foreign:
            return acct_id, foreign
        for clip in card.get("clips") or ():
            cid, cforeign = self.resolve_item(clip)
            if cid is not None or cforeign:
                return cid, cforeign
        return None, False


def filter_cards_for_view(cards, view, *, db_name=None, only_unowned=False, isolated=False):
    """按当前 Evo 账户与侧边栏游戏账号视图过滤录像卡片。

    返回 (filtered_cards, unowned_count, unowned_group_ids)：
    - 明确属于其他 Evo 账户的录像（is_foreign）始终隐藏。
    - 多账号下选中具体账号时（view["account_id"] 非空），严格只看该账号，未归属录像绝不串入。
    - 单账号或「全部游戏账号」时保留未归属列表可见，同时统计未归属数量方便一键认领。
    """
    accounts = view.get("accounts") or []
    resolver = AccountResolver(accounts, db_name=db_name, isolated=isolated)
    visible = []
    unowned = []
    for card in cards:
        acct_id, foreign = resolver.resolve_card(card)
        card["account_id"] = acct_id
        card["foreign_account"] = foreign
        if foreign:
            continue
        visible.append(card)
        if acct_id is None:
            unowned.append(card)

    unowned_ids = [c["group"] for c in unowned]
    unowned_count = len(unowned) if accounts else 0

    if only_unowned and accounts:
        return unowned, unowned_count, unowned_ids

    target_id = view.get("account_id")
    if target_id is not None:
        return [c for c in visible if c["account_id"] == target_id], unowned_count, unowned_ids

    return visible, unowned_count, unowned_ids


def _meta_claimable(meta, resolver, db_name, target_id=None):
    """锁内复核 sidecar 是否仍可认领 命中他号或别库标记不覆盖 无 resolver 时失败关闭"""
    if resolver is None:
        return False
    side = extract_sidecar_account(meta)
    if not isinstance(side, dict):
        return True
    if side.get("identity_key"):
        mapped = resolver.ident_to_acct.get(side["identity_key"])
        if mapped is None or (target_id is not None and mapped != target_id):
            return False
    if side.get("identity_short"):
        mapped = resolver.ident_short_to_acct.get(side["identity_short"])
        if mapped is None or (target_id is not None and mapped != target_id):
            return False
    if side.get("evo_db") and db_name and side["evo_db"] != Path(db_name).name:
        return False
    return not (side.get("id") is not None and side["id"] in resolver.valid_ids)


def claim_groups(group_ids, target_account, *, folder, db_name=None, resolve_group_files, resolver=None):
    """认领整组录像 逐组在库锁内复核 任一文件不可认领整组跳过"""
    if not group_ids or target_account is None:
        return 0
    idents = target_account.get("identities") or []
    first_ident = idents[0] if idents else None
    meta_acct = build_account_meta(
        target_account["id"],
        identity=first_ident,
        player_name=target_account.get("name"),
        db_name=db_name,
    )
    if meta_acct is None:
        return 0
    claimed = 0
    for gid in dict.fromkeys(group_ids):
        videos = resolve_group_files(gid)
        if not videos:
            continue
        with recorder.library_lock(videos[0]):
            metas = []
            for video in videos:
                meta = highlights.read_meta(video)
                if not isinstance(meta, dict):
                    meta = {"version": 1, "video": Path(video).name, "match": {}}
                if not _meta_claimable(meta, resolver, db_name, target_account["id"]):
                    metas = None
                    break
                metas.append((video, meta))
            if metas is None:
                continue
            for video, meta in metas:
                match_section = meta.get("match")
                if not isinstance(match_section, dict):
                    match_section = {}
                    meta["match"] = match_section
                match_section["account"] = dict(meta_acct)
                recorder.write_sidecar(video, meta)
            claimed += 1
    return claimed
