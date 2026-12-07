"""家園工坊：決定下一步做什麼。只看「棋盤上有什麼、訂單要什麼」，不碰畫面。

規則來自她寫的玩法流程和問卷答案（2026-12-07）：
  1. 有訂單可以交就交（按「完成」）。
  2. 先解鎖：蜘蛛網底下的棋子，拿一個一樣的拖上去合成就解開。
  3. 只合到訂單要的等級，不多合；家園幣、體力瓶合到 5 級再用。
  4. 生產前棋盤至少留 2 格空；生一個合一個，不一次按滿。
  5. 照 CP 值（訂單家園幣 ÷ 還要花的體力）決定先做哪張單。
  6. 棋盤滿了：先放倉庫；倉庫也滿就合「其他訂單要的、等級比較高」的；
     還是沒空間就停下來通知（要丟東西一定要問她）。
  7. 不刪除、不賣、不花鑽石、不加速。生產器不拿來合成（會改變它生什麼，要她決定）。

每次只回傳一個動作，做完重新看畫面再決定下一個。
"""
from dataclasses import dataclass, field

import workshop_data as wd

MIN_FREE = 2            # 生產前至少留幾格空
BOTTLE_USE_BELOW = 30   # 體力低於這個才用終極體力瓶（體力上限 200，太早用會溢出浪費）
ENERGY_NEAR_FULL = 190  # 體力到這裡就先生產：滿了之後回的體力會浪費（上限 200）


@dataclass
class Piece:
    rc: tuple
    name: str = None
    level: int = None
    web: bool = False       # 蜘蛛網底下：只能當合成目標，不能拖
    gen: bool = False       # 右下角有閃電

    @property
    def kind(self):
        return wd.lookup(self.name, self.level) if self.name else None

    @property
    def key(self):
        k = self.kind
        if k:
            return (k.chain, k.level)
        return (self.name, self.level) if self.name else None

    @property
    def movable(self):
        return not self.web


@dataclass
class Act:
    kind: str               # tap / use（點兩下）/ drag / store（拖進倉庫）/ reward（獎勵區）/ wait / stop
    why: str
    at: tuple = None        # 格子 (r, c) 或畫面座標
    to: tuple = None        # 拖曳目標格
    order: object = None
    detail: dict = field(default_factory=dict)


def _neighbors(rc):
    r, c = rc
    return [(r + dr, c + dc) for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1))]


def items_of(pieces):
    """認得名字、不是生產器的棋子。"""
    return {rc: p for rc, p in pieces.items() if not p.gen and p.kind is not None}


def allocate(orders, items):
    """把棋盤上現成的（等級剛好、沒被蜘蛛網蓋住）分給訂單，家園幣多的單先拿。

    同一張單要兩個一樣的東西也算得對（一個棋子只分給一個位置）。
    回傳 ({id(訂單): [分到的格子或 None, ...]}, 所有被分走的格子)。
    CP 估價、合成、生產都用這同一份分配，才不會這邊算有、那邊又拿去合。
    """
    taken, alloc = set(), {}
    for o in sorted(orders, key=lambda o: -o.reward):
        got = []
        for need in o.needs:
            k = need.kind
            rc = None
            if k:
                for p in items.values():
                    if p.rc not in taken and not p.web and p.key == (k.chain, k.level):
                        rc = p.rc
                        break
            if rc:
                taken.add(rc)
            got.append(rc)
        alloc[id(o)] = got
    return alloc, taken


def order_cost(order, items, gens, reserved=(), got=None):
    """這張單還要花幾點體力。做不出來回傳 None。

    已經分到現貨的位置不用花；缺的，同一條鏈裡沒被分走的低級品都算進去
    （一個 N 級 = 2^(N-1) 個 1 級）。
    """
    total = 0.0
    used = set(reserved)
    got = got or [None] * len(order.needs)
    for need, have_rc in zip(order.needs, got):
        if have_rc:
            continue
        k = need.kind
        if k is None:
            return None
        want = wd.units(k.level)
        have = 0
        for p in sorted(items.values(), key=lambda p: -(p.level or 0)):
            pk = p.kind
            if p.rc in used or pk.chain != k.chain or pk.level >= k.level:
                continue
            if have + wd.units(pk.level) <= want:
                have += wd.units(pk.level)
                used.add(p.rc)
            if have >= want:
                break
        miss = want - have
        if miss <= 0:
            continue
        src = best_generator(k.chain, gens)
        if src is None:
            return None
        total += miss * (wd.BYPRODUCT_COST if src[1] else 1)
    return total


