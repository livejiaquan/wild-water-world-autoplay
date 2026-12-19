"""家園工坊：決定下一步做什麼。只看「棋盤上有什麼、訂單要什麼」，不碰畫面。

規則來自她寫的玩法流程和問卷答案（2026-12-07）：
  1. 有訂單可以交就交（按「完成」）。
  2. 先解鎖：蜘蛛網底下的棋子，拿一個一樣的拖上去合成就解開。
  3. 只合到訂單要的等級，不多合；家園幣、體力瓶合到 5 級再用。
  4. 生產前棋盤至少留 2 格空；生一個合一個，不一次按滿。
  5. 照 CP 值（訂單家園幣 ÷ 還要花的體力）決定先做哪張單。
     體力是整體一起算的（見 schedule）：現貨只算給一張單、同一台生產器順便掉的算給別張單。
     用 tests/sim_workshop_economy.py 比過：掉落機率跟猜的差不多時跟一張一張分開算一樣好，
     差很多時（主產物 0.5 或 0.9）每點體力多換約兩成家園幣。
  6. 棋盤滿了：先放倉庫；倉庫也滿就合「其他訂單要的、等級比較高」的；
     還是沒空間就停下來通知（要丟東西一定要問她）。
  7. 不刪除、不賣、不花鑽石、不加速。生產器不拿來合成（會改變它生什麼，要她決定）。

每次只回傳一個動作，做完重新看畫面再決定下一個。
"""
import itertools
import math
from dataclasses import dataclass, field

import workshop_data as wd

GAMMA = 0.995           # 排訂單順序用：晚 1 點體力才拿到的家園幣打 0.995 折（約 140 點體力打對折）
PERM_MAX = 6            # 幾張單以內把每種順序都算一遍（她的訂單列是 6 張）
TIDY_BELOW = 4          # 沒有訂單要的鏈，低於這一級的一樣的東西隨手合起來（省格子）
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


def best_generator(chain, gens):
    """棋盤上能生這條鏈的生產器：(格子, 是不是副產物)。主產物優先、等級高優先。

    gens：{格子: Kind}（沒被蜘蛛網蓋住的生產器）。
    """
    best = None
    for gen_chain, from_level, by in wd.producers(chain):
        for rc, k in gens.items():
            if k.chain == gen_chain and k.level >= from_level:
                cand = (by, -k.level, rc)
                if best is None or cand < best:
                    best = cand
    return (best[2], best[0]) if best else None


