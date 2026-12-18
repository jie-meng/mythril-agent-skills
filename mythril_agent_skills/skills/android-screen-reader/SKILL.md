---
name: android-screen-reader
description: >
  Reads the current screen of a connected Android device via adb, preferring the
  uiautomator UI hierarchy for exact text and controls and falling back to a
  screenshot for visual-only screens. Use when the user wants to know what is on
  a phone or tablet screen, extract UI text, or debug Android app state, or
  mentions adb, screencap, uiautomator, or connected Android devices. To tap,
  type or run a multi-step flow, use mobile-operator.
license: Apache-2.0
---

# Android Screen Reader

Read the current screen of a connected Android device and report what is visible
accurately and concisely, as text whenever possible: a screenshot costs far more
context than the same screen as a list of elements.

## Step 1 — Pre-flight

Verify `adb` is available:

```bash
adb version
```

If missing, tell the user to install Android Platform Tools:
- macOS: `brew install android-platform-tools`
- Linux: package manager or https://developer.android.com/studio/releases/platform-tools
- Windows: download from the link above and add to `PATH`

## Step 2 — Device discovery and selection

```bash
python3 SKILL_PATH/scripts/android_adb.py devices
```

```
1. [physical] Pixel 8 serial=R3CT704XXXX state=device transport=usb
2. [emulator] sdk gphone64 arm64 serial=emulator-5554 state=device transport=emulator
```

Only rows with `state=device` are usable:

| State | Meaning |
|---|---|
| `device` | Ready |
| `unauthorized` | USB debugging prompt not confirmed on the phone |
| `offline` | Device not responding |

**0 usable devices** → Stop. Tell the user to connect a device with USB debugging
enabled (Settings → Developer options → USB debugging).

**1 usable device** → Proceed automatically.

**Multiple usable devices** → If the user's request already names one ("the
emulator", "my Pixel"), pick it. Otherwise present the numbered list and use the
`ask_user` tool (or ask inline if unavailable) to let the user pick one.

Store the chosen serial as `SERIAL`.

## Step 3 — Read the screen as text (primary)

```bash
python3 SKILL_PATH/scripts/android_adb.py read --serial "$SERIAL"
```

The script dumps the UI hierarchy (`uiautomator`), keeps the 50+ KB of XML to
itself, and prints the foreground app plus one numbered line per element with
its text, description, resource id, tap point and state:

```
app: com.android.settings/.Settings
[1] TextView "Network & internet" @540,612 tap
[2] Switch desc="Wi-Fi" id=switch_widget @960,612 tap checked
```

It also flags a screen that is off or locked: ask the user to wake or unlock
it, and never type a passcode. Add `--all` to keep bare layout containers.

**The listing alone is enough** for standard Android UI (text, buttons, lists,
dialogs, menus). Never read the raw XML into the conversation.

## Step 4 — Screenshot (only when needed)

Take a screenshot when:

- `read` fails (commonly while the screen animates, plays video, or runs a
  game)
- the listing ends with `NOTE: … take a screenshot`, which means the hierarchy
  is empty, nearly empty, or a WebView exposes little text
- the question is about something only pixels show: colors, images, charts,
  layout

Create a run directory in the skill cache, then capture:

```bash
if [[ "$(uname -s)" == "Darwin" ]]; then
  CACHE_ROOT="$HOME/Library/Caches/mythril-skills-cache"
else
  CACHE_ROOT="${XDG_CACHE_HOME:-$HOME/.cache}/mythril-skills-cache"
fi
mkdir -p "$CACHE_ROOT/android-screen-reader"
RUN_DIR=$(mktemp -d "$CACHE_ROOT/android-screen-reader/XXXXXXXX")
python3 SKILL_PATH/scripts/android_adb.py screenshot --serial "$SERIAL" \
  --out "$RUN_DIR/screen.png"
```

PowerShell: the cache root is `$env:LOCALAPPDATA\mythril-skills-cache`; create
`android-screen-reader\<random>` under it and pass that path to `--out`.

The script prints the path of a **downscaled JPEG** (1280 px long side, about
10x smaller than the PNG). Read that file, not the PNG: every image stays in
the conversation and is resent on each turn, so full-size screenshots exhaust
the request size quickly. For small text, crop the region in device pixels
instead of enlarging the whole image: `--crop x,y,w,h`.

A completely black screenshot usually means the app sets `FLAG_SECURE`
(banking, DRM video). Report that rather than guessing the content.

Combine both sources when both were captured: the listing for exact strings, the
screenshot for visual context. Read each screenshot once; do not capture the
same unchanged screen again.

Files in the run directory are skill-managed cache artifacts; leave them for
`skills-clean-cache`.

## Output format

Report what is visible with this structure:

1. **Active app / screen** — which app and which screen or activity
2. **Visible text** — quote exact strings where they matter
3. **Controls and interactive elements** — buttons, inputs, menus, dialogs
4. **Unusual state** — errors, warnings, loading spinners, permission dialogs
5. **Most likely next action** — what the user probably intends to do next

When multiple devices were connected, open with which device was read (serial and
model). Keep the report concise — the user wants to understand the screen at a
glance, not read a transcript of the XML.

This skill only reads. To tap, type, scroll, or run a multi-step flow on the
device, use the `mobile-operator` skill.
