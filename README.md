# wild-water-world-autoplay

Automates the repetitive stage-grinding loop in **Wild Water World**
(瘋狂水世界) on macOS: skip the battle animation, retry on defeat, advance on
victory — over and over, without you sitting there clicking.

It works the same way a person does: it reads the text on screen and clicks
buttons. No game files are modified, no network traffic is intercepted, no
process memory is touched.

繁體中文說明：**[README.zh-TW.md](README.zh-TW.md)**

> **This is not a cheat.** It gives you nothing the game would not already
> give you, does not speed up combat, and does not change drop rates or win
> probability. It presses the same buttons you would press yourself.

---

## Who this is for

Built specifically for **Wild Water World**'s stage-grinding loop: the same
screens come around again and again — **Skip → retry on defeat → next stage on
victory → Start battle** — and the bot presses those buttons for you. It is not
a generic auto-clicker; on any game or screen it does not recognise it does
nothing.

**Before you start, make sure:**

| Condition | Notes |
|---|---|
| The game runs in a **window** on this Mac | Window title contains「水世界」. Not minimised, and not covered by other windows (when covered it can still see the button but will not click) |
| The game UI language is **Chinese** | It recognises the on-screen text 再戰一次 / 下一關 / 跳過 / 開戰, in Traditional or Simplified. Other languages will not work |
| You are on the **main screen**, the **stage screen** (the 開戰 button) or mid-battle | From the main screen it taps 闖關 in the bottom-left nav itself; starting on a result screen also works |
| Your team, stamina and resources are ready | It does not change teams, refill stamina or touch the shop |

On a screen it does not recognise (pop-ups, events, purchase screens, story
choices) it **does nothing and waits for you**. Return to one of the screens
above and it carries on by itself.

## Graphical interface (preview)

Double-click **開啟介面.command** in the main folder. Tabs for stage
grinding, city war and the workshop share one Start / Pause / Stop bar; the
last tab shows the records: per-stage time and attempts, and for the workshop
the energy spent, orders delivered and coins earned per run. The
workshop tab offers the same four run modes as `終端機版-工坊.command`, a choice
between the game's own auto-merge and the bot dragging the pieces itself, and pins
the order it is currently working on above the log. The notifications tab
picks which events (stuck, crashed, finished on its own, workshop energy) pop
up on the Mac and, through the free ntfy app, on a phone. *Update* and *Check*
buttons do what `更新程式.command` and `檢查環境.command` do. The interface only
runs the same `bot.py` / `siege_bot.py` / `workshop_bot.py` in the background (pause is the
PAUSE file, stop is the STOP file), so behaviour and logs are identical.

## Equipment forging (preview)

With the game on the equipment factory's forging screen (the 開始鍛造 button
visible), `終端機版-鍛造.command` or the GUI's 鍛造 tab forges until the player's
own materials run out: gun, armour and blade tabs in turn, each tier until fewer
than one batch is left. It waits out the forging (about 2 s at forging level 50)
and closes the reward screen. It never taps 加速 (speed-up), 快速兌換 (quick
exchange), 兌換 (exchange) or 自動鍛造 (auto-forge), so universal materials are
never spent; if quick exchange is ticked it does nothing. `--tabs`, `--tiers` and
`--keep-gold` narrow what it makes.

## City war mode (19:00–20:00 Taiwan time)

During the alliance city war, `終端機版-城戰.command` keeps sending fleets to the
city at the centre of the screen, repairing damaged ones first. Before
starting, the player puts the camera on the target city (tap it in the
left-hand list, then 前往). The bot then taps the centre of the screen to
open the city popup, taps 前往, and in the fleet dialog repairs damaged
fleets, selects intact idle ones and sends them. It stays on the map between
rounds so the player can watch how many enemies are still coming: it only
opens the city when the 我的艦隊 strip at the bottom left shows an idle
fleet, and closes the fleet dialog with its ✕ when nothing can be sent or
repaired (if the strip cannot be read it looks in every 20 seconds;
`--wait-in-dialog` restores the old behaviour of waiting inside the dialog). It never reads the left-hand list, which
is often longer than the screen. If tapping the centre stops opening the
popup, it notifies the player to move the camera back and keeps trying.
The 城市爭奪戰 overview panel is closed with its ✕, reward screens are
dismissed, and after 30 seconds on an unrecognised screen it stops tapping
and notifies. `--target 防守堡壘F2` adds a check that the popup title matches. It stops
at 20:00.

