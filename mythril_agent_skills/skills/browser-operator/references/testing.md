# Testing a web app with browser-operator

Black-box GUI testing: desktop sites, mobile web pages, and canvas-heavy HTML5
games. It uses the same session and commands as SKILL.md; this file adds the
test loop, the per-target profiles and the report.

Not for: CI regression suites (the project under test should own its own
Playwright e2e tests for that), API-only testing, or native mobile apps (use
mobile-operator).

## Session for a test run

Launch a clean, separate browser so earlier logins and cached state cannot
mask a bug, and keep the evidence next to the project:

```bash
node $B start --launch --fresh --headless --url http://localhost:5173 \
  --evidence-dir ./browser-evidence/run-1
```

- Drop `--headless` when the user wants to watch.
- Add `--device iphone-14` (or `iphone-se`, `pixel-7`, `ipad`) for the mobile
  profile, and `--video` to record the run.
- Test in the user's own browser (`start --attach`) only when the test
  needs it, for example to reproduce a bug that needs their account, and only
  after they confirm (rule 5 of SKILL.md). Rules 4–6 then apply to every step.

Suggest gitignoring `browser-evidence/`. Never commit it.

## Test loop

1. **Plan.** Clarify the objective and acceptance criteria. If only a URL or
   "test it" was given, explore the page first, then order the test points by
   priority:
   - P0: main flows
   - P1: interaction feedback (loading, success and failure, disabled states)
   - P2: input boundaries
   - P3: layout and styling

   Show the plan, then start on P0 without waiting for confirmation.
2. **Prepare the environment.** Start or restart the dev server, seed test
   data, log in with a test account: whatever makes the feature reachable.
   Preparation is exempt from the black-box rules, with three limits:
   - Never trigger the behavior under test in advance.
   - When preparation is done, say so and stop touching the environment.
   - Record every preparation step for the report.
3. **Act, then observe.** Do one state-changing action per cycle and check its
   result two ways: the text output of the action (the diff, or `ui`), **and**
   a screenshot you actually look at (`shot --name t1-after-save`). Neither
   replaces the other, and you never conclude pass or fail without a viewed
   screenshot.
   - Locate targets from what you observed (refs and text in the listing,
     screenshot coordinates for canvas). Never guess selectors.
   - Never inject JavaScript with side effects: no dispatched events, no DOM
     or storage changes. Read-only `eval` is allowed as a last resort. In the
     canvas profile, a read-only debug hook is explicitly allowed.
   - A failed action is a finding, not something to work around. Record it
     and move on.
   - Check `console` after each test point. Page errors and failed requests
     are findings even when the UI looks right.
4. **Report.** See [Report format](#report-format).

## Profiles

### Desktop

The default. With `--headless`, the viewport is 1280x800; a visible window
uses its own size. Mouse and keyboard: `click`, `type`, `key`, `hover`,
`scroll`.

### Mobile

Start the session with `--device <preset>` before interacting. Each preset
sets the viewport, device scale factor, `isMobile`, `hasTouch` and a matching
user agent. Test portrait **and** landscape: run `stop`, then `start` again
with `--landscape`. Desktop browsers cannot verify touch behavior, so never
report mobile results from a desktop viewport.

Touch gestures:

- `tap --text …` sends a real touchscreen tap.
- `swipe X1,Y1 X2,Y2` sends a real touch sequence on Chromium.
- `long-press --ref eN` presses and holds.

**Touch vs pointer events: verify before trusting taps.** If taps seem to do
nothing, check what the page listens for:

- Pointer events (`pointerdown`, `pointerup`) respond to mouse and touch, so
  everything just works.
- Native touch handlers (`touchstart`, `touchmove`) need a touch device
  session (`--device`).
- To check: tap one control known to be touch-driven, take a screenshot and
  compare. If an element reacts to `click` but not to `tap`, report it as a
  finding: the app likely breaks the same way on real devices.

### Canvas

Canvas and WebGL apps (games, visualizations) do not show up in the listing,
so there are no refs to target. Adapt:

- **Interact by coordinates.** Use `click --xy X,Y` or `tap --xy X,Y`, read
  off a `shot` (image pixels = CSS pixels), or use the DOM controls around the
  canvas.
- **Verify with screenshots.** Compare before and after shots for each action.
  For an animation, capture two frames and confirm they differ.
- **Read-only debug hook.** If the dev build exposes one (e.g. `window.__game`),
  read it for state assertions such as score, phase or entity counts:
  `node $B eval "JSON.parse(JSON.stringify(window.__game))"`. Reads must have
  no side effects. If no hook exists, rely on screenshots and *recommend*
  adding one (see the next section). Never inject one.
- **Transient states** (toasts, hit effects, countdowns): capture before and
  after in the **same** `run` script, as close together as possible. Do not
  rely on re-running to reproduce. See
  [../examples/canvas-swipe.mjs](../examples/canvas-swipe.mjs) and
  [../examples/mobile-tap.mjs](../examples/mobile-tap.mjs).

## Recommendations for the project under test

Give the user these when the project makes testing harder than it should be:

1. **Prefer pointer events** (`pointerdown`, `pointermove`, `pointerup`) over
   native touch events: one code path works for mouse, touch and pen.
2. **Expose a dev-only debug hook** (e.g. `window.__game` in development
   builds) with read-only state such as score, phase and key entities. It takes
   a few lines of code and turns canvas assertions from screenshot-guessing
   into checks.
3. **Make randomness seedable** so a failing interaction can be replayed.
4. **Label controls** (visible text, `aria-label`, `<label for>`). Unlabelled
   icon buttons show up as a bare `button` in the listing, for test tools and
   screen readers alike.

## Report format

Write interleaved Markdown. For each test point, give:

- the action taken
- expected vs observed
- the verdict: pass, fail or blocked
- the screenshot paths that prove it

End with:

- the console errors, page errors and failed requests collected, with the step
  each occurred at
- any environment preparation performed
- any test point skipped as unsupported by the tooling

Every verdict needs a viewed screenshot behind it. A test point without
evidence is reported as unverified, never as passed.

## Rules

- **Black-box.** Test what a user can reach through the GUI. Side-effect-free
  reads (the listing, `read`, a dev debug hook) are the only code-level
  observations.
- **Separate testing from fixing.** Finish the test pass and report first, then
  fix if asked.
- **Report faithfully.** Never fake a success, never skip collecting evidence
  for a failure, and never report an unviewed screenshot as verified.
- **Clean up.** `stop` when the run is done (with `--video`, this writes the
  videos into the evidence dir).
