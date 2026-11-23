import { startGame } from './game-runtime.js';

startGame({
  initialState() {
    return { score: 0 };
  },
  update(state, { dt, time, move, end }) {
    // 用 move.x / move.y 读取键盘和摇杆方向，调用 end('win' 或 'lose', 消息) 结算。
  },
  draw(state) {
    document.getElementById('rjui').textContent = '得分 ' + state.score;
  },
});
