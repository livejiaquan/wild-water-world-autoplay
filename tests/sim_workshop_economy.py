"""家園工坊的體力效率模擬：同樣的體力，規劃規則換到多少家園幣。

只模擬「棋盤上有什麼、訂單要什麼」，不碰畫面。拿來比較兩版 workshop_plan：

    .venv/bin/python tests/sim_workshop_economy.py [舊版 workshop_plan.py 的路徑]

模擬裡猜的東西（不是遊戲的真實數值，只用來比相對好壞）：
  - 生產器掉主產物的機率 P_MAIN，其餘掉副產物。
  - 新訂單：1–2 樣、4–7 級，獎勵照她 12/7 那四張單的大小估（副產物比較值錢）。
起始棋盤和四張訂單照她 2026-12-07 22:48 那次正式跑的畫面。
"""
import importlib.util
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import workshop_data as wd      # noqa: E402
import workshop_plan as P_new   # noqa: E402

ROWS, COLS = 6, 7               # 她的棋盤下面三列是木板、蜘蛛網，能用的大約 6 列
GENS = {(5, 0): ("線團", 5), (5, 2): ("鹹魚風乾機", 5)}
START_ORDERS = [(32, [("烤魚丸", 5), ("漁夫帽", 7)]), (38, [("魚蛋白", 6)]),
                (12, [("衣服", 5), ("隔熱棉", 4)]), (34, [("救生衣", 6), ("香煎魚排", 7)])]
BASE = {4: 5, 5: 7, 6: 10, 7: 24}       # 一樣東西值幾個家園幣（照她那四張單估）


def load_old(path):
    spec = importlib.util.spec_from_file_location("workshop_plan_old", path)
    mod = importlib.util.module_from_spec(spec)
    wd.BYPRODUCT_COST = 3               # 舊版用的常數
    spec.loader.exec_module(mod)
    return mod


class Sim:
    def __init__(self, P, seed, p_main, energy):
        self.P, self.rng, self.p_main = P, random.Random(seed), p_main
        wd.OBSERVED.clear()                             # 每次都從「還沒看過」開始
        self.energy = energy
        self.board = dict(GENS)
        self.orders = [self.order(r, n) for r, n in START_ORDERS]
        self.coins = self.spent = self.delivered = 0
        self.stuck = None

    def order(self, reward, needs):
        return wd.Order(reward, 0, [wd.Need(n, lv, wd.lookup(n, lv)) for n, lv in needs])

    def new_order(self):
        needs, reward = [], 0
        for _ in range(self.rng.choice((1, 2, 2))):
            gen = wd.lookup(*self.rng.choice(list(GENS.values())))
            prods = wd.PRODUCES[gen.chain]
            by = len(prods) > 1 and self.rng.random() < 0.25
            chain = prods[1 if by else 0][0]
            lv = min(self.rng.choice((4, 5, 5, 6, 6, 7)), len(wd.chain_names(chain)))
            needs.append((wd.chain_names(chain)[lv - 1], lv))
            reward += BASE.get(lv, 5) * (3 if by else 1) * self.rng.uniform(0.8, 1.2)
        return self.order(max(int(reward), 5), needs)

    def empties(self):
        return [(r, c) for r in range(ROWS) for c in range(COLS) if (r, c) not in self.board]

    def pieces(self):
        out = {}
        for rc, (n, lv) in self.board.items():
            k = wd.lookup(n, lv)
            out[rc] = self.P.Piece(rc, n, lv, gen=bool(k and k.kind == "gen"))
        return out

    def mark_done(self):
        for o in self.orders:
            have, ok = dict(self.board), True
            for n in o.needs:
                rc = next((rc for rc, v in have.items() if v == (n.kind.name, n.level)), None)
                if rc is None:
                    ok = False
                    break
                del have[rc]
            o.done_at = (0, 0) if ok else None

    def step(self):
        self.mark_done()
        act = self.P.plan(self.pieces(), self.empties(), set(), self.orders, self.energy)
        if act.kind == "tap" and act.detail.get("generate"):
            k = wd.lookup(*self.board[act.at])
            prods = [c for c, lv in wd.PRODUCES[k.chain] if k.level >= lv]
            chain = prods[0] if len(prods) == 1 or self.rng.random() < self.p_main else prods[1]
            self.board[self.rng.choice(self.empties())] = (wd.chain_names(chain)[0], 1)
            wd.observe(k.chain, chain, 1)               # 新版會邊跑邊記實際掉什麼
            self.energy -= 1
            self.spent += 1
        elif act.kind == "tap":                         # 交單
            o = act.order
            for n in o.needs:
                rc = next(rc for rc, v in self.board.items() if v == (n.kind.name, n.level))
                del self.board[rc]
            self.coins += o.reward
            self.delivered += 1
            self.orders[self.orders.index(o)] = self.new_order()
        elif act.kind == "drag":
            n, lv = self.board.pop(act.at)
            assert self.board[act.to] == (n, lv), (act.why, self.board[act.to], (n, lv))
            k = wd.lookup(n, lv)
            self.board[act.to] = (wd.chain_names(k.chain)[lv], lv + 1)
        elif act.kind == "store":
            del self.board[act.at]                      # 倉庫當成放得下
        elif act.kind == "use":
            del self.board[act.at]
        else:                                           # stop / wait
            self.stuck = act.why
            return False
        return True

    def run(self):
        for _ in range(20000):
            if not self.step():
                break
        return self


def trial(P, p_main, energy, seeds):
    runs = [Sim(P, s, p_main, energy).run() for s in range(seeds)]
    rate = [r.coins / max(r.spent, 1) for r in runs]
    why = {}
    for r in runs:
        key = "體力用完" if r.stuck and "體力" in r.stuck else (r.stuck or "?")[:14]
        why[key] = why.get(key, 0) + 1
    return (statistics.mean(r.coins for r in runs), statistics.mean(r.delivered for r in runs),
            statistics.mean(rate), statistics.mean(r.spent for r in runs), why)


def main():
    plans = [("新版", P_new)]
    if len(sys.argv) > 1:
        plans.insert(0, ("舊版", load_old(sys.argv[1])))
    seeds = int(os.environ.get('SEEDS', 12))
    print(f"每格 {seeds} 次平均。家園幣只算交單拿到的。")
    print(f"{'主產物機率':>6} {'體力':>5} {'版本':>4} {'家園幣':>7} {'交單':>5} {'幣/體力':>7} {'實際花掉':>7}  停下來的原因")
    for p_main in (0.6, 0.75):
        for energy in (200, 600):
            for name, P in plans:
                coins, done, rate, spent, why = trial(P, p_main, energy, seeds)
                print(f"{p_main:>10} {energy:>7} {name:>5} {coins:>9.1f} {done:>7.1f} "
                      f"{rate:>9.3f} {spent:>9.0f}  {why}")


if __name__ == "__main__":
    main()
