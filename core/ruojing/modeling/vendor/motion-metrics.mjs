const rounded = value => Number(value.toFixed(4));

function distance(points, left, right) {
  const dx = points[left] - points[right];
  const dy = points[left + 1] - points[right + 1];
  const dz = points[left + 2] - points[right + 2];
  return Math.sqrt(dx * dx + dy * dy + dz * dz);
}

function dominantBones(mesh) {
  const { position, skinWeight, skinIndex } = mesh.geometry.attributes;
  const bones = mesh.skeleton?.bones;
  if (!bones?.length || skinWeight?.count !== position.count || skinIndex?.count !== position.count ||
      skinWeight.itemSize !== 4 || skinIndex.itemSize !== 4) throw Error('缺少完整的骨架或蒙皮权重');
  const names = bones.map((bone, index) => bone?.name?.slice(0, 64) || `骨骼 #${index}`);
  const dominant = [];
  for (let index = 0; index < position.count; index++) {
    let total = 0, largest = 0, joint;
    for (let slot = 0; slot < 4; slot++) {
      const weight = skinWeight.getComponent(index, slot), id = skinIndex.getComponent(index, slot);
      if (!Number.isFinite(weight) || weight < 0 || (weight && (!Number.isInteger(id) || !bones[id]))) {
        throw Error(`顶点 ${index} 的蒙皮权重或骨骼索引无效`);
      }
      total += weight;
      if (weight > largest) { largest = weight; joint = id; }
    }
    if (Math.abs(total - 1) > .02) throw Error(`顶点 ${index} 的蒙皮权重未归一化`);
    dominant.push(names[joint]);
  }
  return dominant;
}

function restEdges(geometry, points) {
  const count = points.length / 3, indices = geometry.index;
  const size = indices?.count ?? count;
  if (size % 3) throw Error('蒙皮网格的三角面不完整');
  const seen = new Set(), ends = [], lengths = [];
  for (let offset = 0; offset < size; offset += 3) {
    for (let side = 0; side < 3; side++) {
      const first = offset + side, next = offset + (side + 1) % 3;
      const left = indices ? indices.getX(first) : first, right = indices ? indices.getX(next) : next;
      const key = Math.min(left, right) * count + Math.max(left, right);
      if (seen.has(key)) continue;
      seen.add(key);
      const length = distance(points, left * 3, right * 3);
      if (!Number.isFinite(length)) throw Error('静止网格的边长或索引无效');
      if (length <= 1e-6) continue;
      ends.push(left, right);
      lengths.push(length);
    }
  }
  return { ends: Uint32Array.from(ends), lengths: Float64Array.from(lengths) };
}

function readVertices(meshes, buffers, visit) {
  const vertex = meshes[0]?.position.clone();
  for (const mesh of meshes) {
    const points = buffers.get(mesh)?.points;
    if (!points && !visit) continue;
    for (let index = 0; index < mesh.geometry.attributes.position.count; index++) {
      mesh.getVertexPosition(index, vertex).applyMatrix4(mesh.matrixWorld);
      if (points) vertex.toArray(points, 3 * index);
      visit?.(vertex);
    }
  }
}

