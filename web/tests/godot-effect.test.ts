import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { godotEffectScene } from '../src/godot-effect.ts'
import { EFFECT_TEMPLATES, newEffectLayer, layerSeed, sampleEffectParticle, type EffectComposition } from '../src/effect-composition.ts'

const options = { seed: 7, speed: 1, mirror: false }
test('Godot export preserves the editable 2D timeline and appearance options', () => {
  const fx = EFFECT_TEMPLATES.fireburst.build()
  fx.layers[0].enabled = false
  const scene = godotEffectScene(fx, { ...options, speed: 2, mirror: true }, ['#ffffff', '#000000'])
  assert.equal((scene.match(/type="GPUParticles2D"/g) ?? []).length, 2)
  assert.ok(!scene.includes('name="Layer_charge"'))
  for (const value of ['Vector2(-1, 1)', 'playback_speed = 2', 'kind = "ring"', 'metadata/start = 0.32', 'amount = 60',
                       'shader_parameter/color_start = Color(1, 1, 1, 1)']) assert.ok(scene.includes(value), value)
  assert.equal(godotEffectScene(fx, options), godotEffectScene(fx, options))
  assert.throws(() => godotEffectScene(EFFECT_TEMPLATES.portal.build(), options), /2D/)
})

test('native Godot particles render at their authored Web coordinates', {
  skip: !process.env.GODOT || process.env.RUOJING_RENDER_TESTS !== '1',
}, () => {
  const dir = mkdtempSync(path.join(tmpdir(), 'rj-fx-'))
  const layer = { ...newEffectLayer('particles', 'dots'), duration: 1, direction: 0, spread: 180,
    size: 3, end_size: 3, count: 12, speed: 110, color: '#ffffff', end_color: '#ffffff', blend: 'normal' as const }
  const fx: EffectComposition = { version: 1, name: 'Probe', dimension: '2d', style: 'smooth', loop: false, duration: 1, layers: [layer] }
  const coords = Array.from({ length: layer.count }, (_, i) => {
    const dot = sampleEffectParticle(layer, i, .4, layerSeed(options.seed, layer.id))!
    return [Math.round(dot.x) + 128, Math.round(dot.y) + 128]
  })
  writeFileSync(path.join(dir, 'effect.tscn'), godotEffectScene(fx, options))
  writeFileSync(path.join(dir, 'mixed.tscn'), godotEffectScene(EFFECT_TEMPLATES.thunder.build(), options))
  writeFileSync(path.join(dir, 'project.godot'), `config_version=5
[display]
window/size/viewport_width=256
window/size/viewport_height=256
[rendering]
renderer/rendering_method="gl_compatibility"
environment/defaults/default_clear_color=Color(0,0,0,1)
`)
  writeFileSync(path.join(dir, 'probe.gd'), `extends SceneTree
func _initialize():
	call_deferred("run")
func run():
	var mixed = load("res://mixed.tscn").instantiate()
	root.add_child(mixed)
	for i in range(25):
		await process_frame
	mixed.free()
	var fx = load("res://effect.tscn").instantiate()
	fx.position = Vector2(128, 128)
	root.add_child(fx)
	fx.set_process(false)
	fx.elapsed = .4
	fx.apply_time()
	for i in range(10):
		await RenderingServer.frame_post_draw
	var img = root.get_texture().get_image()
	img.save_png("res://sample.png")
	var hits = 0
	for pair in ${JSON.stringify(coords)}:
		if img.get_pixel(pair[0], pair[1]).r > .05:
			hits += 1
	print("PIXEL_HITS=", hits)
	quit(0 if hits == ${layer.count} else 1)
`)
  const result = spawnSync(process.env.GODOT!, ['--path', dir, '--fixed-fps', '60', '--audio-driver', 'Dummy', '--script', 'res://probe.gd', '--quit-after', '150'],
    { encoding: 'utf8', timeout: 45000, windowsHide: true })
  assert.equal(result.status, 0, dir + '\n' + result.stdout + result.stderr)
  assert.ok(result.stdout.includes('PIXEL_HITS=12') && !/SCRIPT ERROR|SHADER ERROR|^ERROR:/m.test(result.stderr), result.stdout + result.stderr)
  assert.ok(readFileSync(path.join(dir, 'sample.png')).length > 256)
})
