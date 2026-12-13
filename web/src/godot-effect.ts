import { layerSeed, readEffectComposition, type EffectComposition, type EffectLayer } from './effect-composition.ts'

const controller = `extends Node2D
@export var duration := 1.0
@export var looping := false
@export var playback_speed := 1.0
var elapsed := 0.0

func _ready() -> void:
	play()

func play() -> void:
	elapsed = 0.0
	set_process(true)
	apply_time()

func _process(delta: float) -> void:
	elapsed += delta * playback_speed
	if elapsed >= duration:
		elapsed = fmod(elapsed, duration) if looping else duration
		set_process(looping)
	apply_time()

func apply_time() -> void:
	for layer in $Layers.get_children():
		var age := elapsed - float(layer.get_meta("start"))
		layer.visible = age >= 0 and age < float(layer.get_meta("duration"))
		if layer is GPUParticles2D:
			layer.process_material.set_shader_parameter("elapsed", age)
		elif layer.visible:
			layer.elapsed = age
			layer.queue_redraw()
`

// INDEX stays stable across simulation restarts. Sample the same absolute-time trajectory as the Web preview.
const particles = `shader_type particles;
render_mode disable_force, disable_velocity;
uniform uint layer_seed;
uniform int count = 32;
uniform float duration = 1.0;
uniform float elapsed = 0.0;
uniform bool continuous = false;
uniform bool pixel = false;
uniform bool halo = false;
uniform float speed = 70.0;
uniform float direction = -90.0;
uniform float spread = 360.0;
uniform float gravity = 20.0;
uniform vec2 sizes = vec2(5.0, 0.0);
uniform vec4 color_start : source_color;
uniform vec4 color_end : source_color;
uniform float opacity = 1.0;
float sample_u(uint index, uint channel) {
	uint v = (layer_seed ^ (index * 11u + channel)) * 0x45d9f3bu;
	v = (v ^ (v >> 16u)) * 0x45d9f3bu;
	return float(v ^ (v >> 16u)) / 4294967296.0;
}
void process() {
	float birth = continuous ? float(INDEX) / float(count) * duration : sample_u(INDEX, 0u) * 0.06 * duration;
	float life = duration * (continuous ? 0.45 : 0.85 + sample_u(INDEX, 1u) * 0.09);
	float age = continuous ? mod(elapsed - birth, duration) : elapsed - birth;
	float t = clamp(age / life, 0.0, 1.0);
	float angle = radians(direction + (sample_u(INDEX, 2u) - 0.5) * spread);
	vec2 pos = vec2(cos(angle), sin(angle)) * speed * (0.55 + sample_u(INDEX, 3u) * 0.45) * age;
	pos.y += 0.5 * gravity * age * age;
	float radius = mix(sizes.x, sizes.y, t);
	float side = radius * (halo ? 4.4 : 2.0);
	if (pixel) {
		side = max(4.0, floor(radius / 4.0 + 0.5) * 4.0);
		pos = floor(pos / 4.0 + 0.5) * 4.0 + vec2(side * 0.5);
	}
	// The white quad texture is two pixels across.
	TRANSFORM = mat4(1.0);
	TRANSFORM[0][0] = side * 0.5;
	TRANSFORM[1][1] = side * 0.5;
	TRANSFORM[3].xy = pos;
	COLOR = mix(color_start, color_end, t);
	COLOR.a = elapsed >= 0.0 && age >= 0.0 && age < life ? opacity * min(1.0, t / 0.05) * pow(1.0 - t, 1.4) : 0.0;
}`

const shape = `extends Node2D
@export_enum("ring", "arc", "glow", "lightning") var kind: String = "ring"
@export var sizes := Vector2(16, 80)
@export var color_start := Color.WHITE
@export var color_end := Color.WHITE
@export var opacity := 1.0
@export var spin := 0.0
@export var direction := 0.0
@export var seed_value := 0
@export var pixel := false
var elapsed := 0.0

func _draw() -> void:
	var t := clampf(elapsed / float(get_meta("duration")), 0, 1)
	var radius := maxf(.01, lerpf(sizes.x, sizes.y, t))
	var tint := color_start.lerp(color_end, t)
	tint.a = opacity * minf(1, t / .08) * pow(1 - t, .7)
	var width := maxf(1, sizes.x * .18 * (1 - t) + 1)
	if kind == "glow":
		if pixel:
			draw_circle(Vector2.ZERO, radius, tint)
		else:
			# Concentric, translucent bands keep the centre bright and the edge soft.
			for i in range(24, 0, -1):
				var band := tint
				band.a *= 1.0 / i
				draw_circle(Vector2.ZERO, radius * i / 24.0, band)
			draw_circle(Vector2.ZERO, radius * .08, Color(1, 1, 1, tint.a))
		return
	var points := PackedVector2Array()
	if kind == "lightning":
		var axis := Vector2.from_angle(deg_to_rad(direction))
		for i in range(13):
			var wiggle := 0.0 if i == 0 or i == 12 else sin(seed_value + i * 127.1 + floor((elapsed + float(get_meta("start"))) * 20) * 13.7) * 9
			points.append(axis * radius * i / 12.0 + axis.orthogonal() * wiggle)
	else:
		var extent := PI * 1.35 if kind == "arc" else TAU
		for i in range(65):
			points.append(Vector2.from_angle(extent * i / 64.0 + deg_to_rad(spin) * elapsed) * radius)
	if not pixel:
		draw_polyline(points, Color(tint, tint.a * .3), width * 3, true)
	draw_polyline(points, tint, width, not pixel)
`

