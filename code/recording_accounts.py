"""录像按游戏账号隔离与归属认领 从 panel_recordings 抽离多账号录像归属逻辑

规则
- 新录像 sidecar 只写账号标签和指纹前 12 位短摘要 不写明文 ID 也不写完整指纹
- 历史录像先按指纹对齐 再按同库对局归属 最后按无歧义的名字回退 别库录像不混显
- 删除自家游戏账号或关闭平台识别后 同库旧录像转回未归属或按账号编号继续归属 不被隐藏为外部录像
- 认领绝不覆盖已损坏但仍存在的 .json 文件 避免丢掉原事件和剪辑信息
- 硬盘上限仍按整机录像目录统一管理 不按账号拆算
"""

from pathlib import Path
import threading

import game_accounts
import highlights
import recorder
import storage

_RESOLVER_LOCK = threading.Lock()
_RESOLVER_CACHE = {}
_RESOLVER_MAX = 8


def build_account_meta(account_id=None, *, identity=None, player_name=None, db_name=None):
    """构造可安全写入录像 sidecar 的脱敏账号信息 不含原始平台 ID 与本机路径"""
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
    """从录像 sidecar 读取脱敏账号信息 兼容 match.account 与顶层 account"""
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
    """将磁盘上的录像卡片解析为当前数据库中的 account_id 与 is_foreign"""

    def __init__(self, accounts, *, db_name=None, isolated=False):
        self.db_name = Path(db_name).name if db_name else None
        # isolated 为真时对不上归属的无标记录像按外部处理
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
                        self.ident_short_to_acct[short] = None
                    elif short not in self.ident_short_to_acct:
                        self.ident_short_to_acct[short] = aid
            for raw in acct.get("raw") or ():
                nk = storage.name_key(raw)
                if nk:
                    self.name_to_accts.setdefault(nk, set()).add(aid)

    def _same_db(self, side):
        return bool(isinstance(side, dict) and side.get("evo_db") and self.db_name and side["evo_db"] == self.db_name)

    def _other_db(self, side):
        return bool(isinstance(side, dict) and side.get("evo_db") and self.db_name and side["evo_db"] != self.db_name)

    def resolve_item(self, item):
        """返回 account_id 或 None 与 is_foreign 标记 is_foreign 为真时向当前库隐藏"""
        side = item.get("sidecar_account")
        match_acct = item.get("match_account")

        # 1 明确标记为其他数据库文件的录像始终按外部隐藏
        if self._other_db(side):
            return None, True

        # 2 按平台指纹匹配 旧录像完整值 新录像短摘要
        if isinstance(side, dict) and (side.get("identity_key") or side.get("identity_short")):
            if side.get("identity_key"):
                matched = self.ident_to_acct.get(side["identity_key"])
            else:
                matched = self.ident_short_to_acct.get(side["identity_short"])
            if matched is not None:
                return matched, False
            if isinstance(match_acct, dict) and match_acct.get("account_id") in self.valid_ids:
                return match_acct["account_id"], False
            # 属于本库但账号已被删或平台绑定已清空 走下方编号与名字回退 未命中则归为未归属而非外部
            if not self._same_db(side) and (self.isolated or side.get("evo_db")):
                return None, True

        # 3 同库对局匹配自带的 account_id
        if isinstance(match_acct, dict) and match_acct.get("account_id") in self.valid_ids:
            return match_acct["account_id"], False

        # 4 sidecar 里的本地 account_id 仅限同库或无 evo_db 标记
        if isinstance(side, dict) and side.get("id") in self.valid_ids:
            return side["id"], False

        # sidecar 明确指向已删除的本地账号时不再按名字回退 防止同名幸存账号吞并旧录像
        if isinstance(side, dict) and side.get("id") is not None:
            if self._same_db(side):
                return None, False
            if not self.isolated and not side.get("evo_db") and not (
                side.get("identity_key") or side.get("identity_short")
            ):
                return None, False
            return None, True

        # 5 无歧义的 player_name 回退 同名多号绝不猜测
        for raw_name in (
            match_acct.get("player_name") if isinstance(match_acct, dict) else None,
            side.get("player_name") if isinstance(side, dict) else None,
        ):
            if raw_name:
                candidates = self.name_to_accts.get(storage.name_key(raw_name), set())
                if len(candidates) == 1:
                    return next(iter(candidates)), False

        # 带有未知库指纹标记且全未命中时按外部隐藏 本库已删账号录像按未归属显示便于认领或清理
        if isinstance(side, dict) and (side.get("identity_key") or side.get("identity_short")):
            if self._same_db(side):
                return None, False
            return None, True
        return None, self.isolated

    def resolve_card(self, card):
        """整局卡片若主文件没归属 再检查高光片段取首个确定归属"""
        acct_id, foreign = self.resolve_item(card)
        if acct_id is not None or foreign:
            return acct_id, foreign
        for clip in card.get("clips") or ():
            cid, cforeign = self.resolve_item(clip)
            if cid is not None or cforeign:
                return cid, cforeign
        return None, False