class _Seq:
    """照某個順序一張一張做訂單，算每張「多花」幾點體力。

    跟一張一張分開算不一樣的地方：
      - 棋盤上的東西只能算給一張單，前面的單用掉了，後面的就沒有。
      - 生產器點一下，主產物、副產物是一起掉的。為了前面的單點了 N 下，
        順便掉出來的另一種東西（surplus）後面的單可以直接用，不用再花體力。
    """

    def __init__(self, stock, gens, src):
        self.stock, self.gens, self.src = stock, gens, src
        self.used = set()       # 已經算給前面訂單的棋子（現貨和低級品都算）
        self.surplus = {}       # 鏈 -> 前面的單順便生出來、還沒人用的 1 級單位
        self.worn = {}          # 會用完的生產器的鏈 -> 前面的單已經點掉幾下
        self.t = 0.0            # 到目前為止花了幾點體力
        self.value = 0.0
        self.out = []           # [(訂單, 多花的體力或 None, 分到的現貨格子)]

    def add(self, order):
        got = []
        for need in order.needs:                    # 等級剛好的現貨
            k, rc = need.kind, None
            if k:
                for prc, chain, level, web in self.stock:
                    if chain == k.chain and level == k.level and not web \
                            and prc not in self.used:
                        rc = prc
                        break
            if rc:
                self.used.add(rc)
            got.append(rc)
        cost = self._cost(order, got)
        if cost is not None:
            self.t += cost
            self.value += order.reward * GAMMA ** self.t
        self.out.append((order, cost, got))

    def _cost(self, order, got):
        miss = {}                                   # 鏈 -> 還缺幾個 1 級單位
        for need, have_rc in zip(order.needs, got):
            if have_rc:
                continue
            k = need.kind
            if k is None:
                return None
            want = wd.units(k.level)
            have = self._take(k.chain, k.level, want)
            if want > have:
                miss[k.chain] = miss.get(k.chain, 0) + want - have
        for chain in miss:                          # 先用前面的單順便生出來的
            take = min(miss[chain], self.surplus.get(chain, 0))
            miss[chain] -= take
            self.surplus[chain] = self.surplus.get(chain, 0) - take
        direct = 0.0                                # 點「會用完的生產器」花的體力
        for chain in list(miss):
            made = wd.consumable_for(chain)
            if not made or miss[chain] <= 0:
                continue
            # 例如水：要點海水過濾器。棋盤上現有的不夠點，就要先用玻璃再合幾台
            g, lv = made
            n = miss.pop(chain) / wd.rate(g, lv, chain)
            left = sum(1 for k in self.gens.values() if k.chain == g and k.level >= lv) \
                * wd.uses(g) - self.worn.get(g, 0.0)
            self.worn[g] = self.worn.get(g, 0.0) + n
            direct += n
            if n > max(left, 0):
                want = math.ceil((n - max(left, 0)) / wd.uses(g)) * wd.units(lv)
                miss[g] = miss.get(g, 0) + want - self._take(g, lv, want)
        taps = {}                                   # 生產器格子 -> 要點幾下
        for chain, n in miss.items():
            if n <= 0:
                continue
            if chain not in self.src:
                self.src[chain] = best_generator(chain, self.gens)
            src = self.src[chain]
            if src is None:
                return None
            g = self.gens[src[0]]
            r = wd.rate(g.chain, g.level, chain)
            if r <= 0:
                return None
            taps[src[0]] = max(taps.get(src[0], 0.0), n / r)
        for rc, n in taps.items():                  # 同一台順便掉出來、這張單用不完的
            g = self.gens[rc]
            for chain, _ in wd.PRODUCES.get(g.chain, []):
                extra = n * wd.rate(g.chain, g.level, chain) - max(miss.get(chain, 0), 0)
                if extra > 0:
                    self.surplus[chain] = self.surplus.get(chain, 0) + extra
        return sum(taps.values()) + direct

    def _take(self, chain, below, want):
        """棋盤上 chain 這條鏈、低於 below 級、還沒算給別人的，拿到 want 個 1 級單位為止。回傳拿到幾個。"""
        have = 0
        for prc, c, level, web in self.stock:       # 等級高的排前面
            # 蜘蛛網底下的不算：它不能拖，要另外生一個一樣的拖上去才合得到。以前算進去，
            # 兩個同款都在網底下時成本變 0，不會去生產，就卡著不動直到收工
            if c != chain or level >= below or prc in self.used or web:
                continue
            if have + wd.units(level) <= want:
                have += wd.units(level)
                self.used.add(prc)
            if have >= want:
                break
        return have


def schedule(orders, items, gens):
    """決定訂單的先後順序，讓同樣的體力換到最多家園幣。

    回傳 (ranked, alloc, reserved)：
      ranked：[(cp, 多花的體力, 訂單)]，照要做的順序排；做不出來的體力是 None、cp = 0
      alloc：{id(訂單): [分到的現貨格子或 None, ...]}
      reserved：所有被分走的現貨格子（不准拿去合成、用掉或放倉庫）

    目標是 Σ 獎勵 × GAMMA^(交這張單時已經花掉的體力)：越早拿到的家園幣越值錢
    （早交單，新的單也早來）。每張單的體力互不相干時，最佳解就是照 CP 值
    （獎勵 ÷ 體力）由高到低做；但同一台生產器會順便掉別張單要的東西、棋盤上的
    現貨也只能算一次，所以 5 張以內直接把每種順序都算一遍挑最好的。
    """
    orders = list(orders)
    # 每個棋子的種類只查一次（查表要正規化名字，排列算很多遍會慢）
    stock = sorted(((p.rc, p.kind.chain, p.kind.level, p.web) for p in items.values()),
                   key=lambda t: -t[2])
    gens = {p.rc: p.kind for p in gens if p.kind is not None and not p.web}
    src = {}
    best = None
    if len(orders) <= PERM_MAX:
        for perm in itertools.permutations(orders):
            s = _Seq(stock, gens, src)
            for o in perm:
                s.add(o)
            if best is None or s.value > best.value + 1e-9:
                best = s
    else:                                           # 太多張：每次挑「現在做最划算」的那張
        best, left = _Seq(stock, gens, src), orders
        while left:
            pick, pick_cp = None, -1.0
            for o in left:
                trial = _Seq(stock, gens, src)
                trial.used, trial.surplus = set(best.used), dict(best.surplus)
                trial.worn = dict(best.worn)
                trial.add(o)
                cost = trial.out[0][1]
                cp = 0.0 if cost is None else o.reward / max(cost, 0.5)
                if cp > pick_cp:
                    pick, pick_cp = o, cp
            best.add(pick)
            left = [o for o in left if o is not pick]
    ranked = [((0.0 if c is None else o.reward / max(c, 0.5)), c, o) for o, c, _ in best.out]
    alloc = {id(o): got for o, _, got in best.out}
    reserved = {rc for _, _, got in best.out for rc in got if rc}
    return ranked, alloc, reserved


