# Canvas 2D 精灵图绘制

从游戏入口加载 `render_sprites` 生成的帧信息和页图。传入动作名、已播放秒数和角色脚底的世界坐标。侧视角色向左时取 `facing = -1`。

```js
const info = await (await fetch('./assets/hero_side.json')).json();
const sheet = new Image();
sheet.src = './assets/' + info.image;
await sheet.decode();
const anims = Object.fromEntries(info.animations.map(a => [a.name, a]));

function drawSprite(ctx, name, t, x, y, facing = 1, scale = 1) {
  const a = anims[name];
  const step = Math.floor(t * a.fps);
  const i = a.loop ? step % a.frames : Math.min(a.frames - 1, step);
  const { frame_width: w, frame_height: h, anchor: [ax, ay] } = info;
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(facing * scale, scale);
  if (info.style === 'pixel') ctx.imageSmoothingEnabled = false;
  ctx.drawImage(sheet, i * w, a.row * h, w, h, -ax, -ay, w, h);
  ctx.restore();
}
```
