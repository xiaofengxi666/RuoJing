const solvedPositions = new Map();
const steps = Object.values(directions);
const stateKey = (position, crates) => `${position}:${[...crates].sort((left, right) => left - right)}`;

function canFinish(position, crates) {
  const start = stateKey(position, crates);
  if (solvedPositions.has(start)) return solvedPositions.get(start);
  const queue = [{position, crates}];
  const visited = new Set([start]);
  for (const current of queue) {
    if (current.crates.every(index => docks.has(index))) {
      solvedPositions.set(start, true);
      return true;
    }
    const free = index => tiles[index] !== '#' && !current.crates.includes(index);
    const reachable = new Set([current.position]);
    for (const square of reachable) {
      for (const offset of steps) {
        if (free(square + offset)) reachable.add(square + offset);
      }
    }
    for (const box of current.crates) {
      for (const offset of steps) {
        if (!reachable.has(box - offset) || !free(box + offset)) continue;
        const moved = current.crates.map(index => index === box ? box + offset : index);
        const key = stateKey(box, moved);
        if (visited.has(key)) continue;
        visited.add(key);
        queue.push({position: box, crates: moved});
      }
    }
  }
  for (const key of visited) solvedPositions.set(key, false);
  return false;
}