def allocate(orders, items, gens=()):
    """每張單分到哪些現貨：({id(訂單): [格子或 None, ...]}, 所有被分走的格子)。"""
    _, alloc, reserved = schedule(orders, items, list(gens))
    return alloc, reserved


def _pairs(pieces, key):
    """同一種（鏈 + 等級）的棋子。"""
    return [p for p in pieces.values() if p.key == key]


def _target_order(a, b, wood):
    """兩個一樣的棋子合成時，誰當目標：蜘蛛網優先，再來是靠木板的（合在旁邊才會解鎖）。"""
    def score(p):
        return (p.web, any(n in wood for n in _neighbors(p.rc)))
    return (a, b) if score(b) >= score(a) else (b, a)


def plan(pieces, empties, wood, orders, energy, *, warehouse_full=False,
         reward_waiting=False, can_generate=True, selected=None, nomerge=(),
         nouse=()):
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

    # 訂單的先後順序、每張單分到哪些現貨。分走的不准拿去合成、用掉或放倉庫
    ranked, alloc, reserved = schedule(orders, items, gens)

    def mergeable(p):
        k = p.kind
        return k is not None and k.kind in ("item", "use") and not k.is_max

    # 2. 家園幣合到 5 級就收；終極體力瓶體力低才用
    for p in items.values():
        k = p.kind
        if not p.movable or p.rc in reserved or p.rc in nouse:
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

    # 4. 照排好的順序做單：還沒分到現貨的位置，從同一條鏈最接近的等級往上合
    for cp, cost, o in ranked:
        for need, got in zip(o.needs, alloc[id(o)]):
            if got or not need.kind:
                continue
            act = _merge_toward(items, need.kind, reserved, wood) or \
                _build_generator(items, need.kind, gens, reserved, wood)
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

    # 5b. 省格子：表上查不到但名字等級一樣的兩個（一樣的東西一定能合，不用靠表）；
    #     沒有訂單要的鏈，低等級的一樣的也隨手合
    act = _unknown_pair(pieces, nomerge, wood, orders) or \
        _tidy_merge(items, orders, reserved, wood, TIDY_BELOW)
    if act:
        return act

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
        act = _tidy_merge(items, orders, reserved, wood, 99)   # 能合就先合，不佔倉庫
        if act:
            return act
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
    gens = {p.rc: p.kind for p in gens if p.kind is not None and not p.web}
    for need, have in zip(order.needs, got):
        k = need.kind
        if not k or have:
            continue
        src = best_generator(k.chain, gens)
        made = wd.consumable_for(k.chain)
        if src is None and made:                    # 沒有海水過濾器：先生它的原料（玻璃）
            src = best_generator(made[0], gens)
        if src:
            return src[0]
    return None


def _build_generator(items, k, gens, reserved, wood):
    """k 要靠會用完的生產器生、棋盤上卻沒有那台：用它的低級品往上合一台。"""
    made = wd.consumable_for(k.chain)
    if not made:
        return None
    g, lv = made
    if any(p.kind.chain == g and p.kind.level >= lv and not p.web for p in gens):
        return None                                 # 還有一台能用，用完再說
    return _merge_toward(items, wd.kind_of(g, lv), reserved, wood)