def cached_resolver(conn, accounts, *, db_name=None, isolated=False):
    """按数据库变更指纹缓存 AccountResolver 减少缩略图和视频流高频请求的重复构建"""
    stamp = game_accounts.db_change_stamp(conn) if conn is not None else None
    key = (stamp, Path(db_name).name if db_name else None, bool(isolated)) if stamp is not None else None
    if key is not None:
        with _RESOLVER_LOCK:
            hit = _RESOLVER_CACHE.get(key)
        if hit is not None:
            return hit
    resolver = AccountResolver(accounts, db_name=db_name, isolated=isolated)
    if key is not None:
        with _RESOLVER_LOCK:
            if len(_RESOLVER_CACHE) >= _RESOLVER_MAX:
                _RESOLVER_CACHE.pop(next(iter(_RESOLVER_CACHE)))
            _RESOLVER_CACHE[key] = resolver
    return resolver


def resolve_single_video(video, resolver, *, match_lookup=None):
    """单文件快速归属判定 最多读本文件与母片 sidecar 无须全目录扫描"""
    path = Path(video)
    meta = highlights.read_meta(path)
    side = extract_sidecar_account(meta)
    if side is None and highlights.is_clip(meta):
        try:
            full = recorder.group_path(path, meta)
        except Exception:  # noqa: BLE001 sidecar 异常时跳过母片回退
            full = path
        if full != path and full.is_file():
            side = extract_sidecar_account(highlights.read_meta(full))
    acct_id, foreign = resolver.resolve_item({"sidecar_account": side, "match_account": None})
    if acct_id is not None or foreign:
        return acct_id, foreign
    if callable(match_lookup):
        match_acct = match_lookup(path, meta)
        if match_acct is not None:
            return resolver.resolve_item({"sidecar_account": side, "match_account": match_acct})
    return acct_id, foreign


def filter_cards_for_view(cards, view, *, db_name=None, only_unowned=False, isolated=False, conn=None):
    """按当前游戏账号视图过滤录像卡片 返回过滤后卡片 未归属数量和未归属组编号"""
    accounts = view.get("accounts") or []
    resolver = cached_resolver(conn, accounts, db_name=db_name, isolated=isolated)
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
    cur_db = Path(db_name).name if db_name else None
    if side.get("evo_db") and cur_db and side["evo_db"] != cur_db:
        return False
    same_db = bool(side.get("evo_db") and cur_db and side["evo_db"] == cur_db)
    if side.get("identity_key"):
        mapped = resolver.ident_to_acct.get(side["identity_key"])
        if mapped is not None:
            if target_id is None or mapped != target_id:
                return False
        elif not same_db:
            return False
    if side.get("identity_short"):
        mapped = resolver.ident_short_to_acct.get(side["identity_short"])
        if mapped is not None:
            if target_id is None or mapped != target_id:
                return False
        elif not same_db:
            return False
    return not (side.get("id") is not None and side["id"] in resolver.valid_ids)


def claim_groups(group_ids, target_account, *, folder, db_name=None, resolve_group_files, resolver=None,
                 skipped_out=None):
    """认领整组录像 逐组在库锁内复核 已损坏但存在的 sidecar 绝不覆写"""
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
            corrupt = False
            for video in videos:
                sidecar_path = Path(video).with_suffix(".json")
                meta = highlights.read_meta(video)
                if not isinstance(meta, dict):
                    # 磁盘上已有 .json 但读不出或损坏时绝不覆写 保护原事件和剪辑信息
                    if sidecar_path.exists():
                        corrupt = True
                        metas = None
                        break
                    meta = {"version": 1, "video": Path(video).name, "match": {}}
                if not _meta_claimable(meta, resolver, db_name, target_account["id"]):
                    metas = None
                    break
                metas.append((video, meta))
            if metas is None:
                if corrupt and isinstance(skipped_out, list):
                    skipped_out.append(gid)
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
