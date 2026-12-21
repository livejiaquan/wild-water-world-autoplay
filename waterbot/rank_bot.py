"""Manually started, one-shot alliance rank changes. Start on the open member list."""
import argparse
from collections import Counter
from pathlib import Path
import re
import time

import cv2
import numpy as np

from rank_plan import plan
from rank_video import located_rows, recognize, sections


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def text(image):
    from ocr import ocr
    return ''.join(str(s) for s, *_ in ocr(image)).replace(' ', '')


def panel(image, kind):
    """Anchor to the purple title strip, independent of window chrome and Retina."""
    x0, y0, width = {'list': (123, 19, 757), 'edit': (141, 426, 721),
                     'confirm': (118, 402, 766)}[kind]
    mask = cv2.inRange(image, (160, 60, 75), (219, 107, 118))
    bars = [(x, y, w) for x, y, w, h, _ in cv2.connectedComponentsWithStats(mask)[2][1:]
            if w > image.shape[1]*.52 and 8 < w/h < 12 and w > 350]
    require(len(bars) == 1, '找不到唯一的標題列')
    x, y, w = bars[0]
    scale = width / w
    transform = np.array([[scale, 0, x0 - x*scale], [0, scale, y0 - y*scale]])
    a = cv2.warpAffine(image, transform, (1004, 1440))
    return a, cv2.invertAffineTransform(transform)


def similarity(search, pattern):
    return cv2.matchTemplate(search, pattern, cv2.TM_CCOEFF_NORMED).max()


def same(row, reference):
    # Compare rendered names, not OCR spelling. Avatar is a second identity check.
    # Rows are located a few pixels differently from scan to scan, so compare the
    # avatar after aligning it: unaligned, one detailed avatar measured 54 against
    # itself in the recording and the member was counted twice (R3 21/20).
    # Recording: same member <= 14.1 aligned; shared avatars are told apart by name.
    avatar = row[15:110, 15:110]
    inner = reference[26:100, 26:100]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(avatar, inner, cv2.TM_CCOEFF_NORMED))
    if score <= .78 or cv2.absdiff(avatar[y:y+74, x:x+74], inner).mean() > 30:
        return False
    return similarity(row[:48, 130:], reference[10:36, 136:545]) > .91


def checked(a, x, y):
    part = a[y-19:y+19, x-20:x+20].astype(int)
    return np.count_nonzero((part[:, :, 1] - part[:, :, 0] > 65) &
                            (part[:, :, 1] > 175)) > 75


def name_match(dialog, row):
    """How well the row's name appears in the edit dialog, whose font is about 1.3x
    larger. Searched over sizes instead of stretching both to one box: stretching
    scored the right member 0.80-0.97 depending on resolution and stopped a real run
    (12/21); searched, the right member scored .945-.957 and the other 51 at most .70."""
    area = cv2.cvtColor(dialog[525:600, 300:840], cv2.COLOR_BGR2GRAY)
    name = cv2.cvtColor(row[2:46, 132:420], cv2.COLOR_BGR2GRAY)
    best = 0.0
    for size in np.arange(1.0, 1.75, .05):
        t = cv2.resize(name, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
        if t.shape[0] <= area.shape[0] and t.shape[1] <= area.shape[1]:
            best = max(best, float(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED).max()))
    return best


class Untouched(RuntimeError):
    """Stopped before 確定 was pressed: no rank was changed."""


def validate_edit(a, row, selected, original):
    require('升級/降級' in text(a[425:505, 350:650]), '未辨識到升級/降級')
    require('確定' in text(a[882:969, 400:606]), '未辨識到任命按鈕')
    require(name_match(a, row) > .85 and
            similarity(a[542:670, 183:309], row[26:100, 26:100]) > .73,
            '任命視窗與目標玩家不符')
    b, g, r = a[625:635, 334:344].mean(axis=(0, 1))
    require(b > g + 15 and (3 if r > g else 2) == original, '原職位不符')
    require([k for k, x in BOX.items() if checked(a, x, 754)] == [selected],
            '職位勾選狀態不符')


BOX = {3: 357, 2: 482, 1: 607}
RANK_TITLE = {3: '精英', 2: '正式'}


def validate_prompt(a, target):
    require('職位變更' in text(a[395:485, 300:700]), '無法辨識任命提示')
    require(target in RANK_TITLE, '無法確認目標職位')
    body = text(a[500:770, 130:870])
    normal = re.search(rf'的職位變更為{RANK_TITLE[target]}[嗎吗?？]*$', body)
    event = re.findall(r'R\d+', body) == [f'R{target}'] and '任命' in body
    require(bool(normal or event), f'無法確認目標職位（讀到：{body}）')
    require('今日不再提示' in text(a[775:855, 430:750])
            and '確定' in text(a[888:996, 540:790]), '提示內容不符')


