// A virtual clock and fake media devices exercise the Streamlit lifecycle offline.
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {test} from "node:test";
import vm from "node:vm";

const js = await readFile(new URL("../src/ui/live_classroom.js", import.meta.url), "utf8");
const flush = () => new Promise(resolve => setImmediate(resolve));

function setup(initial = {}) {
  let now = 0, serial = 0, cleanup;
  const tasks = new Map(), events = new Map(), requests = [], sent = [], shots = [];
  const track = {stops: 0, stop() { this.stops++; }};
  const media = {getTracks: () => [track]};
  const navigator = {mediaDevices: {getUserMedia: async options => {
    requests.push(options);
    return media;
  }}};
  const buttons = {".start": {}, ".scan": {}, ".flip": {}, ".stop": {}, ".note": {}};
  const video = {style: {}, videoWidth: 1920, videoHeight: 1080, readyState: 4, play: async () => {}};
  const root = {isConnected: true, querySelector: s => s === "video" ? video : buttons[s]};
  const window = {
    addEventListener: (event, fn) => events.set(event, fn),
    removeEventListener: (event, fn) => { if (events.get(event) === fn) events.delete(event); }
  };
  const document = {
    ...window,
    createElement: () => ({
      getContext: () => ({drawImage: () => {}}),
      toDataURL(type) {
        shots.push([this.width, this.height, type]);
        return "data:image/jpeg;base64,ZmFrZQ==";
      }
    })
  };
  const render = vm.runInNewContext(js.replace("export default function", "function render") + "\nrender", {
    navigator, document, window, queueMicrotask, performance: {now: () => now},
    setTimeout(fn, delay) { tasks.set(++serial, {fn, at: now + delay}); return serial; },
    clearTimeout(id) { tasks.delete(id); }
  });
  function advance(ms) {
    const end = now + ms;
    while (tasks.size) {
      const [id, task] = [...tasks.entries()].sort((a, b) => a[1].at - b[1].at)[0];
      if (task.at > end) break;
      tasks.delete(id);
      now = task.at;
      task.fn();
    }
    now = end;
  }
  const data = {token: "test", ack: 0, limit: 6, done: false, error: "", ...initial};
  const emit = (name, sample) => sent.push({name, ...sample, at: now});
  function update(change, trigger = emit) {
    const old = cleanup;
    old?.();
    Object.assign(data, change);
    cleanup = render({parentElement: root, data: {...data}, setTriggerValue: trigger});
    return old;
  }
  update({});
  return {
    advance, update, track, video, navigator, root, document, events, requests, sent, shots, tasks,
    start: () => buttons[".start"].onclick(), scan: () => buttons[".scan"].onclick(),
    flip: () => buttons[".flip"].onclick(), stop: () => buttons[".stop"].onclick(),
    note: () => buttons[".note"].textContent,
    visible: name => !buttons["." + name].hidden, unmount: () => cleanup()
  };
}

test("Preview is explicit, silent and rear-facing. Every JPEG needs an acknowledgement", async () => {
  const t = setup();
  assert.equal(t.requests.length, 0);
  assert.equal(t.visible("scan"), false);
  await t.start();
  assert.equal(t.requests[0].audio, false);
  assert.equal(t.requests[0].video.facingMode.ideal, "environment");
  t.advance(2000);
  assert.deepEqual(t.shots, []);
  t.scan();
  t.scan();
  t.update({ack: 0}); // A duplicate render cannot authorize another sample.
  await flush();
  t.advance(1500);
  assert.equal(t.sent.length, 1);
  assert.deepEqual(t.shots[0], [1024, 576, "image/jpeg"]);
  assert.deepEqual(t.sent[0], {
    name: "sample", sequence: 1, token: "test", image: "data:image/jpeg;base64,ZmFrZQ==", at: 2000
  });
  const oldCleanup = t.update({ack: 1});
  oldCleanup();
  await flush();
  assert.equal(t.sent.length, 2);
  for (let sequence = 2; sequence < 6; sequence++) {
    t.update({ack: sequence});
    t.update({ack: sequence - 1}, () => { throw new Error("stale trigger"); });
    await flush();
    t.advance(699);
    assert.equal(t.sent.length, sequence);
    t.advance(1);
    assert.equal(t.sent.at(-1).sequence, sequence + 1);
  }
  assert.equal(t.track.stops, 1);
  assert.equal(t.video.srcObject, null);
  t.update({ack: 6, done: true});
  await flush();
  assert.match(t.note(), /complete/i);
  assert.equal(t.visible("start"), false);
  assert.equal(t.tasks.size, 0);
  assert.equal(t.requests.length, 1);
});

