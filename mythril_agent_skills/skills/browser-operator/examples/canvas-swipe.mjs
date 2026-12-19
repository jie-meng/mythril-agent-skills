// browser-operator `run` script — canvas profile: swipe across a canvas game
// and capture before/after frames in the same run, then read the dev-only
// debug hook if the app exposes one.
//
// Usage (inside a session, e.g. `start --launch --device iphone-14 --url …`):
//   node SKILL_PATH/scripts/browser.mjs run SKILL_PATH/examples/canvas-swipe.mjs
//
// Copy and adapt it: it shows the shape of a timing-critical step, not a
// universal test. A `run` script executes inside the session daemon, against
// the same live page every other command uses.

export default async function ({ page, helpers }) {
  const { width, height } = await page.evaluate(() => ({
    width: window.innerWidth,
    height: window.innerHeight,
  }));

  const before = await helpers.shot("before-swipe");
  // Horizontal drag across the middle — adjust to the game's gesture area.
  await helpers.swipe({
    fromX: Math.round(width * 0.7),
    fromY: Math.round(height * 0.5),
    toX: Math.round(width * 0.3),
    toY: Math.round(height * 0.5),
  });
  await helpers.sleep(300); // let the frame render
  const after = await helpers.shot("after-swipe");

  // Read-only debug hook: allowed because it only reads what the dev build
  // exposes. Never write to it.
  const hook = await page.evaluate(() =>
    typeof window.__game === "undefined"
      ? null
      : JSON.parse(JSON.stringify(window.__game, (k, v) => (typeof v === "function" ? undefined : v))),
  );

  return { before, after, hook, touch: helpers.hasTouch };
}