const quote = JSON.stringify
const n = (value: number) => Number(value.toFixed(7))
const real = (value: number) => Number.isInteger(value) ? value.toFixed(1) : String(value)
const color = (hex: string) => 'Color(' + [1, 3, 5].map(i => n(parseInt(hex.slice(i, i + 2), 16) / 255)).join(', ') + ', 1)'
const sub = (id: string) => `SubResource("${id}")`
const resource = (type: string, id: string, props: string[]) => [`[sub_resource type="${type}" id="${id}"]`, ...props].join('\n')

export function godotEffectScene(input: EffectComposition, options: { speed: number; mirror: boolean; seed: number }, palette?: readonly string[]) {
  const effect = readEffectComposition(input)
  if (!effect || effect.dimension !== '2d' || !effect.layers.some(l => l.enabled)) throw Error('需要至少一个启用的 2D 图层')
  const pixel = effect.style === 'pixel', scale = pixel ? .25 : 1
  const resources = [resource('GDScript', 'Timeline', ['script/source = ' + quote(controller)])]
  const nodes = ['[node name="Effect" type="Node2D"]', 'script = ' + sub('Timeline'),
    `duration = ${effect.duration}`, `looping = ${effect.loop}`, `playback_speed = ${options.speed}`, '',
    '[node name="Layers" type="Node2D" parent="."]', `scale = Vector2(${options.mirror ? -scale : scale}, ${scale})`]
  const enabled = effect.layers.filter(l => l.enabled)
  if (enabled.some(l => l.type === 'particles')) {
    resources.push(resource('Shader', 'ParticleShader', ['code = ' + quote(particles)]),
      resource('Gradient', 'White', ['colors = PackedColorArray(1, 1, 1, 1, 1, 1, 1, 1)']),
      resource('GradientTexture2D', 'Quad', ['gradient = ' + sub('White'), 'width = 2', 'height = 2']))
  }
  if (enabled.some(l => l.type !== 'particles')) resources.push(resource('GDScript', 'Shape', ['script/source = ' + quote(shape)]))
  function addLayer(l: EffectLayer, i: number) {
    const particle = l.type === 'particles', halo = !pixel && l.blend === 'add'
    const first = color(palette?.[2 * i % palette.length] ?? l.color)
    const last = color(palette?.[(2 * i + 1) % palette.length] ?? l.end_color)
    const seed = layerSeed(options.seed, l.id)
    const sizes = `Vector2(${l.size}, ${l.end_size})`
    nodes.push('', `[node name="Layer_${l.id}" type="${particle ? 'GPUParticles2D' : 'Node2D'}" parent="Layers"]`,
      `editor_description = ${quote(l.name)}`, `metadata/start = ${l.start}`, `metadata/duration = ${l.duration}`,
      `position = Vector2(${l.x}, ${l.y})`)
    if (particle) {
      const blend = l.blend === 'add' ? 'blend_add' : 'blend_mix'
      const mask = pixel ? '1.0' : halo ? 'r < 0.45455 ? 1.0 : float(r < 1.0) * 0.28' : 'float(r < 1.0)'
      const fragment = `shader_type canvas_item; render_mode ${blend}, unshaded;
void fragment() { float r = length(UV * 2.0 - 1.0); COLOR.a *= (${mask}); }`
      resources.push(resource('Shader', 'Draw' + i, ['code = ' + quote(fragment)]),
        resource('ShaderMaterial', 'Canvas' + i, ['shader = ' + sub('Draw' + i)]))
      const params = { layer_seed: seed, count: l.count, duration: real(l.duration), continuous: l.emission === 'continuous',
        pixel, halo, speed: real(l.speed), direction: real(l.direction), spread: real(l.spread), gravity: real(l.gravity),
        sizes, color_start: first, color_end: last, opacity: real(l.opacity) }
      resources.push(resource('ShaderMaterial', 'Motion' + i, ['resource_local_to_scene = true', 'shader = ' + sub('ParticleShader'),
        ...Object.entries(params).map(([k, v]) => `shader_parameter/${k} = ${v}`)]))
      const bound = Math.ceil(l.speed * l.duration + .5 * Math.abs(l.gravity) * l.duration ** 2 + 2.2 * Math.max(l.size, l.end_size))
      nodes.push('material = ' + sub('Canvas' + i), 'texture = ' + sub('Quad'), 'local_coords = true',
        `amount = ${l.count}`, 'fixed_fps = 0', 'lifetime = 8.0', 'explosiveness = 1.0',
        `visibility_rect = Rect2(${-bound}, ${-bound}, ${bound * 2}, ${bound * 2})`, 'process_material = ' + sub('Motion' + i))
    } else {
      resources.push(resource('CanvasItemMaterial', 'Canvas' + i, [`blend_mode = ${l.blend === 'add' ? 1 : 0}`]))
      nodes.push('script = ' + sub('Shape'), 'material = ' + sub('Canvas' + i), `kind = "${l.type}"`,
        `sizes = ${sizes}`, `color_start = ${first}`, `color_end = ${last}`, `opacity = ${l.opacity}`,
        `spin = ${l.rotation}`, `direction = ${l.direction}`, `seed_value = ${seed}`, `pixel = ${pixel}`)
    }
  }
  effect.layers.forEach((layer, i) => { if (layer.enabled) addLayer(layer, i) })
  return ['[gd_scene format=3]', ...resources, nodes.join('\n'), ''].join('\n\n')
}