def _unknown_pair(pieces, nomerge, wood, orders=()):
    """表上查不到、但名字和等級一樣的兩個棋子：拖在一起。nomerge 是試過合不起來的。

    訂單要的（名字和等級都一樣）不合：表上沒有就排不了計畫，但畫面上有綠勾就能交，合掉就交不出去。
    """
    asked = {(wd.norm(n.name), n.level) for o in orders for n in o.needs if n.name}
    groups = {}
    for p in pieces.values():
        if p.kind is None and not p.gen and p.name and p.level:
            groups.setdefault((wd.norm(p.name), p.level), []).append(p)
    for key, same in groups.items():
        if key in nomerge or key in asked or len(same) < 2:
            continue
        a, b = _pick_pair(same, wood)
        if a and b:
            return Act("drag", f"{a.name}({a.level}) 兩個一樣的合起來（表上沒有這個名字）",
                       at=a.rc, to=b.rc, detail={"unknown": key})
    return None


def _tidy_merge(items, orders, reserved, wood, below):
    """沒有任何訂單要的鏈：低於 below 級、一樣的兩個合起來省格子。

    訂單要的鏈不在這裡合（那邊只合到訂單要的等級，見 _merge_toward）。
    """
    wanted = {n.kind.chain for o in orders for n in o.needs if n.kind}
    groups = {}
    for p in items.values():
        k = p.kind
        if k.kind == "item" and k.chain not in wanted and not k.is_max \
                and k.level < below and p.rc not in reserved:
            groups.setdefault(p.key, []).append(p)
    for key in sorted(groups, key=lambda k: -k[1]):
        same = groups[key]
        if len(same) >= 2:
            a, b = _pick_pair(same, wood)
            if a and b:
                return Act("drag", f"{a.name}({a.level}) 兩個合成（沒有訂單要，省格子）",
                           at=a.rc, to=b.rc)
    return None


def _store_candidate(items, orders, reserved):
    """放進倉庫的人選：不在任何訂單鏈上、不是箱子瓶子幣的普通棋子。"""
    wanted = {n.kind.chain for o in orders for n in o.needs if n.kind}
    # 水要靠海水過濾器生，過濾器是玻璃合出來的：有水的單，玻璃不能收（以前會收掉玻璃、
    # 再點簡易打撈網生玻璃、又收掉，一直白花體力）
    wanted |= {wd.consumable_for(c)[0] for c in list(wanted) if wd.consumable_for(c)}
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


# ---------------------------------------------------------------- 官方自動合成模式
# 遊戲 12/17 的更新：月卡加上累計交 20 張單，工坊可以打開「自動合成棋子」「自動提交需求」。
# 開著的時候，兩個一樣的東西一碰面就會自己合掉（她 IMG_3190 的錄影：生出來的魚不到 1 秒
# 就一路合成香煎魚排，打了勾、訂單要的魚丸也會照合）。所以這個模式不拖曳，只決定點哪一台
# 生產器、什麼時候停手；一次只做一張單，湊齊了就等遊戲交單（或按「完成」），再做下一張。
#
# 同一條鏈的東西，棋盤上每一級最多一個（開工前留下的一對一樣的除外），就像二進位：
# 新生一個 1 級，碰到一樣的就合，合出來的再碰到一樣的再合。要湊出訂單要的那幾級，
# 就照棋盤上實際有的東西一下一下模擬，看要點幾下。

def order_sig(o):
    """用獎勵和內容認同一張單（訂單列會自己捲動，位置靠不住）。"""
    return (o.reward, tuple(sorted((wd.norm(n.name), n.level) for n in o.needs)))


def _chain_on_board(items, chain):
    """棋盤上這條鏈（蜘蛛網底下的不算）：(總共幾個 1 級單位, {等級: 幾個})。"""
    t, levels = 0, {}
    for p in items.values():
        k = p.kind
        if k.chain == chain and not p.web:
            t += wd.units(k.level)
            levels[k.level] = levels.get(k.level, 0) + 1
    return t, levels


def _units_needed(levels, need_levels, max_level):
    """棋盤上這條鏈有 levels（{等級: 幾個}），一次加一個 1 級、讓遊戲自己往上合，
    加幾個之後 need_levels 每一級都至少有一個。湊不出來（例如要的超過最高級）回傳 None。

    照實際個數模擬，不用二進位直接算：開工前留下兩個一樣的（還沒開自動合成時的），
    二進位會以為上一級已經有了。"""
    if max(need_levels) > max_level:
        return None
    cnt = dict(levels)
    limit = 2 * wd.units(max(need_levels)) + 8
    for n in range(1, limit + 1):
        cnt[1] = cnt.get(1, 0) + 1
        lv = 1
        while cnt.get(lv, 0) >= 2 and lv < max_level:
            cnt[lv] -= 2
            cnt[lv + 1] = cnt.get(lv + 1, 0) + 1
            lv += 1
        if all(cnt.get(x) for x in need_levels):
            return n
    return None