test("Stopping with a pending frame cannot auto-resume or send a duplicate", async () => {
  const t = setup({ack: 2});
  await t.start();
  t.scan();
  t.stop();
  assert.equal(t.track.stops, 1);
  await t.start();
  assert.equal(t.requests.length, 1);
  t.update({ack: 3});
  await flush();
  t.advance(3000);
  assert.equal(t.sent.length, 1);
  assert.equal(t.visible("start"), true);
  await t.start();
  t.scan();
  assert.deepEqual(t.sent.map(x => x.sequence), [3, 4]);
  t.update({ack: 4});
  t.stop();
  t.advance(5000);
  assert.equal(t.sent.length, 2);
});

test("Flipping stops the first camera and fits portrait and small frames without upscaling", async () => {
  const t = setup();
  await t.start();
  await t.flip();
  assert.equal(t.requests[1].video.facingMode.ideal, "user");
  assert.equal(t.track.stops, 1);
  t.video.videoWidth = 900; t.video.videoHeight = 1600;
  t.scan();
  t.video.videoWidth = 360; t.video.videoHeight = 640;
  t.update({ack: 1});
  t.advance(700);
  assert.deepEqual(t.shots, [[576, 1024, "image/jpeg"], [360, 640, "image/jpeg"]]);
  t.stop();
});

test("Permission timeout, token replacement and unmount discard late media", async () => {
  for (const cancel of [t => t.advance(16000), t => t.update({token: "fresh"}), t => t.unmount()]) {
    const t = setup();
    let resolve;
    t.navigator.mediaDevices.getUserMedia = () => new Promise(r => { resolve = r; });
    const waiting = t.start();
    cancel(t);
    await flush();
    resolve({getTracks: () => [t.track]});
    await waiting;
    assert.equal(t.track.stops, 1);
    assert.equal(t.video.srcObject, null);
    assert.equal(t.shots.length, 0);
  }
});

test("Camera release covers hidden, offline, lost track, detached DOM and unmount", async () => {
  for (const cancel of [
    t => { t.document.hidden = true; t.events.get("visibilitychange")(); },
    t => t.events.get("pagehide")(), t => t.events.get("offline")(),
    t => t.track.onended(), t => t.video.onerror(),
    t => { t.root.isConnected = false; }, t => t.unmount()
  ]) {
    const t = setup();
    await t.start();
    t.scan();
    t.update({ack: 1});
    cancel(t);
    await flush();
    t.advance(2000);
    assert.equal(t.track.stops, 1);
    assert.equal(t.sent.length, 1);
    t.unmount();
    await flush();
    assert.equal(t.tasks.size, 0);
    assert.equal(t.events.size, 0);
  }
});

test("An idle preview, stalled server and rejected frame cannot leave a camera running", async () => {
  const t = setup();
  await t.start();
  t.advance(61000);
  assert.equal(t.track.stops, 1);
  assert.equal(t.shots.length, 0);
  assert.equal(t.visible("start"), true);
  await t.start();
  t.scan();
  t.advance(31000);
  assert.equal(t.track.stops, 2);
  assert.equal(t.sent.length, 1);
  assert.match(t.note(), /restart/i);
  const f = setup();
  await f.start();
  f.scan();
  f.update({error: "Unable to continue."});
  assert.equal(f.track.stops, 1);
  assert.equal(f.note(), "Unable to continue.");
});

test("Camera denial, zero-sized frames and failed transport release safely", async () => {
  const t = setup();
  t.navigator.mediaDevices.getUserMedia = async () => { throw new Error("denied"); };
  await t.start();
  assert.equal(t.visible("start"), true);
  assert.match(t.note(), /permission/i);
  const f = setup();
  await f.start();
  f.video.videoWidth = 0;
  f.scan();
  assert.equal(f.sent.length, 0);
  assert.equal(f.track.stops, 1);
  const u = setup();
  u.update({}, () => Promise.reject(new Error("offline")));
  await u.start();
  u.scan();
  await flush();
  assert.equal(u.track.stops, 1);
  assert.equal(u.tasks.size, 0);
});

test("A noisy JPEG is compressed further, and an oversized retry is never sent", async () => {
  const t = setup();
  const large = "data:image/jpeg;base64," + "A".repeat(1_400_000);
  const qualities = [];
  t.document.createElement = () => ({
    getContext: () => ({drawImage() {}}),
    toDataURL(type, quality) {
      qualities.push(quality);
      return qualities.length === 2 ? "data:image/jpeg;base64,ZmFrZQ==" : large;
    }
  });
  await t.start();
  t.scan();
  assert.equal(t.sent.length, 1);
  assert.ok(qualities[1] < qualities[0]);
  t.update({ack: 1});
  t.advance(700);
  assert.equal(t.sent.length, 1);
  assert.equal(t.track.stops, 1);
});

test("A finished response cancels an outstanding shot even without a final acknowledgement", async () => {
  const t = setup();
  await t.start();
  t.scan();
  t.update({done: true});
  t.update({ack: 1, done: false});
  t.advance(40000);
  assert.equal(t.track.stops, 1);
  assert.equal(t.sent.length, 1);
  assert.equal(t.tasks.size, 0);
  assert.equal(t.visible("start"), false);
});
