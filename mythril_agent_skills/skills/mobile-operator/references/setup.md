# Setting up device control tools

Read only the section for the tool `mobile.py` named in `SETUP NEEDED (<tool>)`.
Install nothing unless the user agreed.

Contents:

- [AXe: iOS simulators](#axe-ios-simulators)
- [WebDriverAgent: iOS devices](#webdriveragent-ios-devices)
- [ADBKeyboard: Chinese and emoji on Android](#adbkeyboard-chinese-and-emoji-on-android)

## AXe: iOS simulators

```bash
brew install cameroncooke/axe/axe
axe --help >/dev/null && echo OK
```

Then run `mobile.py use <id>` again. The backend becomes `axe`.

## WebDriverAgent: iOS devices

WebDriverAgent (WDA) is the XCUITest server that Appium uses. It runs on the
iPhone or iPad. `mobile.py` talks to it over HTTP on port 8100.

### Already running?

The user may already run WDA, through Appium, Xcode, or a script of their own.
Ask for its URL, then check it:

```bash
python3 SKILL_PATH/scripts/wda_client.py status --url http://<ip>:8100
```

If it is `ready`, run `mobile.py use <id> --wda-url http://<ip>:8100` and stop
here.

### Build and start it

Requirements:

- macOS with Xcode 15 or later.
- The device is paired with this Mac, and Developer Mode is on (Settings ›
  Privacy & Security › Developer Mode).
- An Apple ID is added in Xcode › Settings › Accounts. A free account works,
  but its signing expires after 7 days, and then the build must run again.

1. **Ask the user for their Team ID.** It is 10 characters, shown in Xcode ›
   Settings › Accounts › the team, or at developer.apple.com › Membership. It
   is not a secret, but do not guess it. Do not read it from the keychain.

2. **Download the source** into the skill cache. Skip this if
   `WebDriverAgent.xcodeproj` is already there:

   ```bash
   WDA_DIR="$HOME/Library/Caches/mythril-skills-cache/mobile-operator/WebDriverAgent"
   if [ ! -d "$WDA_DIR/WebDriverAgent.xcodeproj" ]; then
     mkdir -p "$WDA_DIR"
     curl -fsSL https://github.com/appium/WebDriverAgent/archive/refs/heads/master.tar.gz \
       | tar -xz -C "$WDA_DIR" --strip-components 1
   fi
   ```

3. **Build it, install it and start it.** This runs until stopped, so start it
   as a background command, and keep it running for the session:

   ```bash
   cd "$WDA_DIR" && xcodebuild -project WebDriverAgent.xcodeproj \
     -scheme WebDriverAgentRunner -destination "id=$UDID" \
     -allowProvisioningUpdates DEVELOPMENT_TEAM="$TEAM_ID" \
     PRODUCT_BUNDLE_IDENTIFIER="com.$TEAM_ID.WebDriverAgentRunner" \
     test > "$WDA_DIR/xcodebuild.log" 2>&1
   ```

   The first build takes a few minutes. Watch the log with `grep`, and never
   read the whole log:

   ```bash
   grep -o 'ServerURLHere->[^<]*' "$WDA_DIR/xcodebuild.log" | tail -1
   grep -E 'error:|Testing failed|BUILD FAILED' "$WDA_DIR/xcodebuild.log" | tail -5
   ```

   | Log shows | Do |
   |---|---|
   | `ServerURLHere->http://192.168.x.y:8100` | WDA is running at that URL |
   | Signing or provisioning errors | Ask the user to open `WebDriverAgent.xcodeproj` in Xcode, select their team under Signing & Capabilities for the WebDriverAgentRunner target, then run step 3 again |
   | Untrusted developer, or the app will not launch | The user trusts it on the device: Settings › General › VPN & Device Management › their Apple ID › Trust. Then run step 3 again |
   | `Developer Mode disabled` | The user turns it on (see requirements) and restarts the device |

4. **Reach the port.**
   - **Same Wi-Fi:** use the URL from the log directly.
   - **USB only:** forward the port in the background, then use
     `http://127.0.0.1:8100`:

     ```bash
     brew install libimobiledevice   # once, with the user's consent
     iproxy 8100 8100 -u "$UDID"
     ```

5. **Connect:**

   ```bash
   python3 SKILL_PATH/scripts/wda_client.py status --url "$WDA_URL"
   python3 SKILL_PATH/scripts/mobile.py use "$UDID" --wda-url "$WDA_URL"
   ```

When the session ends, tell the user that `xcodebuild` (and `iproxy`, if
started) are still running, and stop them if they want. WDA stops when
`xcodebuild` stops. `skills-clean-cache` may delete the downloaded source,
which only means the next setup downloads it again.

## ADBKeyboard: Chinese and emoji on Android

`adb shell input text` types ASCII only. For anything else, `mobile.py type`
switches to the ADBKeyboard input method for the call, then restores the
user's own keyboard.

1. Download the latest APK from https://github.com/senzhk/ADBKeyBoard/releases
   into the skill cache (`mobile-operator/`).
2. Install and enable it:

   ```bash
   adb -s "$SERIAL" install -r "<path to the apk>"
   adb -s "$SERIAL" shell ime enable com.android.adbkeyboard/.AdbIME
   ```

   Some phones, such as Xiaomi/MIUI and OPPO, ask for confirmation on screen,
   or need "Install via USB" turned on in Developer options. Ask the user to
   allow it.

3. Run the `type` command again.