def _units_safe(levels, need_levels, max_level, limit=64):
    """這條鏈已經湊齊了，再多生幾個 1 級，要的那幾級都還在（不會被合上去吃掉）。"""
    cnt = dict(levels)
    for n in range(1, limit + 1):
        cnt[1] = cnt.get(1, 0) + 1
        lv = 1
        while cnt.get(lv, 0) >= 2 and lv < max_level:
            cnt[lv] -= 2
            cnt[lv + 1] = cnt.get(lv + 1, 0) + 1
            lv += 1
        if not all(cnt.get(x) for x in need_levels):
            return n - 1
    return limit


BATCH_MAX = 10          # 算好之後一次連點生產器最多幾下（點完才一起看結果）


def auto_batch(order, items, gen_kind, chain, miss, free, energy, most=BATCH_MAX):
    """這次可以連點幾下生產器，不會做過頭。

    每點一下最多多一個 1 級單位，所以點的次數不超過「還差幾個單位」就不會把要的等級合過頭；
    同一台生產器順便掉的、這張單也要的另一樣東西，也不能多到把它合上去。
    格子：最壞每下都多佔一格（掉的是別條鏈）；體力：不點到體力不夠。
    """
    n = miss[chain]
    for c in {x.kind.chain for x in order.needs} - {chain}:
        if wd.rate(gen_kind.chain, gen_kind.level, c) <= 0:
            continue
        if c in miss:
            n = min(n, miss[c])
        else:
            lvs = [x.kind.level for x in order.needs if x.kind.chain == c]
            k = next(x.kind for x in order.needs if x.kind.chain == c)
            n = min(n, _units_safe(_chain_on_board(items, c)[1], lvs, k.max_level))
    n = min(n, most, free - MIN_FREE + 1)
    if energy is not None:
        n = min(n, energy)
    return max(int(n), 1)


def auto_missing(order, items):
    """開著自動合成，這張單還缺什麼：{鏈: 還要幾個 1 級單位}，齊了是 {}。

    做不到回傳 None：還沒讀到要什麼、要的東西表上查不到，或同一張單要兩個一樣的
    （兩個一樣的一碰面就合掉，棋盤上留不住）。
    """
    if not order.needs:
        return None
    by_chain = {}
    for n in order.needs:
        if n.kind is None:
            return None
        by_chain.setdefault(n.kind.chain, []).append(n.kind.level)
    miss = {}
    for chain, lvs in by_chain.items():
        if len(set(lvs)) < len(lvs):
            return None
        _, have = _chain_on_board(items, chain)
        if all(have.get(lv) for lv in lvs):
            continue
        k = next(n.kind for n in order.needs if n.kind.chain == chain)
        n = _units_needed(have, lvs, k.max_level)
        if n is None:
            return None
        miss[chain] = n
    return miss


def _gen_levels(gk, chain, items=None):
    """棋盤上這條鏈的東西各級幾個：一般物品（玻璃、海水提取器）加上算生產器的那幾級。"""
    out = dict(_chain_on_board(items or {}, chain)[1])
    for k in gk.values():
        if k.chain == chain:
            out[k.level] = out.get(k.level, 0) + 1
    return out


def _auto_source(chain, gk, items=None):
    """點哪一台生產器做這條鏈：(格子, 每點一下平均幾個單位, 要先多點幾下)。做不出來回傳 None。

    水這種要靠會用完的生產器（海水過濾器）的，棋盤上沒有那台就先點它的原料（玻璃），
    自動合成會把玻璃一路合成過濾器：先點幾下合出過濾器，之後再點過濾器出水。
    """
    src = best_generator(chain, gk)
    if src is not None:
        g = gk[src[0]]
        return src[0], wd.rate(g.chain, g.level, chain), 0.0
    made = wd.consumable_for(chain)
    if not made:
        return None
    src = best_generator(made[0], gk)
    if src is None:
        return None
    g = gk[src[0]]
    r = wd.rate(g.chain, g.level, made[0])
    if r <= 0:
        return None
    have = _gen_levels(gk, made[0], items)
    build = (_units_needed(have, [made[1]], wd.kind_of(*made).max_level) or 1) / r
    return src[0], wd.rate(made[0], made[1], chain), build


