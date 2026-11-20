game 竞技场突围 2d
material Hero { color #4f8cff }
material Gold { color #ffc83d }
material Jade { color #37d67a }
material Stone { color #3a3f4b }
material Foe { color #ff5533 opacity 0.8 }
material Elite { color #b455ff opacity 0.9 }
state score: int = 0
state hits: int = 0
state wave: int = 1
state origin: vec2 = (0, 0)
// 朝目标方向给出本帧位移
fn towards(a: vec3, b: vec3, s: float): vec2 {
  let d = b - a
  if len(d) < 0.001 { return (0, 0) }
  let n = norm(d)
  return (n.x * s, n.y * s)
}
entity Player {
  mesh box { width 0.9 height 0.9 material Hero }
  collider box { width 0.9 height 0.9 }
  prop speed: float = $(Player.speed)
  prop dash: float = 0
  prop burst: float = $(Player.burst)
  prop armor: int = $(Player.armor)
  on update {
    let v = input.axis2("move")
    move(v * (speed + dash))
    face(v)
    dash = max(0, dash - 20 * dt)
    origin = (position.x, position.y)
  }
  on input("action") {
    dash = burst
    impulse((3, 0, 0))
  }
  on collide(pickup: Coin) {
    score += pickup.value
    destroy(pickup)
  }
  on collide(pickup: Gem) {
    score += pickup.value
    destroy(pickup)
  }
  on collide(foe: Chaser) {
    hits += max(1, foe.damage - armor)
    if hits >= 9 { end(lose, "被围住 " + str(hits) + " 次") }
  }
  on collide(foe: Sprinter) {
    hits += max(1, foe.damage - armor)
    if hits >= 9 { end(lose, "被围住 " + str(hits) + " 次") }
  }
  on collide(foe: Brute) {
    hits += max(1, foe.damage - armor)
    if hits >= 9 { end(lose, "被围住 " + str(hits) + " 次") }
  }
  on collide(foe: Ghost) {
    hits += max(1, foe.damage - armor)
    if hits >= 9 { end(lose, "被围住 " + str(hits) + " 次") }
  }
  on collide(foe: Stalker) {
    hits += max(1, foe.damage - armor)
    if hits >= 9 { end(lose, "被围住 " + str(hits) + " 次") }
  }
  on collide(foe: Warden) {
    hits += max(1, foe.damage - armor)
    if hits >= 9 { end(lose, "被围住 " + str(hits) + " 次") }
  }
  on collide(foe: Reaver) {
    hits += max(1, foe.damage - armor)
    if hits >= 9 { end(lose, "被围住 " + str(hits) + " 次") }
  }
}
entity Coin {
  mesh sphere { radius 0.35 material Gold }
  collider sphere { radius 0.35 trigger }
  prop value: int = $(Coin.value)
  on update { spin((0, 0, 90)) }
}
entity Gem {
  mesh sphere { radius 0.45 material Jade }
  collider sphere { radius 0.45 trigger }
  prop value: int = $(Gem.value)
  on update { spin((0, 0, 140)) }
}
// 基础追兵
entity Chaser {
  mesh box { width 0.8 height 0.8 material Foe }
  collider box { width 0.8 height 0.8 trigger }
  prop speed: float = $(Chaser.speed)
  prop damage: int = $(Chaser.damage)
  prop wobble: float = 0.3
  on update {
    let aim = towards(position, (origin.x, origin.y, 0), speed)
    move(aim)
    face(aim)
  }
  on timer(0.75) {
    speed = clamp(speed + rand(-wobble, wobble), 1, 5)
  }
}
// 快而脆
entity Sprinter {
  mesh box { width 0.6 height 0.6 material Foe }
  collider box { width 0.6 height 0.6 trigger }
  prop speed: float = $(Sprinter.speed)
  prop damage: int = $(Sprinter.damage)
  prop wobble: float = 0.5
  on update {
    let aim = towards(position, (origin.x, origin.y, 0), speed)
    move(aim)
    face(aim)
  }
  on timer(1.5) {
    speed = clamp(speed + rand(-wobble, wobble), 1, 5)
  }
}
// 慢而重
entity Brute {
  mesh box { width 1.3 height 1.3 material Elite }
  collider box { width 1.3 height 1.3 trigger }
  prop speed: float = $(Brute.speed)
  prop damage: int = $(Brute.damage)
  prop wobble: float = 0.2
  on update {
    let aim = towards(position, (origin.x, origin.y, 0), speed)
    move(aim)
    face(aim)
  }
  on timer(2) {
    speed = clamp(speed + rand(-wobble, wobble), 1, 5)
  }
}
// 与追兵同速
entity Ghost {
  mesh box { width 0.7 height 0.7 material Elite }
  collider box { width 0.7 height 0.7 trigger }
  prop speed: float = $(Ghost.speed)
  prop damage: int = $(Ghost.damage)
  prop wobble: float = 0.4
  on update {
    let aim = towards(position, (origin.x, origin.y, 0), speed)
    move(aim)
    face(aim)
  }
  on timer(1.25) {
    speed = clamp(speed + rand(-wobble, wobble), 1, 5)
  }
}
// 与冲刺怪同速
entity Stalker {
  mesh box { width 0.9 height 0.9 material Elite }
  collider box { width 0.9 height 0.9 trigger }
  prop speed: float = $(Stalker.speed)
  prop damage: int = $(Stalker.damage)
  prop wobble: float = 0.3
  on update {
    let aim = towards(position, (origin.x, origin.y, 0), speed)
    move(aim)
    face(aim)
  }
  on timer(1) {
    speed = clamp(speed + rand(-wobble, wobble), 1, 5)
  }
}
// 守门
entity Warden {
  mesh box { width 1.1 height 1.1 material Elite }
  collider box { width 1.1 height 1.1 trigger }
  prop speed: float = $(Warden.speed)
  prop damage: int = $(Warden.damage)
  prop wobble: float = 0.25
  on update {
    let aim = towards(position, (origin.x, origin.y, 0), speed)
    move(aim)
    face(aim)
  }
  on timer(2.5) {
    speed = clamp(speed + rand(-wobble, wobble), 1, 5)
  }
}
entity Pillar {
  mesh box { width 1 height 6 material Stone }
  collider box { width 1 height 6 }
}
entity Ledge {
  mesh box { width 6 height 1 material Stone }
  collider box { width 6 height 1 }
}
spawn Player at (0, 0)
spawn Pillar at (7, 0)
spawn Pillar at (-9, 0)
spawn Ledge at (0, 7)
spawn Ledge at (0, -7)
spawn Coin at (2, 0)
spawn Coin at (3.5, 1)
spawn Coin at (-2, 3)
spawn Coin at (-3.5, -2)
spawn Gem at (5, 4)
spawn Gem at (-6, -4)
spawn Coin scatter { count 6 area (-6, -5, 0) to (4, 5, 0) avoid Player 1.5 }
spawn Chaser at (-5, 4)
spawn Chaser at (5, -4)
spawn Sprinter at (6, 5)
spawn Brute at (-7, -5)
spawn Ghost at (4, -5)
spawn Stalker at (-4, 5)
spawn Warden at (6, 0)
spawn Reaver at (-8, 5)
ui {
  text "得分 {score} 受击 {hits} 第 {wave} 波" at topLeft size 20 color #fff
  button "重开" at topRight { restart() }
}
when score >= 14 { end(win, "突围成功") }
// 精英单位，声明放在文件末尾
entity Reaver {
  mesh box { width 1 height 1 material Elite }
  collider box { width 1 height 1 trigger }
  prop speed: float = $(Reaver.speed)
  prop damage: int = $(Reaver.damage)
  prop wobble: float = 0.35
  on update {
    let aim = towards(position, (origin.x, origin.y, 0), speed)
    move(aim)
    face(aim)
  }
  on timer(1.75) {
    speed = clamp(speed + rand(-wobble, wobble), 1, 5)
  }
}
