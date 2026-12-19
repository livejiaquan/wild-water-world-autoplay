"""家園工坊的合成表：每條鏈從 1 級到滿級的名字、誰生產它、交給誰生產。

來源：趣想互動論壇「家園合成反查總覽」那組圖鑑（簡體），
再對照女友錄的台版畫面改成繁體。台版跟簡體不是逐字轉換，
目前確認過的差異只有「存钱罐 → 存錢筒」；其他沒在畫面上看過的名字
是照字面轉的，讀不到時程式會改用畫面上讀到的名稱和等級，不會因此卡住。

畫面上確認過的名字（錄影 OCR）：
    鹹魚風乾機 生魚片 魚 魚露 魚油 魚膠 線團 骨錐 長繩 隔熱棉 寶箱 存錢筒
"""
import difflib
import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 鏈
# kind：gen 生產器（點了花體力出東西）、item 一般物品、use 點兩下使用、box 點了出東西（不花體力）
CHAINS = {
    # 捕魚
    "魚鉤": ("gen", "魚腸線 魚鉤 簡易釣竿 魚桶 鹹魚風乾機 小型漁網 加固漁網 河豚製氧機 電鰻發電機 鯊魚攪拌機 豪華捕魚機"),
    "魚": ("item", "魚 生魚片 魚餅 魚丸 烤魚丸 烤魚 香煎魚排 魚餅漢堡 魚子醬 海鮮披薩 仰望星空 魚子醬海鮮披薩 魚子醬海鮮漢堡 海皇至尊盛宴 海鮮盛宴拼盤"),
    "魚皮": ("item", "魚皮 魚露 魚油 魚膠 魚膠湯 魚蛋白 魚油膠囊"),
    # 縫紉
    "魚骨針": ("gen", "魚骨 骨錐 魚骨針 手輪 線團 針線包 手工紡錘 織布機 簡易縫紉機 機械縫紉機 自動縫紉機"),
    "布": ("item", "碎布 長繩 布匹 隔熱棉 衣服 救生衣 漁夫帽 睡袋 連衣裙 長褲 魚皮睡袋 魚皮鞋 魚皮風衣 魚皮西裝"),
    "紙": ("item", "粗紙 卷紙 紙袋 禮品盒 風箏 報紙 撲克牌"),
    # 木工與家具
    "金屬": ("gen", "廢金屬 粗鐵 精鐵 合金 扳手 工具箱 組合工具箱 電動工具套裝 多功能木工台 精密家具製作機 自動家具生產機"),
    "家具": ("item", "螺絲 預製板 晾衣架 吊燈 吊床 桌子 躺椅 沙發 櫥櫃 烤箱 冰箱"),
    "玩具": ("item", "膠水 顏料 彩陶黏土 海洋球 牽線木偶 水族箱 遙控船"),
    # 打撈與淨水（兩段：塑料出玻璃，玻璃合到 5 級的海水過濾器再出水）
    "塑料": ("gen", "塑料 精製塑料 塑料杯 塑料籃 簡易打撈網 打撈網 打撈工具箱 氧氣瓶 潛水服 浮潛套裝 打撈機器人"),
    "玻璃": ("gen", "玻璃 過濾漏斗 尿液過濾器 海水提取器 海水過濾器"),
    "水": ("item", "海水混合物 淡水 淨化水 蘇打水 海藻水 海藻汁 海藻酒 海藻雞尾酒 什錦雞尾酒 海藻能量飲料"),
    # 珊瑚與珠寶
    "珊瑚": ("gen", "碎石 海石 石堆 攀爬珊瑚 珊瑚礁 微型珊瑚 小型珊瑚 海螺珊瑚 景觀珊瑚 巨型珊瑚 璀璨珊瑚"),
    "珍珠": ("item", "小海螺 扇貝 新鮮扇貝 珍珠 珍珠掛墜 珍珠戒指 珍珠胸針 珍珠手環 珍珠項鍊 骨銀懷表 金銀掛墜 金魚耳環"),
    # 體力和家園幣：合到 5 級再點兩下用掉
    "體力瓶": ("use", "1級體力瓶 2級體力瓶 3級體力瓶 4級體力瓶 終極體力瓶"),
    "家園幣": ("use", "一枚家園幣 少量家園幣 大量家園幣 一疊家園幣 一堆家園幣"),
    # 不花體力的容器，不能合成，點了出東西，各點 5 次就消失
    "體力箱": ("box", "體力箱"),
    "存錢筒": ("box", "存錢筒"),
    "寶箱": ("box", "寶箱"),
}

