import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { writeOutputs } from "../src/output.ts";

test("a modified generated file prevents every write in a rebuild", () => {
  const root = mkdtempSync(join(tmpdir(), "rj-output-"));
  try {
    writeOutputs(root, new Map([["index.html", "first"], ["main.js", "original"]]));
    writeFileSync(join(root, "main.js"), "hand edited");
    assert.throws(() => writeOutputs(root, new Map([["index.html", "new"], ["main.js", "new"]])), /RJD4002/);
    assert.equal(readFileSync(join(root, "index.html"), "utf8"), "first");
    assert.equal(readFileSync(join(root, "main.js"), "utf8"), "hand edited");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("rebuild removes obsolete owned assets and preserves other files", () => {
  const root = mkdtempSync(join(tmpdir(), "rj-output-"));
  try {
    writeOutputs(root, new Map([["index.html", "first"], ["assets/old.txt", "old"]]));
    writeFileSync(join(root, "notes.txt"), "mine");
    writeOutputs(root, new Map([["index.html", "second"]]));
    assert.equal(existsSync(join(root, "assets/old.txt")), false);
    assert.equal(readFileSync(join(root, "notes.txt"), "utf8"), "mine");
    assert.throws(() => writeOutputs(root, new Map([["../outside.txt", "bad"]])), /Invalid generated path/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