function torsoCheck(mesh, { points, bones }, height) {
  const anchor = mesh.skeleton.bones.find(bone => /(?:chest|torso|胸)$/i.test(bone.name))
    ?? mesh.skeleton.bones.find(bone => /(?:spine\d*|上半身)$/i.test(bone.name));
  if (!anchor || height <= 1e-6) return;
  const arms = new Map(), point = mesh.position.clone();
  const low = point.clone().setScalar(Infinity), high = point.clone().setScalar(-Infinity);
  let trunk = 0;
  for (let index = 0; index < bones.length; index++) {
    const bone = bones[index];
    if (/(?:chest|torso|spine\d*|胸|上半身)$/i.test(bone)) {
      point.fromArray(points, index * 3);
      low.min(point); high.max(point); trunk++;
    } else if (/(?:hand|wrist|forearm|lowerarm|手首|手腕|小臂|前臂)[._-]?(?:left|right|l|r)?$/i.test(bone)) {
      if (!arms.has(bone)) arms.set(bone, []);
      arms.get(bone).push(index * 3);
    }
  }
  const size = high.clone().sub(low);
  if (!arms.size || trunk < 12 || size.toArray().some(side => side < .03 * height || side > .75 * height)) return;
  if (!anchor.matrixWorld.determinant()) return;
  const center = low.lerp(high, .5), radius = size.multiplyScalar(.3);
  const rest = anchor.matrixWorld.clone(), toRest = rest.clone();
  function check() {
    if (!anchor.matrixWorld.determinant()) return;
    toRest.copy(anchor.matrixWorld).invert().premultiply(rest);
    let worst;
    for (const [bone, offsets] of arms) {
      const stride = Math.ceil(offsets.length / 128);
      let inside = 0, tested = 0;
      for (let index = 0; index < offsets.length; index += stride) {
        point.fromArray(points, offsets[index]).applyMatrix4(toRest).sub(center).divide(radius);
        if (point.lengthSq() < 1) inside++;
        tested++;
      }
      if (inside >= 3 && inside / tested >= .05 && (!worst || inside / tested > worst.inside / worst.tested)) {
        worst = { bone, inside, tested };
      }
    }
    return worst;
  }
  if (!check()) return check;
}

function prepare(meshes, sampleCount) {
  const skins = meshes.filter(mesh => mesh.isSkinnedMesh);
  const vertices = skins.reduce((sum, mesh) => sum + mesh.geometry.attributes.position.count, 0);
  const indices = skins.reduce((sum, mesh) => sum + (mesh.geometry.index?.count ?? mesh.geometry.attributes.position.count), 0);
  if (!vertices) throw Error('没有可采样的蒙皮网格');
  if (skins.length > 128 || vertices > 120_000 || indices > 600_000) throw Error('蒙皮网格超过体检上限');
  const buffers = new Map();
  for (const mesh of skins) {
    const bones = dominantBones(mesh);
    buffers.set(mesh, { bones, name: mesh.name?.slice(0, 64) || `网格 #${buffers.size}`, points: new Float64Array(bones.length * 3) });
  }
  readVertices(skins, buffers);
  let floor = Infinity, top = -Infinity, edges = 0;
  for (const [mesh, buffer] of buffers) {
    const { points } = buffer;
    if (!points.every(Number.isFinite)) throw Error('静止网格的顶点坐标无效');
    for (let offset = 1; offset < points.length; offset += 3) {
      floor = Math.min(floor, points[offset]);
      top = Math.max(top, points[offset]);
    }
    Object.assign(buffer, restEdges(mesh.geometry, points));
    edges += buffer.lengths.length;
  }
  if (!edges) throw Error('静止网格没有有效的三角形边');
  if (edges * sampleCount > 24_000_000) throw Error('动作采样超过体检上限，请减少动作或帧率');
  const height = top - floor;
  const torsos = skins.map(mesh => torsoCheck(mesh, buffers.get(mesh), height)).filter(Boolean);
  return { buffers, ratios: new Float64Array(edges), floor, height, torsos };
}

function strongest(counts) {
  let best = 0, name = '';
  for (const [bone, count] of counts) {
    if (count > best) { best = count; name = bone; }
  }
  return name;
}

