export function createRound({capacity, price}) {
  let phase = 'ready';
  let count = 0;
  let score = 0;
  return {
    start() {
      if (phase === 'ready') phase = 'loading';
    },
    collect() {
      if (phase !== 'loading' || count >= capacity) return false;
      count++;
      return true;
    },
    deliver() {
      if (phase !== 'loading' || count !== capacity) return false;
      score = price * count;
      phase = 'delivered';
      return true;
    },
    reset() {
      phase = 'ready';
      count = 0;
      score = 0;
    },
    inspect() { return {phase, count, capacity, score}; }
  };
}
