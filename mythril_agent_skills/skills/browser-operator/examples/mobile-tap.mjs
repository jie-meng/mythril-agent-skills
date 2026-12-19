// browser-operator `run` script — mobile profile: tap a point and capture the
// transient feedback (toast, ripple, highlight) right after it, in one run.
//
// Usage (inside a session started with --device):
//   node SKILL_PATH/scripts/browser.mjs run SKILL_PATH/examples/mobile-tap.mjs -- 195 420
//
// Ordinary taps do not need a script — use `tap --text …`. Reach for `run`
// only when two things must happen closer together than separate commands
// allow.

export default async function ({ helpers, args }) {
  const x = Number(args[0] ?? 195);
  const y = Number(args[1] ?? 420);
  const before = await helpers.shot("before-tap");
  await helpers.tap(x, y);
  await helpers.sleep(150); // inside the feedback animation
  const during = await helpers.shot("during-feedback");
  await helpers.sleep(1500);
  const after = await helpers.shot("after-feedback");
  return { tapped: [x, y], touch: helpers.hasTouch, before, during, after };
}