class Game:
    def __init__(self):
        from bot import APP_HINTS
        import winio
        self.io = winio
        candidates = [w for w in winio.find_windows(min_size=300)
                      if any(h.lower() in w['owner'].lower() for h in APP_HINTS)]
        require(len(candidates) == 1, '請只開啟一個遊戲視窗')
        self.win = candidates[0]

    def ready(self, wait=True):
        folder = Path(__file__).parent
        while True:
            require(not (folder/'STOP').exists(), '已停止')
            if not (folder/'PAUSE').exists():
                break
            require(wait, '操作中暫停，請重新掃描')
            time.sleep(.15)
        require(self.win in self.io.find_windows(), '視窗已移動或尺寸改變')

    def frame(self, kind):
        self.ready()
        raw = self.io.grab(self.win)
        self.scale = self.io.img_scale(self.win, raw)
        self.raw = raw
        try:
            self.a, self.inverse = panel(raw, kind)
        except RuntimeError:
            RUN.save(f'{kind}-找不到標題列-原始畫面', raw)
            raise
        self.kind = kind
        RUN.save(kind, self.a)
        return self.a

    def send(self, point, end=None):
        old, transform = self.a, self.inverse
        fresh = self.frame(self.kind)
        require(np.allclose(transform, self.inverse, atol=2) and
                cv2.absdiff(old[420:1330], fresh[420:1330]).mean() < 2,
                '畫面已變動，停止操作')
        if self.kind != 'list':
            # A changed checkbox occupies too few pixels to affect a full-frame mean.
            delta = cv2.absdiff(old[520:970, 170:820], fresh[520:970, 170:820])
            require(cv2.resize(delta, (65, 45), interpolation=cv2.INTER_AREA).max() < 30,
                    '任命選項有變動，已取消點擊')
        self.ready(wait=False)
        require(not self.io.mouse_down(), '滑鼠使用中')

        def convert(p):
            x, y = self.inverse @ [*p, 1]
            w, s = self.win, self.scale
            require(0 <= x < w['w']*s and 0 <= y < w['h']*s and
                    self.io.on_screen(w['x']+x/s, w['y']+y/s, margin=4)
                    and not self.io.covered_by(w, x, y, s), '操作位置被遮住或超出螢幕')
            return float(x), float(y)

        if end:
            path = [convert(p) for p in np.linspace(point, end, 12)]
            self.io.drag(self.win, path[0], path[-1], self.scale, duration=.55, hold=.15)
        else:
            self.io.click_bg(self.win, *convert(point), self.scale)
        time.sleep(.8)


def stable_header(a):
    # While a sticky header is sliding away it may hide the next rank.
    # Its normal lower edge has a dark blue gap, not another pale strip.
    return np.max(a[604:610, 141].min(axis=1)) < 150


def page(game):
    a = game.frame('list')
    require(list(sections(a)) and '成員列表' in text(a[:105, 310:700]), '請停在成員列表並展開 R3、R2')
    # The list can come to rest while the R2 header is pushing the R3 header away
    # (about one crossing in eight). Wait, then scroll a little and look again.
    for attempt in range(4):
        if stable_header(a):
            return a
        if attempt == 0:
            time.sleep(.6)
        else:
            print('職位標題重疊，稍微捲動後再看')
            game.send((595, 900), (595, 840))
        a = game.frame('list')
    raise RuntimeError('職位標題一直重疊，請把名單捲到別的位置再試')


def pages(game):
    top, bottom = (595, 765), (595, 1175)
    prev = None
    for _ in range(45):
        a = page(game)
        crop = a[610:1310, 290:700]
        if prev is not None and cv2.absdiff(prev, crop).mean() < 1:
            require(next(sections(a))[1] == 3, '未回到 R3 頂端')
            break
        prev = crop
        game.send(top, bottom)
    else:
        raise RuntimeError('找不到名單頂端')
    for _ in range(45):
        yield a
        if any(rank == 1 for _, rank in sections(a)):
            return
        game.send(bottom, top)
        a = page(game)
    raise RuntimeError('找不到 R1 分隔列，無法核對完整名單')


def label(groups):
    """Use a local number on the first scan. Never identify a player by OCR."""
    for i, group in enumerate(groups, 1):
        group['name'] = f'成員 {i:02d}'


