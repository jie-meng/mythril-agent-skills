---
name: mobile-operator
description: >
  Operates a connected Android or iOS device — phone, tablet, Android emulator
  or iOS simulator — by tapping, typing, scrolling, launching apps and walking
  through multi-step flows. A bundled script works from a compact text UI tree
  instead of screenshots, verifies every action, and prints only what changed,
  so long sessions stay reliable and cheap. Lists the connected devices and asks
  which one to use unless the user named it, then picks the control backend: adb
  (Android), AXe (iOS simulator) or WebDriverAgent (iOS device), offering a
  one-time setup when an iOS tool is missing. Use when the user asks to operate,
  tap, fill in, test or automate something on a device, e.g. "操作手机",
  "帮我在手机上点一下", "操作平板", "在模拟器里走一遍流程", "在 iPhone 上打开",
  "operate my phone", "tap X on the emulator". To look at the screen once without
  acting, use android-screen-reader or ios-screen-reader instead.
license: Apache-2.0
---

# Mobile Operator

Drive a connected device with `SKILL_PATH/scripts/mobile.py`. Every command
prints a few lines of text, so a long session never fills the context with
images.

```bash
M="python3 SKILL_PATH/scripts/mobile.py"
```

## Rules

1. **Work from text, not images.** Use `ui` and the change summary each action
   prints. Take a screenshot (`shot`) only when the listing ends with
   `NOTE: … take a screenshot`, or when you need something only pixels show
   (colors, pictures, charts, a captcha, a game). Never read the same
   screenshot twice, and never take a new one of a screen that has not changed.
2. **Do one action at a time and read its result.** Each action re-reads the
   screen and prints what changed. Decide the next step from that output, never
   from what you expected to happen.
3. **Target by text or id.** Use `--text` or `--id` first, then `--index N`
   from the latest `ui`. Use raw coordinates (`--xy`, `--img-xy`) only for
   screens without a UI tree.
4. **Ask before anything you cannot undo.** That means paying, placing an
   order, submitting a form, sending a message, deleting, or changing account
   or system settings. Never type passwords, PINs or payment codes, and never
   unlock the device: ask the user to do it.
5. **Hand screenshot-heavy work to a subagent.** When a screen exposes no tree
   (game, canvas, some WebViews) and you need many screenshots, give that part
   to a subagent if your tool has them. It reads the images and returns text,
   so your own context stays clean.

## Step 1: Pick the device

```bash
$M devices
```

```
1. [android physical] Pixel 8 id=R3CT704XXXX → operate via adb
2. [ios physical] My iPad — iPad (9th generation) (27.2.1) id=00008030-… → read-only: screenshots (WebDriverAgent not reachable at http://127.0.0.1:8100)
3. [ios simulator] iPhone 17 (iOS 26.5) id=4FA3… → operate via axe
```

- **The user named a device** ("the simulator", "my iPad", "Android"): select
  it directly, without asking.
  - `$M use --kind simulator` or `$M use --kind emulator` for an iOS simulator
    or Android emulator.
  - `$M use --platform android` or `$M use --platform ios`.
  - `$M use ipad` matches part of the name, model or id.
- **The user did not name one:** run `$M use`.
  - With exactly one usable device, it is selected.
  - With several, the command exits with code 3 and prints the candidates. Ask
    the user to pick one (use the `ask_user` tool, or ask inline), then run
    `$M use <number>`.
- **A row marked `unusable: unauthorized`, `offline` or `unreachable`:** tell
  the user what to fix.
  - Android: confirm the USB debugging prompt on the phone.
  - iOS: unlock the device, plug it in, or join the same Wi-Fi.

`use` prints the first screen listing, so you can act right away.

## Step 2: Check the backend and offer setup once

| Backend | Device | What works |
|---|---|---|
| `adb` | Android phone, tablet, emulator | Everything |
| `axe` | iOS simulator with AXe installed | Everything |
| `wda` | iOS device (or simulator) with WebDriverAgent reachable | Everything |
| `screenshot` | iOS without AXe or WDA | `shot`, `launch`, `apps` only, no UI tree and no taps |

When a command exits with code **4** (`SETUP NEEDED (<tool>)`):

