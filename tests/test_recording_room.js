const test = require("node:test");
const assert = require("node:assert/strict");
const { next, range, suggested } = require("../panel/static/recording_room.js");

test("候选窗口遵循 A-B 的方向和实际时长，不添加分析余量", () => {
  assert.deepEqual(suggested({ start: 1.2, length: 35, rough: -7, duration: 55 }), [8.2, 35]);
  assert.deepEqual(suggested({ start: 0, length: 300, rough: 9, duration: 201 }), [0, 201]);
  assert.deepEqual(suggested({ start: 80, length: 30, rough: 4, duration: 100 }), [70, 30]);
  assert.equal(range(1.2, 34.6), "1.2–35.8 秒");
});

test("加入、查询、核对和分享是独立操作，静音确认后不能重复授权", () => {
  for (const [state, op] of Object.entries({ request: "approve", authorize: "publish", search: "find",
    candidate: "offer", consent: "accept", confirm: "share" })) assert.equal(next({ state })[1], op);
  for (const state of ["pending", "analyzing", "verifying", "ready"]) assert.equal(next({ state })[1], undefined);
  assert.equal(next({ state: "confirm", mine: false })[1], undefined);
});