function measure({ buffers, ratios, floor, height, torsos }, column, time_seconds) {
  let lowest = Infinity, lowBone, cursor = 0, stretched = 0, local;
  const long = new Map(), short = new Map();
  for (const { points, ends, lengths, bones, name } of buffers.values()) {
    const incidents = new Map();
    for (let index = 0; index < bones.length; index++) {
      const offset = index * 3;
      if (!Number.isFinite(points[offset]) || !Number.isFinite(points[offset + 1]) || !Number.isFinite(points[offset + 2])) return null;
      if (points[offset + 1] < lowest) { lowest = points[offset + 1]; lowBone = bones[index]; }
    }
    for (let index = 0; index < lengths.length; index++) {
      const left = ends[2 * index], right = ends[2 * index + 1];
      const length = distance(points, left * 3, right * 3), ratio = length / lengths[index];
      if (!Number.isFinite(ratio)) return null;
      ratios[cursor++] = ratio;
      if (ratio > 1.5) stretched++;
      if (ratio > 1.5 || ratio < .5) {
        const counts = ratio > 1.5 ? long : short;
        counts.set(bones[left], (counts.get(bones[left]) ?? 0) + 1);
        counts.set(bones[right], (counts.get(bones[right]) ?? 0) + 1);
      }
      if (height > 1e-6 && ratio > 2.5 && length - lengths[index] > .1 * height) {
        for (const vertex of [left, right]) {
          const count = (incidents.get(vertex) ?? 0) + 1;
          incidents.set(vertex, count);
          if (count > (local?.count ?? 1)) local = { count, vertex, mesh: name, bone: bones[vertex] };
        }
      }
    }
  }
  ratios.sort();
  const p99 = ratios[Math.floor((ratios.length - 1) * .99)], p01 = ratios[Math.floor((ratios.length - 1) * .01)];
  const depth = height > 1e-6 ? 100 * Math.max(0, floor - lowest) / height : null;
  let torso;
  for (const check of torsos) {
    const hit = check();
    if (hit && (!torso || hit.inside / hit.tested > torso.inside / torso.tested)) torso = hit;
  }
  return { column, time_seconds, p99, p01, stretched, depth, local, torso, longBone: strongest(long), shortBone: strongest(short), lowBone };
}

function reviewFrames(frames, { ratios, torsos }) {
  const edges = ratios.length;
  const counts = frames.map(frame => frame.stretched).sort((left, right) => left - right);
  const median = counts[Math.floor(counts.length / 2)];
  const peaks = new Map();
  function consider(kind, score, frame, region) {
    if (!peaks.has(kind) || score > peaks.get(kind).score) peaks.set(kind, { score, frame, region });
  }
  for (const frame of frames) {
    const { p99, p01, stretched, depth, local, torso } = frame;
    const fraction = stretched / edges;
    if (local || p99 >= 1.75 || fraction >= .02 || (fraction >= .005 && stretched >= 1.5 * median)) {
      consider('stretch', p99 + fraction, frame, local ?? { bone: frame.longBone });
    }
    if (p01 < .5) consider('compression', 1 - p01, frame, { bone: frame.shortBone });
    if (torso) consider('torso', torso.inside / torso.tested, frame, torso);
    if (depth !== null && depth >= 2) consider('floor', depth, frame, { bone: frame.lowBone });
  }
  const selected = new Map();
  for (const kind of ['stretch', 'torso', 'compression', 'floor']) {
    if (!peaks.has(kind)) continue;
    const { frame, region } = peaks.get(kind);
    const { column, time_seconds, p99, p01, stretched, depth } = frame;
    if (!selected.has(column)) selected.set(column, { column, time_seconds, p99: rounded(p99), p01: rounded(p01),
      stretched, below_floor_pct: depth === null ? null : rounded(depth), signals: [] });
    selected.get(column).signals.push({ kind, ...region });
  }
  return { available: true, edges, samples: frames.length, torso_checked: torsos.length > 0, peaks: [...selected.values()].slice(0, 3) };
}

export function createMotionProbe(meshes, sampleCount) {
  let data, reason;
  try { data = prepare(meshes, sampleCount); }
  catch (error) { reason = error.message || '无法读取静止蒙皮网格'; }
  const buffers = data?.buffers ?? new Map(), frames = [];
  return {
    available: !!data,
    sample(column, seconds, visit) {
      if (!data && !visit) return;
      readVertices(meshes, buffers, visit);
      if (data) frames.push(measure(data, column, seconds));
    },
    finishClip() {
      if (!data || !frames.length) return { available: false, reason: reason || '没有有效采样帧' };
      const result = frames.includes(null) ? { available: false, reason: '采样网格包含无效坐标或边长' }
        : reviewFrames(frames, data);
      frames.length = 0;
      return result;
    },
  };
}