1. **The message says the user already declined:** do not ask again. Continue
   with `shot`, and tell the user which step to do by hand. On a physical
   iPhone without WDA, nothing can be tapped from here.
2. **Otherwise ask once per conversation.** Offer two choices: set it up now
   (recommended), or screenshots only.
   - **Set it up:** follow [references/setup.md](references/setup.md) for the
     tool:
     - `axe`: one `brew install`
     - `wda`: build WebDriverAgent onto the device, or use one already running
     - `adbkeyboard`: needed to type Chinese or emoji on Android

     Then run `$M use <id>` again (add `--wda-url URL` for WDA).
   - **Screenshots only:** run `$M setup-declined <tool>`, so later commands
     stop asking. Then continue read-only.

## Step 3: Operate

| Goal | Command |
|---|---|
| List the screen | `$M ui` (`--all` keeps bare containers) |
| Tap | `$M tap --text "立即投保"` · `--id btn_buy` · `--index 7` · `--long` |
| Pick among duplicates | `$M tap --text "确定" --nth 2` (order as printed) |
| Type | `$M type "hello" --into "搜索"` · `--into-index 3` · `--clear` · `--enter` |
| Keys | `$M key back` · `home` · `enter` · `delete` · `recent` · `wake` |
| Scroll | `$M scroll down` (shows content below) · `--in-index 6` · `--distance 0.3` |
| Find off-screen text | `$M scroll-to "我的保单" --max 8` |
| Wait for loading | `$M wait --text "支付成功" --timeout 20` · `--gone` |
| Apps | `$M apps --grep alipay` · `$M launch com.eg.android.AlipayGphone` |
| Screenshot | `$M shot` (1280 px JPEG) · `--crop x,y,w,h` for small text |
| Tap on the screenshot | `$M tap --img-xy 295,640` (image coordinates, mapped for you) |
| Session info | `$M status` |

Each action prints the target, then what changed. When the action opened a new
page, it prints the whole new listing (`new screen:`), numbered for the next
`--index`. Otherwise it prints a short diff:

```
tapped [3] Switch desc="Wi-Fi" id=switch_widget @960,612 tap checked
app: com.android.settings/.SubSettings
screen changed: +1 / -1 elements
  + Switch "Wi-Fi" unchecked
  - Switch "Wi-Fi" checked
```

Add `--show` to always get the full new listing.

How to read the result:

- **`no visible change`:** the tap may have missed, the element may be
  disabled, or the screen may still be loading. Run `ui` or `wait`, or try the
  element's parent. Do not repeat the same tap more than twice.
- **`screen changed`, with a dialog, permission prompt or ad listed:** deal
  with it first. Ask the user before you accept a permission.
- **`no element with text …`:** run `ui`. The text may differ slightly, may be
  off screen (`scroll-to`), or may live in a WebView that the tree does not
  expose (`shot`).

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 1 | Error: read the message |
| 3 | Several matches: ask the user, or narrow with `--nth`, `--index` or a selector |
| 4 | A tool must be set up first (Step 2) |

## Troubleshooting

| Symptom | Do |
|---|---|
| `screen Dozing (off)` | `$M key wake`, then `ui` |
| `lock screen` | Ask the user to unlock. Never type a passcode |
| Listing ends with `NOTE: … take a screenshot` | `$M shot`, then act with `tap --img-xy` |
| UI dump fails (animation, video, game) | Same as above. `ui` again after it settles |
| Chinese text on Android fails (exit 4 `adbkeyboard`) | Step 2. Without ADBKeyboard, ask the user to type it |
| iOS has no back key | `key back` swipes from the left edge, or tap the screen's Back button |
| Mini-program or WebView with partial text | `scroll-to` and `wait` still work on what is exposed. `shot --crop` for the rest |
| WDA errors after a while | WDA stopped. Restart it (references/setup.md), then `$M use <id> --wda-url URL` |

Session state lives in the skill cache (`mobile-operator/session.json`).
Screenshots go to a per-session folder next to it. Both are skill-managed:
read, overwrite or delete them freely.

## Reporting

While working, keep updates to a line: what you did and what the screen shows
now. At the end, summarize the steps taken, the final screen, and anything the
user still has to do by hand: unlocking, paying, entering a code, or steps
skipped because a tool was declined.