def best_generator(chain, gens):
    """棋盤上能生這條鏈的生產器：(格子, 是不是副產物)。主產物優先、等級高優先。"""
    best = None
    for gen_chain, from_level, by in wd.producers(chain):
        for p in gens:
            k = p.kind
            if k and k.chain == gen_chain and k.level >= from_level and not p.web:
                cand = (by, -k.level, p.rc)
                if best is None or cand < best:
                    best = cand
    return (best[2], best[0]) if best else None


def ranked_orders(orders, items, gens, alloc, reserved):
    """依 CP 值排序：(cp, cost, order)。做不出來的排最後、cp = 0。"""
    out = []
    for o in orders:
        cost = order_cost(o, items, gens, reserved, alloc.get(id(o)))
        if cost is None:
            out.append((0.0, None, o))
        else:
            out.append((o.reward / max(cost, 0.5), cost, o))
    out.sort(key=lambda t: -t[0])
    return out


def _pairs(pieces, key):
    """同一種（鏈 + 等級）的棋子。"""
    return [p for p in pieces.values() if p.key == key]


def _target_order(a, b, wood):
    """兩個一樣的棋子合成時，誰當目標：蜘蛛網優先，再來是靠木板的（合在旁邊才會解鎖）。"""
    def score(p):
        return (p.web, any(n in wood for n in _neighbors(p.rc)))
    return (a, b) if score(b) >= score(a) else (b, a)


def plan(pieces, empties, wood, orders, energy, *, warehouse_full=False,
         reward_waiting=False, can_generate=True, selected=None):
    """回傳下一個動作。

    pieces：{(r, c): Piece}，只放認得出名字的棋子（還沒認的先別放）
    empties：空格清單；wood：木板格集合
    orders：訂單，needs 已經點過圖鑑、知道名字和等級
    """
    free = len(empties)
    items = items_of(pieces)
    gens = [p for p in pieces.values() if p.gen and p.kind is not None]

    # 1. 能交的單：訂單列會出現「完成」
    for o in orders:
        if o.done_at:
            return Act("tap", f"訂單 +{o.reward} 可以交了，按完成", at=o.done_at, order=o)

    # 每張單已經湊齊的現貨先分好，分走的不准拿去合成、用掉或放倉庫
    alloc, reserved = allocate(orders, items)

    def mergeable(p):
        k = p.kind
        return k is not None and k.kind in ("item", "use") and not k.is_max

    # 2. 家園幣合到 5 級就收；終極體力瓶體力低才用
    for p in items.values():
        k = p.kind
        if not p.movable or p.rc in reserved:
            continue
        if k.chain == "家園幣" and k.is_max:
            return Act("use", "一堆家園幣，點兩下收進帳", at=p.rc)
        if k.chain == "體力瓶" and k.is_max and energy is not None \
                and energy < BOTTLE_USE_BELOW:
            return Act("use", f"體力剩 {energy}，用終極體力瓶", at=p.rc)

    # 3. 解鎖：蜘蛛網底下的棋子，有一樣的就拖上去（她說解鎖優先，就算訂單沒要這一級）
    for p in items.values():
        if not p.web or not mergeable(p):
            continue
        for q in _pairs(items, p.key):
            if q.rc != p.rc and q.movable and q.rc not in reserved:
                return Act("drag", f"解鎖：把 {q.name}({q.level}) 拖到蜘蛛網上的同款",
                           at=q.rc, to=p.rc)

    # 4. 照 CP 值做單：還沒分到現貨的位置，從同一條鏈最接近的等級往上合
    ranked = ranked_orders(orders, items, gens, alloc, reserved)
    for cp, cost, o in ranked:
        for need, got in zip(o.needs, alloc[id(o)]):
            if got or not need.kind:
                continue
            act = _merge_toward(items, need.kind, reserved, wood)
            if act:
                act.order = o
                return act

    # 體力快滿：先生產再做免費的事。她第一次試跑體力整場停在 200，
    # 因為開箱子一直跑出家園幣、瓶子可以合，永遠輪不到生產
    near_full = energy is not None and energy >= ENERGY_NEAR_FULL
    if near_full and can_generate:
        act = _generate(ranked, alloc, gens, pieces, free, energy, selected)
        if act:
            return act

    # 5. 家園幣、體力瓶往 5 級合
    for chain in ("家園幣", "體力瓶"):
        for lv in range(1, 5):
            same = [p for p in items.values() if p.kind.chain == chain and p.kind.level == lv
                    and p.rc not in reserved]
            mov = [p for p in same if p.movable]
            if len(same) >= 2 and mov:
                a, b = _pick_pair(same, wood)
                if a and b:
                    return Act("drag", f"{chain} {lv} 級兩個合成一個", at=a.rc, to=b.rc)

    # 6. 獎勵區有東西、棋盤有空間就拿出來
    if reward_waiting and free > MIN_FREE:
        return Act("reward", "獎勵區有東西，拿到棋盤上")

    # 7. 體力箱、存錢筒、寶箱：不花體力，點了出東西
    if free > MIN_FREE:
        for p in items.values():
            if p.kind.kind == "box" and p.movable and p.rc not in reserved:
                return Act("use", f"點{p.name}拿東西（不花體力）", at=p.rc)

    # 8. 生產：CP 最高、還缺東西的單
    if can_generate:
        act = _generate(ranked, alloc, gens, pieces, free, energy, selected)
        if act:
            return act

    # 9. 騰空間
    if free < MIN_FREE:
        if not warehouse_full:
            victim = _store_candidate(items, orders, reserved)
            if victim:
                return Act("store", f"棋盤快滿了，把用不到的 {victim.name} 放進倉庫",
                           at=victim.rc)
        act = _space_merge(items, orders, reserved, wood)
        if act:
            return act
        return Act("stop", "棋盤滿了、倉庫也滿了，要丟東西才能繼續，等你決定",
                   detail={"need_discard": True})

    if not orders:
        return Act("wait", "看不到訂單")
    if all(c is None for _, c, _ in ranked):
        return Act("stop", "訂單要的東西棋盤上的生產器都做不出來（可能被蜘蛛網蓋住）",
                   detail={"blocked": True})
    return Act("wait", "沒事可做")