# 生產器從幾級開始出哪條鏈（主產物、副產物）。
PRODUCES = {
    "魚鉤": [("魚", 4), ("魚皮", 5)],
    "魚骨針": [("布", 4), ("紙", 5)],
    "金屬": [("家具", 5), ("玩具", 6)],
    "塑料": [("玻璃", 4)],
    "玻璃": [("水", 5)],
    "珊瑚": [("珍珠", 5)],
}
# 點一下生產器，平均出幾個「1 級單位」的某條鏈。掉落機率沒有公開資料，
# 先猜主產物 0.7、副產物 0.3，跑的時候把實際生出來的記下來（observe），越跑越準。
PRIOR_MAIN, PRIOR_BY = 0.7, 0.3
# 會用完的生產器：點幾次就消失，要用它那條鏈的低級品再合一台（低級品可以合成，不算生產器）。
# 她 12/20：全新的海水過濾器點 12 下就沒了（連續四台都是 12）。
# 用完時會記下實際次數（OBSERVED["#uses"]），之後以實際的為準。
USES = {"玻璃": 12}
PRIOR_TAPS = 8          # 猜的值當成「看過 8 次」的份量，實際次數多了就以實際為主
OBSERVED = {}           # 生產器鏈 -> {"taps": 次數, 產物鏈: 累計單位}


def observe(gen_chain, chain, n_units):
    """記一次：gen_chain 的生產器生出了 chain 的東西（n_units 個 1 級單位）。"""
    o = OBSERVED.setdefault(gen_chain, {"taps": 0})
    o["taps"] += 1
    o[chain] = o.get(chain, 0) + n_units


def observe_many(gen_chain, taps, units_by_chain):
    """記一批：gen_chain 的生產器點了 taps 下，各條鏈多了幾個 1 級單位。
    開著自動合成時用：合成不改變總數，所以點之前、點之後的總數差就是生出來的。"""
    o = OBSERVED.setdefault(gen_chain, {"taps": 0})
    o["taps"] += taps
    for c, n in units_by_chain.items():
        o[c] = o.get(c, 0) + n


def uses(gen_chain):
    """會用完的生產器一台能點幾次（看過實際次數就用實際的）。"""
    return OBSERVED.get("#uses", {}).get(gen_chain, USES[gen_chain])


def consumable_for(chain):
    """chain 是不是由「會用完的生產器」生的：回傳 (生產器的鏈, 幾級才會生)，不是就 None。"""
    for gen, lst in PRODUCES.items():
        if gen in USES:
            for c, lv in lst:
                if c == chain:
                    return gen, lv
    return None


def kind_of(chain, level):
    return lookup(chain_names(chain)[level - 1], level)


def rate(gen_chain, gen_level, chain):
    """這個生產器點一下，平均出幾個 1 級單位的 chain。出不了回傳 0。"""
    avail = [c for c, lv in PRODUCES.get(gen_chain, []) if gen_level >= lv]
    if chain not in avail:
        return 0.0
    main = PRODUCES[gen_chain][0][0]
    prior = 1.0 if len(avail) == 1 else (PRIOR_MAIN if chain == main else PRIOR_BY)
    o = OBSERVED.get(gen_chain, {})
    return (prior * PRIOR_TAPS + o.get(chain, 0)) / (PRIOR_TAPS + o.get("taps", 0))


# 台版名字跟簡體字面轉換不一樣、或 OCR 常讀錯的寫法 → 表上的名字
ALIASES = {
    "舊布": "碎布",          # 她的 Mac：線團生出來的 1 級布叫「舊布」（論壇圖鑑寫碎布）
    "存錢罐": "存錢筒",
    "資箱": "寶箱",          # OCR 把「寶」讀成「資」
    "長纙": "長繩",          # OCR 把「繩」讀成「纙」（她 12/16 的回報）
    "捲紙": "卷紙",
    "塑膠": "塑料",
}