A fleet is sent when its status reads idle (no countdown) and no 維修
button is present; a damaged fleet always shows one. The button is found by
its text, and failing that, on a fleet known to be idle, by its colour — not
on other rows, where a blue `>>` button of unknown effect sits. Positions are
taken relative to each row's 遠征艦隊 label rather than as fractions of the
window, so a wider or rescaled Mac window does not shift them. The durability
bar is logged but not used: measured by position, it read full bars as
partial on a wider window.
Repair is always the wait-it-out kind; nothing that costs diamonds or speeds
anything up is ever tapped. When such wording shows up in the middle of the
screen the bot stops tapping, notifies once, and carries on only after a few
screenshots in a row without it; prizes on the reward screen (such as
"加速器", the speed-up item) don't count. The mode lives in `siege.py` (reading)
and `siege_bot.py` (loop), separate from the stage grinder.

## Requirements

- macOS 13 (Ventura) or later, Apple Silicon or Intel
- Wild Water World running in a window on the same Mac
- No Python or developer tools required — the installer provides them

OCR runs entirely on-device through Apple's Vision framework. Nothing is
uploaded and no model needs downloading.

## Installation

No tools need to be installed first — not git, not Xcode, not Python:

```bash
cd ~/Downloads && curl -fsSL https://github.com/livejiaquan/wild-water-world-autoplay/archive/refs/heads/main.tar.gz | tar xz && open wild-water-world-autoplay-main
```

Then double-click `第一次安裝.command` in the folder that opens, and
`更新程式.command` later to upgrade in place.

`git` is deliberately not used: on macOS it is a shim for the Xcode Command
Line Tools, so invoking it on a clean machine prompts for a 1-2GB download.
`curl` and `tar` are real system binaries. Fetching this way also avoids the
quarantine flag a browser download carries, so Gatekeeper does not block the
`.command` files, and their executable bits survive the tarball.

With git available, `git clone` and `git pull` work as usual.

