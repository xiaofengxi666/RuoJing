import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { BUILD_CAPABILITIES, DSL_TARGETS } from "../src/capabilities.ts";
import { TARGETS } from "../src/api.ts";

test("compiler targets and CLI capabilities match the shared delivery contract", () => {
  const cli = fileURLToPath(new URL("../src/cli.ts", import.meta.url));
  const response = spawnSync(process.execPath, [cli, "capabilities"], { encoding: "utf8", windowsHide: true });
  assert.equal(response.status, 0, response.stderr);
  const { ok, ...capabilities } = JSON.parse(response.stdout);
  assert.equal(ok, true);
  assert.deepEqual(capabilities, BUILD_CAPABILITIES);
  assert.deepEqual(TARGETS, DSL_TARGETS.map(target => target.id));
});