def _generate(ranked, alloc, gens, pieces, free, energy, selected):
    """CP 最高、還缺東西的單，點它的生產器。空間不夠回傳 None（先騰空間）。"""
    for cp, cost, o in ranked:
        if cost is None or cost <= 0:
            continue
        src = _generator_for(o, alloc[id(o)], gens)
        if src is None:
            continue
        if free < MIN_FREE:
            return None                                # 先騰空間
        if energy is not None and energy < 1:
            # at：點這個生產器會跳體力視窗，可能有免費體力可以領
            return Act("stop", "體力用完了", at=src, detail={"energy": True})
        gen = pieces[src]
        return Act("tap", f"點 {gen.name} 生產（訂單 +{o.reward}，CP {cp:.1f}）",
                   at=src, order=o, detail={"generate": True,
                                            "double": selected != src})
    return None


def _pick_pair(same, wood):
    mov = [p for p in same if p.movable]
    for a in mov:
        for b in same:
            if b.rc != a.rc:
                src, dst = _target_order(a, b, wood)
                if not src.movable:
                    src, dst = dst, src
                if src.movable:
                    return src, dst
    return None, None


def _merge_toward(items, k, reserved, wood):
    """缺 k（鏈、等級）：找同鏈裡比 k 低、有兩個的最高等級，合一次。"""
    for lv in range(k.level - 1, 0, -1):
        same = [p for p in items.values()
                if p.kind.chain == k.chain and p.kind.level == lv and p.rc not in reserved]
        if len(same) >= 2:
            a, b = _pick_pair(same, wood)
            if a and b:
                return Act("drag", f"{a.name}({lv}) 兩個合成 → 做 {k.name}({k.level})",
                           at=a.rc, to=b.rc)
    return None


def _generator_for(order, got, gens):
    for need, have in zip(order.needs, got):
        k = need.kind
        if not k or have:
            continue
        src = best_generator(k.chain, gens)
        if src:
            return src[0]
    return None


def _store_candidate(items, orders, reserved):
    """放進倉庫的人選：不在任何訂單鏈上、不是箱子瓶子幣的普通棋子。"""
    wanted = {n.kind.chain for o in orders for n in o.needs if n.kind}
    for p in sorted(items.values(), key=lambda p: p.level or 0):
        k = p.kind
        if p.rc in reserved or not p.movable or k.kind != "item" or k.chain in wanted:
            continue
        return p
    return None


def _space_merge(items, orders, reserved, wood):
    """沒地方放：合「其他訂單要的」比較高級的棋子騰位置（她的答案第 29 題）。"""
    wanted = {}
    for o in orders:
        for n in o.needs:
            if n.kind:
                wanted[n.kind.chain] = max(wanted.get(n.kind.chain, 0), n.kind.level)
    best = None
    for p in items.values():
        k = p.kind
        if k.chain not in wanted or k.level >= wanted[k.chain] or p.rc in reserved:
            continue
        same = [q for q in items.values() if q.key == p.key and q.rc not in reserved]
        if len(same) >= 2 and (best is None or k.level > best[0]):
            a, b = _pick_pair(same, wood)
            if a and b:
                best = (k.level, a, b)
    if best:
        _, a, b = best
        return Act("drag", f"騰空間：{a.name}({a.level}) 兩個合成", at=a.rc, to=b.rc)
    return None