The installer detects whether a usable Python is present and, if not,
provisions a self-contained one via [uv](https://github.com/astral-sh/uv).
Neither an administrator password nor Xcode Command Line Tools are needed.

### Granting permissions

Two macOS privacy permissions must be granted **to the terminal application**
that runs the script:

| Permission | Why |
|---|---|
| **Screen Recording** | Reads the game window's pixels. Without it the bot is blind. |
| **Accessibility** | Posts the click events. Without it the bot cannot act. |

`第一次安裝.command` opens the relevant System Settings panes automatically.
**Quit and reopen the terminal afterwards** — macOS only applies these
permissions to newly launched processes.

Verify at any time:

```bash
./檢查環境.command
```

## Usage

```bash
./終端機版-刷關.command                 # run
```

In the terminal, space pauses and resumes and `q` stops. Paused time counts
towards neither the stage duration nor the stuck-screen timeout.

Stop also with `Control-C`, or by creating a `STOP` file in the project root.

<details>
<summary>Command-line options</summary>

```bash
python3 waterbot/bot.py --check                   # environment and permissions
python3 waterbot/bot.py --list                    # list candidate windows
python3 waterbot/bot.py --dry-run                 # classify only, never click
python3 waterbot/bot.py --app 水世界               # window-title keyword
python3 waterbot/bot.py --interval 0.5            # seconds between frames
python3 waterbot/bot.py --stop-after-stage 900    # stop at a given stage
python3 waterbot/bot.py --max-stuck 300           # give up after N idle seconds
python3 waterbot/bot.py --max-clicks-per-min 20   # runaway brake
```
</details>

**Run `--dry-run` first.** It prints what it would click without clicking,
which is the cheapest way to confirm the detector is reading your build of the
game correctly.

## How it works

```mermaid
flowchart TD
    A[Capture game window<br/>every 0.5s] --> B[Vision OCR<br/>read all on-screen text]
    B --> C{Which strings<br/>are present?}

    C -->|再戰一次 / Retry| D[DEFEAT]
    C -->|下一關 / Next stage| E[VICTORY]
    C -->|result banner,<br/>but no button| F[NEEDS_HUMAN]
    C -->|跳過 / Skip| G[SKIPPABLE]
    C -->|N秒後可跳過戰鬥| H[BATTLE]
    C -->|開戰 / Start| I[STAGE_SELECT]
    C -->|闖關 in the bottom-left nav| R[MAIN_MENU]
    C -->|none of the above| J[UNKNOWN]

    D & E & G & I & R --> K{Is the button<br/>occluded?}
    K -->|yes| L[Skip this cycle<br/>log it]
    K -->|no| M[Post one click<br/>restore cursor]

    F --> N[Halt<br/>save screenshot + OCR dump]
    J --> O[Do nothing<br/>save screenshot + OCR dump]
    H --> P[Wait]

    M --> A
    L --> A
    O --> A
    P --> A
    N --> Q([Exit])

    style D fill:#ffd9d9,stroke:#c66
    style E fill:#d9f2d9,stroke:#6a6
    style F fill:#ffe9c9,stroke:#d93
    style J fill:#eee,stroke:#999
    style N fill:#ffe9c9,stroke:#d93
    style M fill:#d9e6ff,stroke:#69c
```

The bot uses the in-game *Skip* button rather than watching the full battle.
Cycle time depends mainly on how long until Skip becomes available; after a
click it does not wait a fixed delay but re-checks every 0.2 s and moves on the
moment the screen changes.

### Detection is text-based, and keys off buttons

Matching on text rather than image templates means the detector survives art
changes, and click targets come from the OCR-reported position, so window
resizing and display scaling are irrelevant.

Crucially, **buttons are the signal, not banners**. Result-screen banners use a
decorative typeface that OCR frequently mangles — `挑戰勝利` ("Victory") has
been observed decoding as `挑郫膀朻`, three characters wrong out of four —
while the `下一關` button on the same frame reads at confidence 1.00.

Matching strips trailing digits — the button legend is really `下一關(4)`, with
an auto-advance countdown — but is otherwise **exact against an explicit list of
known OCR variants**, with a tight length bound.

Fuzzy matching was tried and removed. Tolerating a single wrong character is
catastrophic for short keys: `城战`, `甙战` and `提战` all matched `开战`, twice
on a ¥648 purchase screen. Three-character keys are no safer, because
`下一页` and `下一级` are real words one character away from `下一關`. An
unrecognised misreading now falls through to `UNKNOWN`, where it is logged
with its OCR dump so the variant can be added deliberately. Missing a click
is cheap; a wrong click is not.

### Capture reads a window; clicks hit the screen

These are different mechanisms, and the asymmetry matters.

| | Mechanism | When the game is behind another window |
|---|---|---|
| **Capture** | `CGWindowListCreateImage` with `kCGWindowListOptionIncludingWindow` | Unaffected — the compositor keeps a per-window layer |
| **Click** | `CGEventPost` in global screen coordinates | **Lands on the window on top** |

So the bot can see a button it cannot click. Every click is therefore preceded
by an occlusion check (`covered_by()`); if anything overlaps the target point,
that cycle is skipped and logged.

> **In practice:** place the game window where your other windows will not
> cover it. Occluded, the bot is safe but idle.

`CGEventPostToPid`, which would avoid moving the cursor at all, was tested and
**does not deliver mouse events** on current macOS, foreground or background.
The global path is used instead, with the cursor warped back immediately
afterwards. Usefully, this does not raise the game window, so keyboard focus
stays with whatever you are using.

### Impact while running

Keyboard focus is never taken. The only interruption is the cursor jumping to
the button and back — about **150 ms, once per button press**. CPU use is
roughly 20% of one core.

## Safety behaviour

The game has an in-app purchase interface, so the bot is built to stop rather
than guess:

- **Unrecognised screens are never clicked** — screenshot and OCR dump only.
- **A result screen whose button cannot be read is waited out, not guessed.** On
  the victory screen *Back* and *Next stage* sit on the same row about 180 px
  apart, so a guessed coordinate could exit the stage instead of advancing.
  A story dialogue can briefly cover the button, so the bot waits and retries;
  the stuck-screen timeout ends the run if it never clears.
- **Occluded buttons are not clicked.**
- **Clicks that achieve nothing are escalated, not surrendered to.** After
  three clicks leave the screen unchanged, the next one activates the window
  first and hands focus back afterwards, which lands when a background click
  does not. After many more it posts a notification and backs off, but it
  never exits: quitting while nobody is watching wastes the whole session.
- **Display sleep is held off while running.** Once the display sleeps the
  game stops updating and synthetic clicks go nowhere, which is the likeliest
  reason an unattended run is found idle. The hold is released on exit.
- Automatic stop after 5 minutes on an unchanging screen.
- Automatic stop if the game window disappears.

## Progress record

Some stages take a long time, so each clear is recorded in `通關紀錄.txt` in
the **project root** — the folder holding `終端機版-刷關.command`, where a
non-technical user will actually look. The **newest clear is on top**, so the
latest progress is visible without scrolling:

```
關卡    通過時間            花了多久    試了幾次
────────────────────────
877     10/20 22:22:11      6分30秒     27 次
876     10/20 22:15:41      4分12秒     18 次
```

A record left in `waterbot/out/` by an earlier version is moved there on first
run and reversed into this order.

A clear is recorded when the bot **actually clicks 下一關**, not when the stage
number changes. OCR occasionally misreads a digit — 885 has been observed
reading as 835 — and keying off the number would turn a single misread into a
fabricated clear, or trip `--stop-after-stage` early. The click is something
the bot itself did, so it cannot be hallucinated by OCR; it counts only once
the victory screen has actually gone, so a click that did not register and had
to be repeated is not double-counted.

The stage number is kept as a label only, and is taken as the **majority of
recent readings**, reported as unknown when votes are short. It reuses frames
already being read, so it costs no extra OCR and does not slow the loop.

## Diagnostics

The progress record is in the project root (above); everything for
debugging lands in `waterbot/out/`:

| File | Contents |
|---|---|
| `run.log` | Chronological log. **Unrecognised screens dump every OCR string with its position and confidence.** |
| `run.csv` | One row per action, openable in Numbers or Excel |
| `shots/` | Screenshots captured when confused or stuck |

This is deliberately verbose so a failure can be diagnosed after the fact,
by someone who was not present. When reporting an issue, attach the tail of
`run.log` together with the matching image from `shots/`.

## Testing

All test material is captured from real gameplay; none of it is synthetic.

```bash
./waterbot/.venv/bin/python tests/test_detect.py                 # 7 regression cases
./waterbot/.venv/bin/python waterbot/replay_test.py <video> 0.5  # replay a recording
./waterbot/.venv/bin/python waterbot/scan_videos.py <dir> 3.0    # mine footage for unknown screens
```

`replay_test.py` feeds a screen recording through the detector frame by frame,
which makes the whole pipeline testable without the game running.
`scan_videos.py` mines footage for screens the detector does not yet handle.
`audit.py` goes further: it classifies sampled frames, draws the intended click
target on each, and lays them out as labelled contact sheets per state, so the
verdicts can be checked by eye rather than taken on trust.

Roughly 100 minutes of public footage was mined first, surfacing three defects
that would each have stalled the loop:

| Finding | Consequence if unfixed |
|---|---|
| The victory banner reads `挑戰勝利`, not `戰鬥勝利` | Victory never recognised |
| The button legend is `下一關(4)` with a countdown | Trailing digits broke matching |
| The banner frequently OCRs as `挑郫膀朻` | Unrecognisable; fixed by keying off the button |

A second pass over four further videos (1,048 sampled frames, visually audited)
found three more, two of them dangerous:

| Finding | Consequence if unfixed |
|---|---|
| `城战` / `甙战` / `提战` matched `开战` | **Clicking a ¥648 purchase screen** |
| `下一页` / `下一级` matched `下一關` | **Clicking an event-promo popup** |
| A story dialogue briefly covered the retry button | The run halted; the screen cleared 10s later |

After the fixes, the audited verdicts were: victory 10/10, stage-select 8/8,
skip 3/3, defeat 3/3 correct, with no missed actionable screen in the sampled
`UNKNOWN` frames.

Against the author's own 2-minute recording (stage 876, eight consecutive
defeats, 936×1618), the detector classified 242 frames with no
misclassification.