def save_rows(groups, why):
    """Every scanned row with its rank, merit and raw OCR readings, for the run bundle."""
    if RUN.folder is None:
        return
    folder = RUN.folder / f'{RUN.step():03d}-名單-{why}'
    folder.mkdir()
    lines = []
    for i, g in enumerate(groups, 1):
        rank = next(iter(g['ranks']))
        score = g.get('score', '')
        cv2.imwrite(str(folder / f'{i:02d}-R{rank}.png'), np.vstack(g['rows']))
        lines.append(f"{i:02d}  R{rank}  {score:>8}  取樣 {len(g['rows'])} 張  "
                     f"職位次數 {dict(g['ranks'])}  OCR {g.get('reads', [])}")
    (folder / '名單.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def read_roster(game):
    from ocr import ocr
    totals, groups = {}, []
    for a in pages(game):
        for y, rank in sections(a):
            if rank in (2, 3) and rank not in totals:
                header = ocr(a[y-6:y+58, 696:807], ('en-US',))
                m = re.fullmatch(r'(\d+)/(\d+)', ''.join(str(s) for s, *_ in header))
                if m and int(m[1]) <= int(m[2]):
                    totals[rank] = int(m[2])
        for rank, _, row in located_rows(a):
            hits = [g for g in groups if same(row, g['rows'][0])]
            require(len(hits) <= 1, '成員影像重複')
            if not hits:
                groups.append(dict(rows=[row], ranks=Counter({rank: 1})))
            else:
                require(rank in hits[0]['ranks'], '同一成員出現兩種職位')
                if len(hits[0]['rows']) < 3:
                    hits[0]['rows'].append(row)
    counts = Counter(next(iter(g['ranks'])) for g in groups)
    print(f'掃描 R3 {counts[3]} 人，R2 {counts[2]} 人，標題人數 {totals}')
    if counts != totals:
        save_rows(groups, '人數不符')
    require(set(totals) == {2, 3} and counts == totals and counts[3] <= 20,
            '人數不符，請確認兩段名單都已展開')
    recognize(groups, names=False)
    label(groups)
    save_rows(groups, '讀取結果')
    unread = [f"{g['name']}（R{g['rank']}，OCR 讀到 {g['reads']}）" for g in groups if g['score'] == '?']
    require(not unread, '功勳讀不出來：' + '、'.join(unread))
    plan(groups, sum(totals.values()))
    return groups


def open_and_tick(game, member, target):
    """Find the row, open 管理 and tick the target box. Nothing is changed yet."""
    original = member['rank']
    require({original, target} == {2, 3}, '只能調整 R2 和 R3')
    row = member['rows'][0]
    for a in pages(game):
        found = [(rank, y, r) for rank, y, r in located_rows(a) if same(r, row)]
        if not found:
            continue
        require(len(found) == 1 and found[0][0] == original, '目標職位有變動')
        _, y, current = found[0]
        # Merit may tick while the bot works; identity is name and avatar, so only note it.
        if similarity(current[72:125, 310:460], row[82:115, 322:452]) <= .88:
            print(f"  {member['name']} 的功勳畫面和上次掃描不同（可能剛好增加）")
        require('管理' in text(a[y+55:y+115, 705:843]), '找不到管理按鈕')
        print(f"準備將 {member['name']} 從 R{original} 改至 R{target}")
        game.send((775, y+85))
        break
    else:
        raise RuntimeError('重新定位時找不到成員')
    validate_edit(game.frame('edit'), row, original, original)
    game.send((BOX[target], 754))
    validate_edit(game.frame('edit'), row, target, original)


def change(game, member, target):
    try:
        open_and_tick(game, member, target)
    except RuntimeError as error:
        raise Untouched(f'{error}（還沒按確定，沒有改動任何人的職位）') from error
    game.send((502, 926))
    time.sleep(.7)
    a = game.frame('confirm')
    if '職位變更' in text(a[395:485, 300:700]):
        try:
            validate_prompt(a, target)
            if not checked(a, 411, 816):
                game.send((411, 816))
                a = game.frame('confirm')
                validate_prompt(a, target)
                require(checked(a, 411, 816), '未成功勾選今日不再提示')
        except RuntimeError as error:
            raise Untouched(f'{error}（還沒按確定，沒有改動任何人的職位）') from error
        game.send((663, 940))
    page(game)


def locate(roster, ref):
    matches = [m for m in roster if same(m['rows'][0], ref['rows'][0])]
    require(len(matches) == 1, f"無法唯一定位 {ref['name']}")
    return matches[0]


def verified_change(game, roster, member, target):
    change(game, member, target)
    after = read_roster(game)
    require(len(after) == len(roster), '聯盟人數改變，停止調職')
    matched = set()
    for old in roster:
        new = locate(after, old)
        matched.add(id(new))
        new['name'] = old['name']  # carry the original label across reordered scans
        if old['score'] != new['score']:
            # Members keep earning while a rescan takes tens of seconds. Check only
            # identity and rank here; run() re-plans with these fresh values.
            print(f"  {old['name']} 功勳 {old['score']} → {new['score']}")
        if old is not member:
            require(old['rank'] == new['rank'], '其他玩家的職位有變動')
    require(len(matched) == len(roster), '名單有重複')
    moved = locate(after, member)['rank'] == target
    if moved:
        print(f"已核對 {member['name']} → R{target}")
    return after, moved


def show(roster):
    for g in roster:
        print(f"  R{g['rank']}　{g['score']:>8}　{g['name']}")
    down, up = plan(roster, len(roster))
    for target, members in [(2, down), (3, up)]:
        for member in members:
            print(f"R{member['rank']} → R{target}　{member['name']}　{member['score']}")
    return down, up


def run(game, apply):
    roster = read_roster(game)
    down, up = show(roster)
    if not up:
        print('目前不需要調職')
        return
    if not apply:
        print('只掃描，沒有變更職位')
        return
    # One promotion per round, planned again from the latest scan each time, so merit
    # that changed meanwhile is honoured instead of stopping the run.
    for _ in range(len(up) + 5):
        down, up = plan(roster, len(roster))
        if not up:
            break
        candidate = up[0]
        demote = None
        if sum(m['rank'] == 3 for m in roster) == 20:
            demote = down[0]
            try:
                roster, moved = verified_change(game, roster, demote, 2)
            except Untouched:
                raise
            except (ValueError, RuntimeError):
                print(f"降職途中停止。若 R3 只剩 19 人，請把 {candidate['name']}（{candidate['score']}）"
                      f"升到 R3，或把 {demote['name']} 升回 R3")
                raise
            require(moved, '降職未生效，停止')
        promote = locate(roster, candidate)
        try:
            roster, moved = verified_change(game, roster, promote, 3)
        except (ValueError, RuntimeError):
            if demote:
                print(f"無法確認升職結果，請檢查 {demote['name']} 和 {promote['name']} 的職位")
            raise
        if not moved:
            if demote:
                # Only undo after a complete scan proved the promotion did not happen.
                print('升職未生效，恢復原職位')
                roster, restored = verified_change(game, roster, locate(roster, demote), 3)
                require(restored, '未能恢復，請手動核對')
            raise RuntimeError('升職未生效，停止')
        print('最新名單：')
        show(roster)
    require(plan(roster, len(roster)) == ([], []), '仍有未完成的調整')
    print('已重新核對全員職位，調整完成')


class Tee:
    """Print to the console and to a log file at the same time."""
    def __init__(self, stream, file):
        self.stream, self.file = stream, file

    def write(self, data):
        self.stream.write(data)
        self.file.write(data)
        self.file.flush()

    def flush(self):
        self.stream.flush()
        self.file.flush()


class Run:
    """One folder per run: log, every screen the bot looked at, the roster it read.
    Zipped at the end so it can be sent back as one file. Lives in out/rank/runs,
    which git ignores: the pictures show member names."""
    def __init__(self):
        import sys
        root = Path(__file__).resolve().parent / 'out' / 'rank' / 'runs'
        self.folder = root / time.strftime('%Y%m%d-%H%M%S')
        self.folder.mkdir(parents=True, exist_ok=True)
        self.count = 0
        log = open(self.folder / 'log.txt', 'a', encoding='utf-8')
        sys.stdout = Tee(sys.stdout, log)
        sys.stderr = Tee(sys.stderr, log)

    def step(self):
        self.count += 1
        return self.count

    def save(self, kind, image):
        small = cv2.resize(image, None, fx=.7, fy=.7, interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(self.folder / f'{self.step():03d}-{kind}.jpg'), small,
                    [cv2.IMWRITE_JPEG_QUALITY, 75])

    def finish(self):
        import shutil
        import sys
        for stream in (sys.stdout, sys.stderr):
            stream.flush()
        archive = shutil.make_archive(str(self.folder), 'zip', self.folder)
        print(f'完整紀錄（含畫面）：{archive}')


class NoRun:
    folder = None

    def save(self, *_):
        pass

    def step(self):
        return 0


RUN = NoRun()          # tests and imports record nothing


if __name__ == '__main__':
    import traceback
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='實際變更職位')
    args = parser.parse_args()
    RUN = Run()
    print(time.strftime('%Y-%m-%d %H:%M:%S'), '實際調職' if args.apply else '只掃描')
    code = 0
    game = None
    try:
        game = Game()
        print(f"遊戲視窗 {game.win['w']}×{game.win['h']}")
        run(game, args.apply)
    except (RuntimeError, ValueError) as error:
        traceback.print_exc()
        print(f'停止調職：{error}')
        code = 1
    except Exception as error:
        traceback.print_exc()
        print(f'停止調職：程式錯誤 {type(error).__name__}: {error}')
        code = 1
    finally:
        if code and game is not None and getattr(game, 'raw', None) is not None:
            RUN.save('停下時的原始畫面', game.raw)
        RUN.finish()
    raise SystemExit(code)
