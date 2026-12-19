"""Offline review of alliance roster recordings. No game input."""
import argparse
import base64
import json
import re
from html import escape

from rank_plan import merit, plan
from collections import Counter
from pathlib import Path

import cv2
import numpy as np


def spans(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask, 0]))
    return zip(edges[::2], edges[1::2])


def sections(a):
    """Position and badge of each section header in reference coordinates."""
    pale = a[:, [141, 695]].min(axis=2) > 193
    # Downsampling can split the thin left edge where the badge overlaps it.
    # Measure height on the uninterrupted right side and check left coverage.
    for y, end in spans(pale[:, 1]):
        if 540 <= y and 43 <= end-y <= 60 and pale[y:end, 0].mean() >= .8:
            b, g, r = a[y+33:y+40, 161:173].mean(axis=(0, 1))
            if g > b + 30:
                yield int(y), 1
            elif b > g + 22:
                yield int(y), 3 if r > g else 2


def located_rows(a):
    ranks = list(sections(a))
    pale = a[:, [141, 695]].min(axis=2) > 193
    for y, end in spans(pale[:, 1]):
        if y < 600 or end > 1335 or not 120 <= end-y <= 133:
            continue
        if not ranks or ranks[0][0] > y:
            continue
        b, g, r = a[y+78, 735].astype(int)
        if b-r > 100:
            rank = next(k for t, k in reversed(ranks) if t < y)
            if rank in (2, 3):
                yield rank, int(y), a[y:y+126, 156:710].copy()


def visible_rows(frame):
    for rank, _, row in located_rows(cv2.resize(frame, (1004, 1440))):
        yield rank, row


def scan(path, rate=5):
    video = cv2.VideoCapture(str(path))
    if not video.isOpened():
        raise ValueError(path)
    fps = video.get(cv2.CAP_PROP_FPS)
    step = max(1, round(fps/rate))
    groups = []
    i = 0
    while video.grab():
        if i % step == 0:
            ok, frame = video.retrieve()
            if not ok:
                raise ValueError(i)
            for rank, row in visible_rows(frame):
                gray = cv2.cvtColor(row, cv2.COLOR_BGR2GRAY)
                key = gray[:46, 132:550]
                for group in groups:
                    if cv2.matchTemplate(key, group['key'], cv2.TM_CCOEFF_NORMED).max() > .87:
                        break
                else:
                    group = dict(key=key[10:-10, 4:-4].copy(), rows=[], ranks=Counter(),
                                 time=video.get(cv2.CAP_PROP_POS_MSEC)/1000)
                    groups.append(group)
                group['ranks'][rank] += 1
                if len(group['rows']) < 4:
                    group['rows'].append(row)
        i += 1
    video.release()
    return groups


