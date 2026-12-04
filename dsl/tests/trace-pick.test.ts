import assert from "node:assert/strict";
import { test } from "node:test";
import { compileProject } from "../src/api.ts";
import { withWebGame } from "../src/trace.ts";

const SOURCE = `game Picking 2d
state rolls: float = 0
entity Floor { mesh box { width 4 height 4 } }
entity Coin {
  mesh sphere { radius 0.5 }
  on update { rolls += rand() }
}
entity Invisible {}
spawn Floor at (0, 0)
spawn Coin at (0, 0)
spawn Coin at (3, 0)
spawn Invisible at (0, 0)
`;

// Run the generated modules with a minimal DOM that records canvas output and messages.
const DOM = `import { page, shell } from '../shell.js';
const strokes = [], sent = [], windowEvents = new Map(), canvasEvents = new Map();
const context = new Proxy({ strokeRect(...args) { strokes.push(args); }, stroke() { strokes.push('circle'); } }, {
  get(target, key) { return key in target ? target[key] : shell; },
});
const canvas = {
  getContext() { return context; },
  getBoundingClientRect() { return { left: 20, top: 40, width: 640, height: 360 }; },
  addEventListener(type, fn) { canvasEvents.set(type, fn); },
};
page.document = { getElementById(id) { return id === 'game' ? canvas : shell; },
  addEventListener() {}, documentElement: { dataset: {} } };
page.parent = { postMessage(message, origin) { sent.push({ message, origin }); } };
page.addEventListener = (type, fn) => windowEvents.set(type, fn);
let frame;
page.requestAnimationFrame = fn => { frame = fn; };
page.test = { strokes, sent, render() { frame(performance.now()); }, click() {
  canvasEvents.get('click')?.({ button: 0, clientX: 340, clientY: 220 });
}, message(data, parent = true) {
  windowEvents.get('message')?.({ source: parent ? page.parent : {}, data, origin: 'http://creator.test' });
} };
`;

type Pick = { entityType: string; entityId: number; x: number; y: number };
type Trace = { setInspectMode(enabled: boolean): void; highlight(entityType: string | null): void;
  pickAt(x: number, y: number): Pick | null };
type TestPage = {
  __rjTrace: Trace;
  __rj: { reset(seed: number): unknown; step(): unknown; observe(): unknown };
  test: { strokes: unknown[]; sent: { message: { type: string } & Partial<Pick>; origin: string }[];
    render(): void; click(): void; message(data: unknown, parent?: boolean): void };
};

function withTrace(run: (page: TestPage) => void) {
  const result = compileProject([{ path: "main.rj", source: SOURCE }]);
  assert.ok(result.ok, JSON.stringify(result.diagnostics));
  const files: [string, string][] = result.files.map(({ path, content }) =>
    [path, path === "src/main.js" ? `import './test-dom.js';\n${content}` : content]);
  files.push(["src/test-dom.js", DOM]);
  return withWebGame(files, page => run(page as unknown as TestPage));
}

test("generated game picks the topmost drawn entity and outlines all live instances of its type", async () => {
  await withTrace(({ __rjTrace: trace, __rj: game, test: dom }) => {
    assert.ok(trace, "generated runtime exposes __rjTrace");
    game.reset(7);
    assert.deepEqual(trace.pickAt(640, 360), { entityType: "Coin", entityId: 2, x: 640, y: 360 });
    assert.equal(trace.pickAt(650, 370)?.entityType, "Floor");
    assert.equal(trace.pickAt(0, 0), null);
    assert.equal(trace.pickAt(Number.NaN, 360), null);
    trace.highlight("Coin");
    dom.render();
    assert.deepEqual(dom.strokes, ["circle", "circle"]);
    trace.highlight(null);
    dom.render();
    assert.equal(dom.strokes.length, 2);
  });
});

test("inspect messages only accept the parent and leave deterministic steps and input state intact", async () => {
  await withTrace(({ __rjTrace: trace, __rj: game, test: dom }) => {
    assert.ok(trace, "generated runtime exposes __rjTrace");
    game.reset(7);
    const baseline = [game.step(), game.step()];
    game.reset(7);
    const first = game.step();
    const picks = () => dom.sent.filter(({ message }) => message.type === "ruojing:entity-picked");
    dom.click();
    dom.message({ type: "ruojing:set-inspect", enabled: "true" });
    dom.message({ type: "ruojing:set-inspect", enabled: true }, false);
    dom.click();
    assert.deepEqual(picks(), []);
    dom.message({ type: "ruojing:set-inspect", enabled: true });
    dom.click();
    assert.deepEqual(picks().map(({ message }) => message), [
      { type: "ruojing:entity-picked", entityType: "Coin", entityId: 2, x: 640, y: 360 },
    ]);
    dom.message({ type: "ruojing:highlight-entity", entityType: "Floor" });
    dom.message({ type: "ruojing:highlight-entity", entityType: 14 });
    dom.render();
    assert.equal(dom.strokes.length, 1);
    trace.setInspectMode(false);
    dom.click();
    assert.equal(picks().length, 1);
    assert.deepEqual([first, game.step()], baseline);
  });
});