# OCR 偶爾吐簡體字。只收表上會用到的字，夠用就好，不追求完整。
S2T = str.maketrans(
    "鱼钩肠简钓竿桶咸风干机渔网鲈鲨搅拌豪华饼丸烤煎汉堡酱萨仰盛宴胶汤蛋骨针锥轮线团纺锤织缝纫碎长绳"
    "隔热衣裤鞋纸礼盒筝报扑废铁金属扳组电动台精密制产晾挂灯躺沙发橱柜箱冰颜彩陶黏球牵偶遥控船"
    "料杯篮捞氧气瓶潜浮滤漏尿提混淡净苏鸡尾锦饮珊瑚礁攀爬型螺璀璨贝鲜挂坠戒指胸环项链银怀表耳"
    "体枚币叠堆罐宝级园仓库",
    "魚鉤腸簡釣竿桶鹹風乾機漁網鱸鯊攪拌豪華餅丸烤煎漢堡醬薩仰盛宴膠湯蛋骨針錐輪線團紡錘織縫紉碎長繩"
    "隔熱衣褲鞋紙禮盒箏報撲廢鐵金屬扳組電動台精密製產晾掛燈躺沙發櫥櫃箱冰顏彩陶黏球牽偶遙控船"
    "料杯籃撈氧氣瓶潛浮濾漏尿提混淡淨蘇雞尾錦飲珊瑚礁攀爬型螺璀璨貝鮮掛墜戒指胸環項鏈銀懷錶耳"
    "體枚幣疊堆罐寶級園倉庫")


@dataclass(frozen=True)
class Kind:
    chain: str
    level: int          # 1 起算
    kind: str           # gen / item / use / box
    max_level: int
    name: str

    @property
    def is_max(self):
        return self.level >= self.max_level


_BY_NAME = {}


def _build():
    for chain, (kind, names) in CHAINS.items():
        lst = names.split()
        # 會用完的生產器那條鏈：還不能生東西的低級品當成一般物品（可以合成、可以放倉庫）
        first = min((lv for _, lv in PRODUCES.get(chain, [])), default=1) if chain in USES else 1
        for i, n in enumerate(lst):
            _BY_NAME[norm(n)] = Kind(chain, i + 1, "item" if i + 1 < first else kind,
                                     len(lst), n)


def chain_names(chain):
    return CHAINS[chain][1].split()


def norm(name):
    """OCR 讀到的名字 → 表上的寫法（簡轉繁、去空白、套別名）。"""
    s = re.sub(r"\s+", "", name or "").translate(S2T)
    s = s.replace("鍊", "鏈") if s.endswith("鍊") else s
    return ALIASES.get(s, s)


def lookup(name, level=None):
    """名字（可以是 OCR 原文）→ Kind，查不到回 None。

    有給等級時拿來驗證：名字差一兩個字但等級對得上就接受。
    """
    s = norm(name)
    k = _BY_NAME.get(s)
    if k and (level is None or k.level == level):
        return k
    if len(s) < 2:
        return None
    best, score = None, 0.0
    for n, kk in _BY_NAME.items():
        if level is not None and kk.level != level:
            continue
        r = difflib.SequenceMatcher(None, s, n).ratio()
        if r > score:
            best, score = kk, r
    need = 0.6 if level is not None else 0.75
    return best if score >= need else None


_build()


def producers(chain):
    """哪幾條生產器鏈、從幾級開始會出這條鏈。主產物排前面。"""
    out = []
    for gen, lst in PRODUCES.items():
        for i, (c, lv) in enumerate(lst):
            if c == chain:
                out.append((gen, lv, i > 0))
    return out


def units(level):
    """一個 N 級物品等於幾個 1 級。"""
    return 1 << (level - 1)


@dataclass
class Need:
    """訂單上的一樣東西。"""
    name: str
    level: int
    kind: Kind = None
    at: tuple = None        # 訂單列上那個圖示的位置（點它會跳圖鑑）
    ready: bool = False     # 圖示上有綠勾：棋盤上已經有了


@dataclass
class Order:
    reward: int                     # 完成拿幾個家園幣
    x: int                          # 這張訂單在畫面上的中心 x
    needs: list = field(default_factory=list)
    done_at: tuple = None           # 「完成」按鈕
    tray: tuple = None              # 托盤左右邊界 (x0, x1)
    slots: list = field(default_factory=list)   # 托盤上可能放物品的位置，點了看圖鑑
    hidden: bool = False            # 訂單列捲走、現在畫面上看不到（不能按完成、不能點）
    sig: object = None              # 托盤的縮圖：獎勵一樣的訂單靠它分辨（滑訂單列時對齊用）
    key: tuple = None               # 掃訂單列時記下的 (獎勵, 在整條訂單列上的位置)