def read_column(images, languages, scale=2):
    from ocr import ocr
    for start in range(0, len(images), 10):
        batch = images[start:start+10]
        img = cv2.resize(np.vstack(batch), None, fx=scale, fy=scale)
        lines = sorted(ocr(img, languages), key=lambda p: p[1])
        for i in range(len(batch)):
            yield ''.join(str(s) for s, x, y, _ in lines if y//(scale*50) == i)


def is_zero(image):
    # Vision may omit one character. Only accept an isolated outlined
    # zero with both the outer and inner dark loops of this game font.
    if image[:, 24:, 2].min() <= 160:
        return False
    ink = (image[:, :, 2] < 130).astype(np.uint8)
    boxes = cv2.connectedComponentsWithStats(ink)[2][1:]
    boxes = boxes[boxes[:, 4] > 3]  # ignore compression specks from the icon
    if len(boxes) != 2:
        return False
    x, y, w, h, _ = boxes[0]
    u, v, a, b, _ = boxes[1]
    return (13 <= w <= 17 and 19 <= h <= 23 and x < u and y < v
            and u+a < x+w and v+b < y+h and 4 <= a <= 9 and 10 <= b <= 15)


def read_names(groups):
    names = [g['rows'][0][:50, 133:] for g in groups]
    primary = list(read_column(names, ('zh-Hant', 'ja-JP', 'en-US')))
    fallback = [i for i, name in enumerate(primary) if not name or '>' in name]
    images = [names[i] for i in fallback]
    for i, ja, ko in zip(fallback, read_column(images, ('ja-JP',)), read_column(images, ('ko-KR',))):
        primary[i] = ko if re.fullmatch('[가-힣]+', ko) else ja

    return primary


def clean(text):
    """Undo common OCR slips in a merit value: spaces, comma for point, O for zero."""
    text = text.replace(' ', '').replace(',', '.').replace('，', '.')
    return re.sub(r'[Oo]', '0', text)


def recognize(groups, *, names=True):
    """Merit of each member. A saved row counts only when the glyph reader and OCR give
    the same value; a member needs at least one such row and no row that agrees on a
    different value. OCR alone misread 3 as 8 in a valid format, the glyph reader alone
    has no second opinion, together they let no wrong value through in the recordings."""
    from rank_digits import read, text_height
    primary = read_names(groups) if names else [''] * len(groups)
    flat = [(i, row[75:125, 322:452]) for i, g in enumerate(groups) for row in g['rows']]
    crops = [crop for _, crop in flat]
    height = text_height(crops)
    seen = [[] for _ in flat]
    for scale in (2, 3):         # each distinct image once per scale: no repeated votes
        for k, text in enumerate(read_column(crops, ('en-US',), scale)):
            seen[k].append(clean(text))
    agreed = [Counter() for _ in groups]
    notes = [[] for _ in groups]
    for k, (i, crop) in enumerate(flat):
        glyphs, cost = read(crop, height)
        if glyphs == '0':
            # Vision often drops a lone 0, so an empty read or the zero shape also confirms it.
            ok = is_zero(crop) or all(t in ('', '0') for t in seen[k])
        else:
            ok = glyphs is not None and glyphs in seen[k]
        if ok:
            agreed[i][glyphs] += 1
        notes[i].append(f"字形 {glyphs or '?'}（{cost:.3f}）OCR {seen[k]}{'' if ok else ' 不一致'}")
    for group, name, counter, note in zip(groups, primary, agreed, notes):
        group['name'] = name
        group['rank'] = group['ranks'].most_common(1)[0][0]
        group['score'] = next(iter(counter)) if len(counter) == 1 else '?'
        group['reads'] = note


def report(groups, path, expected):
    out = Path(__file__).resolve().parent / 'out' / 'rank'
    out.mkdir(parents=True, exist_ok=True)
    target = out / (path.name + '.html')
    counts = Counter(g['rank'] for g in groups)
    try:
        if any(max(g['ranks'].values()) <= sum(g['ranks'].values()) / 2
               or len(g['rows']) < 2 for g in groups):
            raise ValueError('職位或取樣數不足')
        down, up = plan(groups, expected)
        for label, players in [('降至 R2', down), ('升至 R3', up)]:
            for g in players:
                g['action'] = label
        summary = '　→　'.join(f"{g['action']}　{g['name']} {g['score']}" for g in down + up)
        summary = summary or '不用調整'
    except ValueError as error:
        summary = f'暫不建議調職，請核對資料（{error}）'

    print(path.name, counts, summary, target)
    records = [{k: v for k, v in g.items() if k not in ('key', 'rows', 'reads')} for g in groups]
    target.with_suffix('.json').write_text(json.dumps(records, ensure_ascii=False, indent=2))
    page = ['''<!doctype html><meta charset="utf-8"><title>聯盟職位核對</title>
<style>
body{font:16px system-ui;color:#123246;background:#f3f7fa;max-width:980px;margin:36px auto;padding:0 16px}
h2{font-size:19px;background:#075855;color:white;padding:18px;border-radius:10px}
table{width:100%;border-collapse:collapse;background:white}
td,th{text-align:left;padding:9px;border-bottom:1px solid #dae4ea}
img{width:290px;display:block}b{color:#076560}small{display:block;color:#586476}
.mark{background:#d9f7eb}p{line-height:1.7}
</style>''', f'<h1>{escape(path.name)}　聯盟職位核對</h1>',
            f'<p>R3　{counts[3]} 人　／　R2　{counts[2]} 人　／　共 {len(groups)} 人，預期 {expected} 人</p>',
            f'<h2>{escape(summary)}</h2>',
            '<p>離線試算，沒有操作遊戲。依右側功勳取前 20 名，同分保留現任。職位取影片中出現次數最多的一級。'
            '姓名由 OCR 轉錄，字形及符號請以右圖為準。時間為首次取樣位置。</p>',
            '<table><tr><th>職位</th><th>姓名</th><th>功勳</th><th>建議</th><th>影片原圖</th></tr>']
    for g in sorted(groups, key=lambda m: merit(m['score']) if m['score'] != '?' else -1, reverse=True):
        png = cv2.imencode('.png', g['rows'][0])[1]
        data = base64.b64encode(png).decode()
        style = 'mark' if 'action' in g else ''
        note = ' '.join(f'R{k}×{v}' for k, v in g['ranks'].items()) if len(g['ranks']) > 1 else ''
        page.append(f"""<tr class="{style}"><td>R{g['rank']}<small>{note}</small></td>
<td>{escape(g['name'])}<small>{g['time']:.1f} 秒</small></td><td>{g['score']}</td>
<td><b>{g.get('action', '—')}</b></td><td><img src="data:image/png;base64,{data}"></td></tr>""")
    target.write_text('\n'.join(page) + '</table>', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('videos', nargs='+', type=Path)
    parser.add_argument('--expected', type=int, required=True, help='R3 + R2 headcount')
    args = parser.parse_args()
    for path in args.videos:
        groups = scan(path)
        recognize(groups)
        report(groups, path, args.expected)
