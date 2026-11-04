import type { VRM } from '@pixiv/three-vrm'

/** Shared by the viewer and the real three-vrm runtime check. Animation is updated first. */
export class AvatarPlayback {
  physics = true
  private nudged = false
  constructor(readonly vrm: VRM) {}
  setPhysics(enabled: boolean) {
    if (this.physics !== enabled) this.reset()
    this.physics = enabled
  }
  expression(name: string, weight: number, reset = true) {
    if (reset) this.vrm.expressionManager?.resetValues()
    if (name) this.vrm.expressionManager?.setValue(name, weight)
  }
  reset() { this.vrm.scene.updateMatrixWorld(true); this.vrm.springBoneManager?.reset() }
  nudge(distance: number) {
    this.vrm.scene.position.x += (this.nudged ? -1 : 1) * distance
    this.nudged = !this.nudged
    this.vrm.scene.updateMatrixWorld(true)
  }
  update(delta: number, expression = '', strength = 1) {
    // Manual expression preview is an overlay. Restore the animated value after applying it
    // so AnimationMixer's unchanged/paused samples do not inherit a previous UI override.
    const manager = this.vrm.expressionManager, original = expression ? manager?.getValue(expression) : undefined
    if (original != null) manager?.setValue(expression, strength)
    try {
      // MToon/expression updates still run while physics is off; zero delta skips spring simulation.
      this.vrm.update(this.physics ? Math.max(0, Math.min(delta, .05)) : 0)
    } finally { if (original != null) manager?.setValue(expression, original) }
  }
}
