import { Box3, Group, Vector3 } from './three/three.module.js';

export function mountInPlaceCharacter(actor, model, hips, { height, yaw = 0 } = {}) {
  if (!actor?.isObject3D || !model?.isObject3D || model.getObjectById(actor.id)) {
    throw new TypeError('Expected separate actor and model hierarchies');
  }
  if (!hips?.isBone || model.getObjectById(hips.id) !== hips) {
    throw new TypeError('Expected a hips bone belonging to the model');
  }
  if (!Number.isFinite(height) || height <= 0 || !Number.isFinite(yaw)) {
    throw new RangeError('Expected a positive character height and finite yaw in radians');
  }

  const visual = new Group();
  const previousParent = model.parent;
  visual.rotation.y = yaw;
  visual.add(model);
  try {
    visual.updateMatrixWorld(true);
    const bounds = new Box3().setFromObject(model, true);
    const scale = height / (bounds.max.y - bounds.min.y);
    if (!(scale > 0 && Number.isFinite(scale))) throw new RangeError('Empty or invalid rest-pose bounds');
    visual.scale.setScalar(scale);
    visual.position.y = -bounds.min.y * scale;
  } catch (error) {
    model.removeFromParent();
    previousParent?.add(model);
    throw error;
  }

  actor.add(visual);
  const point = new Vector3();
  function pinHorizontalMotion() {
    actor.worldToLocal(hips.getWorldPosition(point));
    visual.position.x -= point.x;
    visual.position.z -= point.z;
  }
  pinHorizontalMotion();
  return { visual, pinHorizontalMotion };
}