def _rebuild_taps(chain, taps, gk, items, left, building):
    """靠會用完的生產器做的鏈（水）：除了點過濾器本身，中途用完還要再合幾台，那些下數。

    她 12/20：一台海水過濾器點 12 下就沒了，再合一台要點打撈網 15–16 下；
    64 個水要 5 台，以前只算第一台，整張單估 81 體力、實際 158。
    taps：總共要點過濾器幾下。building：棋盤上現在沒有過濾器（第一台的下數另外算過了）。
    做不完（沒有原料生產器可以再合）回傳 None。
    """
    made = wd.consumable_for(chain)
    if not made:
        return 0.0
    per = wd.uses(made[0])
    if building:
        have = per
    else:
        have = sum((left or {}).get(rc, per) for rc, k in gk.items()
                   if k.chain == made[0] and k.level >= made[1])
    more = max(0, math.ceil((taps - have) / per - 1e-9))
    if not more:
        return 0.0
    src = best_generator(made[0], gk)
    if src is None:
        return None
    g = gk[src[0]]
    r = wd.rate(g.chain, g.level, made[0])
    if r <= 0:
        return None
    return more * wd.units(made[1]) / r


def auto_cost(order, items, gens, left=None):
    """這張單還要點幾下生產器（同一台生產器順便掉的算一起）。做不到回傳 None。

    left：會用完的生產器還能點幾下 {格子: 次數}（沒給就當成全新的）。"""
    miss = auto_missing(order, items)
    if miss is None:
        return None
    gk = {p.rc: p.kind for p in gens if p.kind is not None and not p.web}
    taps = {}
    for chain, n in miss.items():
        src = _auto_source(chain, gk, items)
        if src is None or src[1] <= 0:
            return None
        rc, rate, build = src
        more = _rebuild_taps(chain, n / rate, gk, items, left, build > 0)
        if more is None:
            return None
        taps[rc] = max(taps.get(rc, 0.0), n / rate + build + more)
    return sum(taps.values())


def rank_auto(orders, items, gens, keep=None, skip=(), left=None):
    """訂單的先後順序：[(cp, 還要點幾下或 None, 訂單)]。

    已經湊齊的排最前面（等交單）；正在做的那張（keep）做得出來就繼續做，不換來換去
    （換了的話，前一張做到一半的東西會被下一張的生產合掉）；其他照 CP 值。
    skip：點了很多下還做不出來、先跳過的單（order_sig）。
    """
    out = []
    for o in orders:
        c = None if order_sig(o) in skip else auto_cost(o, items, gens, left)
        cp = 0.0 if c is None else o.reward / max(c, 0.5)
        out.append((cp, c, o))
    out.sort(key=lambda t: (t[1] is None, t[1] != 0,
                            keep is None or order_sig(t[2]) != keep, -t[0]))
    return out


