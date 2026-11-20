import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { compileProject } from '../src/api.ts';

const source = `game ModelMotion 3d
entity Body { mesh model { path "assets/hero.glb" } }
entity Player {
  child body: Body { at (0,0,0) }
  on start { playModel(body, "idle") }
  on update {
    if modelPlaying(body, "idle") { playModel(body, "walk", false, 0.5) }
  }
  on input("action") { stopModel(body) }
}
spawn Player at (0,0,0)`;

for (const target of ['web', 'godot', 'cocos', 'unreal'] as const) {
  test(`${target} compiles named model clips independently of transform animations`, () => {
    const result = compileProject([{ path: 'motion.rj', source }], target);
    assert.ok(result.ok, JSON.stringify(result.diagnostics));
    assert.ok(!result.diagnostics.some(d => d.code === 'RJD3018'), 'Model clips do not require anim declarations');
    const output = result.files.map(f => f.content).join('\n');
    if (target === 'web') {
      assert.match(output, /modelAnim\.play\(E\.refs\.body, "idle"\)/);
      assert.match(output, /new THREE\.AnimationMixer\(g\.scene\)/);
      assert.match(output, /stepModel\(e, dt\)/);
      assert.match(output, /disposeModel\(e\)/);
    } else if (target === 'godot') {
      assert.match(output, /rj_model_play\(E\.refs\["body"\], "idle"\)/);
      assert.match(output, /"AnimationPlayer"/);
      assert.match(output, /duplicate\(true\)/);
    } else if (target === 'cocos') {
      assert.match(output, /getComponentsInChildren\(Animation\)/);
      assert.match(output, /H\.stepModel\(e\)/);
    } else {
      assert.match(output, /Cast<USkeletalMesh>\(Asset\)/);
      assert.match(output, /PlayAnimation\(Clip, Loops\)/);
      const game = result.files.find(f => f.path.endsWith('/RjGame.cpp'))!.content;
      assert.ok(game.includes('ModelPlay(') && game.includes('Refs.FindRef(TEXT("body"))') && game.includes('RJStr(TEXT("idle"))'), game);
      assert.ok(game.includes('RJBool(false), RJNum(0.5)'), 'ModelPlay parameters must use RJValue wrappers');
    }
  });
}

test('model animation calls check target, loop and speed types', () => {
  for (const call of ['playModel("idle")', 'playModel(self, "idle", 1)', 'playModel(self, "idle", true, "fast")', 'modelPlaying(self, 2)', 'stopModel("hero")']) {
    const result = compileProject([{ path: 'bad.rj', source: `game Invalid 3d\nentity Hero { on start { ${call} } }` }]);
    assert.equal(result.ok, false, call);
    assert.ok(result.diagnostics.some(d => d.code === 'RJD2105'), JSON.stringify(result.diagnostics));
  }
});

test('CLI distinguishes actual model playback observations from deterministic commands', () => {
  const root = mkdtempSync(join(tmpdir(), 'rj-model-trace-'));
  const input = join(root, 'main.rj');
  const out = join(root, 'trace.json');
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url));
  const trace = () => spawnSync(process.execPath, [cli, 'trace', input, '--out', out], { encoding: 'utf8', windowsHide: true });
  try {
    writeFileSync(input, source);
    const observed = trace();
    assert.equal(observed.status, 1, observed.stderr);
    assert.equal(JSON.parse(observed.stdout).skipped, 'model_playback');
    assert.equal(existsSync(out), false);

    writeFileSync(input, 'game Motion 3d\nentity Model { on start { playModel(self, "modelPlaying") } }\nspawn Model at (0,0,0)');
    const deterministic = trace();
    assert.equal(deterministic.status, 0, deterministic.stdout + deterministic.stderr);
    assert.equal(JSON.parse(deterministic.stdout).frames, 500);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