### Known limitations

1. **Only tested on the author's own setup** (where it runs stably). On a
   different machine, resolution or game version, run with `--dry-run` first
   to confirm the click targets are right.
2. **Game updates** that change wording or layout will require updating the
   keyword tables, which are collected at the top of `waterbot/detect.py`.

## Project layout

| Path | Purpose |
|---|---|
| `waterbot/bot.py` | Main loop and safety brakes |
| `waterbot/detect.py` | Screen classification — **keyword tables live here** |
| `waterbot/ocr.py` | Vision framework wrapper |
| `waterbot/winio.py` | Window discovery, capture, clicking, occlusion checks |
| `waterbot/runlog.py` | Logging |
| `waterbot/preflight.py` | Environment and permission self-check |
| `waterbot/replay_test.py` | Offline replay against a recording |
| `waterbot/scan_videos.py` | Footage mining for unhandled screens |
| `waterbot/audit.py` | Classify footage and render contact sheets for visual audit |
| `waterbot/probe_frames.py` | OCR dump for a single image |
| `waterbot/siege.py`, `siege_bot.py` | City-war screen reading and loop |
| `waterbot/forge.py`, `forge_bot.py` | Equipment-factory forging: screen reading and next step, loop and pre-tap checks |
| `gui/` | Tkinter interface: `app.py` window, `widgets.py` custom-drawn buttons and colours, `runner.py` starts / pauses / stops the existing scripts, `records.py` reads the progress record |
| `docs/game-knowledge.md` | **Game knowledge base** (Chinese): screens, positions, OCR misreads, game rules and outside sources, each marked as measured or second-hand |
| `tests/` | Regression suite and real-screen fixtures |

## Contributing

Issues and pull requests are welcome. If you are reporting a screen the bot
fails on, please attach the relevant `shots/` image and the corresponding
`run.log` excerpt — the OCR dump is usually enough to identify the fix.

If you are adding support for a new screen, add a fixture to `tests/fixtures/`
and a case to `tests/test_detect.py` alongside the change.

## License

[MIT](LICENSE)