def plan_auto(pieces, empties, orders, energy, *, warehouse_full=False, reward_waiting=False,
              can_generate=True, selected=None, nouse=(), keep=None, skip=(),
              batch_max=BATCH_MAX, left=None, spent=0):
    """官方自動合成模式的下一個動作。不拖曳棋子（放倉庫除外）。keep：正在做的那張單（order_sig）。

    left：會用完的生產器還能點幾下 {格子: 次數}；spent：正在做的那張已經花了幾點體力（只拿來顯示）。
    """
    free = len(empties)
    items = items_of(pieces)
    gens = [p for p in pieces.values() if p.gen and p.kind is not None]

    # 1. 能交的單：按「完成」（遊戲的自動提交先交掉的話，這顆按鈕就不會出現）
    for o in orders:
        if o.done_at:
            return Act("tap", f"訂單 +{o.reward} 可以交了，按完成", at=o.done_at, order=o)

    ranked = rank_auto(orders, items, gens, keep, skip, left)
    target = ranked[0] if ranked and ranked[0][1] is not None else None
    # 這張單用到的棋子：不准用掉、不准放倉庫
    reserved = set()
    if target:
        for n in target[2].needs:
            for p in items.values():
                if p.key == (n.kind.chain, n.kind.level) and not p.web:
                    reserved.add(p.rc)
                    break

    # 2. 家園幣合到 5 級就收；終極體力瓶體力低才用（自動合成會幫忙合上去）
    for p in items.values():
        k = p.kind
        if not p.movable or p.rc in reserved or p.rc in nouse:
            continue
        if k.chain == "家園幣" and k.is_max:
            return Act("use", "一堆家園幣，點兩下收進帳", at=p.rc)
        if k.chain == "體力瓶" and k.is_max and energy is not None \
                and energy < BOTTLE_USE_BELOW:
            return Act("use", f"體力剩 {energy}，用終極體力瓶", at=p.rc)

    # 3. 湊齊了：等遊戲自動交單（看不到的單，主迴圈會滑過去）
    if target and target[1] == 0:
        o = target[2]
        return Act("wait", f"訂單 +{o.reward} 要的東西都有了，等遊戲交單", order=o,
                   detail={"ready": True})

    # 4. 獎勵區、箱子：不花體力
    if reward_waiting and free > MIN_FREE:
        return Act("reward", "獎勵區有東西，拿到棋盤上")
    if free > MIN_FREE:
        for p in items.values():
            if p.kind.kind == "box" and p.movable and p.rc not in reserved:
                return Act("use", f"點{p.name}拿東西（不花體力）", at=p.rc)

    # 5. 生產：一直點同一張單缺的東西的生產器，點到要的等級出現為止
    if target and can_generate:
        cp, cost, o = target
        miss = auto_missing(o, items)
        gk = {p.rc: p.kind for p in gens if not p.web}
        chain = next(iter(miss))
        src, _, build = _auto_source(chain, gk, items)
        if free < MIN_FREE:
            if not warehouse_full:
                victim = _store_candidate(items, orders, reserved)
                if victim:
                    return Act("store", f"棋盤快滿了，把用不到的 {victim.name} 放進倉庫",
                               at=victim.rc)
            return Act("stop", "棋盤滿了、倉庫也滿了，要丟東西才能繼續，等你決定",
                       detail={"need_discard": True})
        if energy is not None and energy < 1:
            return Act("stop", "體力用完了", at=src, detail={"energy": True})
        want = "、".join(f"{n.name}（{n.level}級）" for n in o.needs
                        if n.kind.chain in miss)
        g = gk[src]
        if build:
            # 棋盤上沒有過濾器：點原料生產器（打撈網出玻璃），連點到剛好合出一台
            made = wd.consumable_for(chain)
            k = wd.kind_of(*made)
            n = _units_needed(_gen_levels(gk, made[0], items), [made[1]], k.max_level) or 1
            batch = max(1, min(n, batch_max, free - MIN_FREE + 1,
                               energy if energy is not None else 1))
            doing = f"先合一台{k.name}"
        else:
            batch = auto_batch(o, items, g, chain, miss, free, energy, batch_max)
            if g.chain in wd.USES:          # 會用完的：不點超過它還能點的次數
                batch = max(1, min(batch, (left or {}).get(src, wd.uses(g.chain))))
            doing = f"還差 {want}"
        spent = spent if keep == order_sig(o) else 0
        total = spent + cost
        return Act("tap", f"點 {pieces[src].name} 生產{f' ×{batch}' if batch > 1 else ''}"
                          f"（訂單 +{o.reward}，{doing}；這張預估總共約 {total:.0f} 體力"
                          f"{f'（已花 {spent}）' if spent else ''}，還要約 {cost:.0f}，"
                          f"CP {o.reward / max(total, 0.5):.2f}）",
                   at=src, order=o, detail={"generate": True, "double": selected != src,
                                            "cost": cost, "batch": batch, "total": total,
                                            "finish": not build and len(miss) == 1
                                            and batch >= miss[chain]})

    if not orders:
        return Act("wait", "看不到訂單")
    if target is None and any(not o.needs for o in orders):
        return Act("wait", "有訂單還沒讀到要什麼，等一下再讀")
    if target is None:
        return Act("stop", "訂單要的東西都做不出來（棋盤上沒有能生它的生產器、"
                           "同一張單要兩個一樣的（自動合成開著留不住），或點了很多下都沒出來）",
                   detail={"blocked": True})
    return Act("wait", "沒事可做")
