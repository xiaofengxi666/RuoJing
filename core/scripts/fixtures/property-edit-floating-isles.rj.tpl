game 浮岛采集 3d
material Hero { color #4f8cff }
material Gold { color #ffc83d metallic 0.6 emission 0.4 }
material Ruby { color #ff4d6d emission 0.3 }
material Stone { color #3a3f4b roughness 0.9 }
material Moss { color #4caf50 roughness 0.8 }
material Lava { color #ff5533 emission 0.8 }
state score: int = $(score)
state lives: int = $(lives)
state goal: int = $(goal)
state timeLimit: float = $(timeLimit)
state elapsed: float = 0
state combo: int = 0
state spawnRate: float = 1.5 * 2
state drift: vec3 = (0, 0, 0)
sky #0b1020 fog 40

entity Player {
  mesh capsule { radius 0.45 height 1.8 material Hero }
  collider capsule { radius 0.45 height 1.8 }
  rigidbody { freezeRotation }
  prop speed: float = $(Player.speed)
  prop jump: float = $(Player.jump)
  prop dashPower: float = 4
  prop air: int = 0
  on update {
    let v = input.axis2("move")
    move(v * speed)
    face(v)
    if !grounded { air += 1 }
    elapsed += dt
    if elapsed >= timeLimit { end(lose, "时间到") }
  }
  on input("jump") { if grounded { impulse((0, jump, 0)) } }
  on input("action") { impulse((0, 0, dashPower)) }
  on collide(other: Coin) { score += other.value; combo += 1; destroy(other) }
  on collide(other: Ruby) { score += other.value * 2; destroy(other) }
  on collide(other: Lava) {
    lives -= 1
    combo = 0
    if lives <= 0 { end(lose, "掉进岩浆") }
  }
}

entity Coin {
  mesh cylinder { radius 0.4 height 0.14 material Gold }
  collider cylinder { radius 0.4 height 0.6 trigger }
  prop value: int = $(Coin.value)
  prop rate: float = $(Coin.rate)
  on update { spin((0, rate, 0)) }
}

entity Ruby {
  mesh sphere { radius 0.35 material Ruby }
  collider sphere { radius 0.35 trigger }
  prop value: int = $(Ruby.value)
  prop rate: float = $(Ruby.rate)
  on update { spin((0, rate, 0)) }
}

entity Lava {
  mesh box { width 4 height 0.2 depth 4 material Lava }
  collider box { width 4 height 0.2 depth 4 trigger }
}

entity Island {
  mesh box { width 6 height 1 depth 6 material Moss }
  collider box { width 6 height 1 depth 6 }
}

entity Ledge {
  mesh box { width 2 height 0.5 depth 2 material Stone }
  collider box { width 2 height 0.5 depth 2 }
}

spawn Player at (0, 2, 0)
spawn Island at (0, 0, 0)
spawn Island at (8, 1, 0)
spawn Island at (-8, 1, 4)
spawn Ledge at (4, 2, 2)
spawn Ledge at (-4, 2.5, 2)
spawn Lava at (4, -1, 0)
spawn Lava at (-4, -1, 4)
spawn Coin at (2, 1.2, 0)
spawn Coin at (8, 2.2, 0)
spawn Coin at (-8, 2.2, 4)
spawn Coin at (4, 2.8, 2)
spawn Ruby at (-4, 3.2, 2)
camera follow Player
light sun

ui {
  text "得分 {score}/{goal} 生命 {lives} 时间 {elapsed}" at topLeft size 20 color #fff
  button "重开" at topRight { restart() }
}
when score >= goal { end(win, "采集完成") }
