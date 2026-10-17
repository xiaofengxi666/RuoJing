"""生成首页星灵的数据贴图（供 mascot-scene.ts 的 WebGL 着色器使用）：深度 public/mascot-depth.png、动作权重 public/mascot-rig.png。

用法（web/ 目录下）：python scripts/mascot-depth.py [--preview out.png]
依赖：numpy、opencv-python、Pillow。

贴图只用 RGB 三个通道（不用 alpha，避免浏览器预乘破坏数据）。mascot-depth.png：
  R 深度：0 = 最远（星空窗），255 = 最近（膝盖/水晶球），手工按部位分层后平滑
  G 小腿遮罩：落座线以下只显示这部分，形成"腿垂在输入框前面"；着色器取它的模糊 mipmap 作为投在输入框上的影子
  B 受影遮罩：只有月牙和云朵接收角色的投影（星空窗是远处的天空；深度过渡带也不能当成受影面）
mascot-rig.png（形变权重必须平滑，否则逆向采样会撕裂）：
  R 头部：歪头、点头时随下巴转动的部分（头、刘海、发饰、贴脸的鬓发），水晶球和手保持不动
  G 发梢：两侧长发、飘带和垂坠离发根越远摆得越多；身体、月牙、云朵、星空窗等装饰不动
mascot-lids.png：闭眼时眼皮的底色，只覆盖两只眼睛附近（LIDS_BOX）。眼睛区域用四周的皮肤像素做调和插值填平，
  刘海下的阴影、眼下的腮红都自然延续进来；睫毛、发丝、眼线不参与，所以不会抹出灰色。
所有坐标都是原图宽高的百分比（眼睛几何用 0..1 比例，与 mascot-scene.ts 的 eyelid 参数一致）；换图时需要重新标定。
"""
import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'public' / 'mascot.webp'
OUT = ROOT / 'public' / 'mascot-depth.png'
RIG = ROOT / 'public' / 'mascot-rig.png'
LIDS = ROOT / 'public' / 'mascot-lids.png'

# 深度数据很平滑，固定按 512×512 处理与输出（2 的幂，WebGL1 才能生成 mipmap 供着色器取模糊投影）
N = 512
source = Image.open(SRC).convert('RGBA').resize((N, N), Image.LANCZOS)
rgba = np.array(source).astype(np.float32) / 255
alpha = rgba[:, :, 3]
ys, xs = (np.mgrid[0:N, 0:N] + .5) * (100 / N)  # 百分比坐标


def ellipse(cx, cy, rx, ry):
    """返回椭圆内部的归一化半径平方 r²（>1 在外部）。"""
    return ((xs - cx) / rx) ** 2 + ((ys - cy) / ry) ** 2


def polygon(points):
    m = np.zeros((N, N), np.uint8)
    cv2.fillPoly(m, [np.array([(x / 100 * N, y / 100 * N) for x, y in points], np.int32)], 1)
    return m.astype(bool)


def dome(r2, base, height):
    """球面隆起：中心最近，边缘回到 base。"""
    return base + height * np.sqrt(np.clip(1 - r2, 0, 1))


depth = np.full((N, N), .30, np.float32)

# 1. 角色整体（头发、裙摆等）：中轴附近 .54，飘远的发梢退到 .42
spread = np.clip((np.abs(xs - 48) - 16) / 30, 0, 1)
depth[:] = .54 - .12 * spread

# 2. 月牙：外圆 (48,48) r40、内圆 (56,40) r36 之间；上端远、下端靠近座位
moon = (ellipse(48, 48, 40, 40) <= 1) & (ellipse(56, 40, 36, 36) > 1)
warm = (rgba[:, :, 0] - rgba[:, :, 2]) > .02  # 月牙偏暖，头发偏冷，用来把压在月牙上的发丝留在前面
moon_depth = .30 + .16 * np.clip((ys - 15) / 70, 0, 1)
depth = np.where(moon & warm, moon_depth, depth)
receiver = moon & warm

# 3. 星空窗（最远）：圆盘 (69.5,24) r16.5，外圈银框略近；左下被发饰和发丝挡住的部分按轮廓排除
portal_r2 = ellipse(69.5, 24, 16.5, 16.5)
hair_over_portal = polygon([(56, 8), (61, 9.5), (64, 12.5), (66, 16), (65.5, 20), (64, 23), (65, 25), (69, 28),
                            (71, 31), (70, 34), (68, 37), (66, 40), (60, 42), (55, 30)])
portal = (portal_r2 <= 1) & ~hair_over_portal
depth = np.where(portal, np.where(portal_r2 > .77, .12, .06), depth)
# 环绕星空窗的轨道环与小行星
depth = np.where((ellipse(86, 17, 3.5, 3.5) <= 1) | (ellipse(91, 28, 2.5, 2.5) <= 1) | (ellipse(61, 5, 3, 5) <= 1), .18, depth)

# 4. 左侧云朵与行星（在月牙前面一点）
clouds = ellipse(13, 35, 12, 5.5) <= 1
depth = np.where(clouds, .42, depth)
depth = np.where(ellipse(10, 32, 6, 5) <= 1, .36, depth)
receiver |= clouds | (ellipse(10, 32, 6, 5) <= 1) | (ellipse(77, 37, 6, 3.5) <= 1)
depth = np.where(ellipse(23, 22, 4, 5) <= 1, .52, depth)  # 左上星形饰品

# 5. 身体各部位（由远到近覆盖）
head = ellipse(46, 25, 15, 18)
depth = np.where(head <= 1, np.maximum(depth, dome(head, .56, .10)), depth)
face = ellipse(47, 33, 10, 9)
depth = np.where(face <= 1, np.maximum(depth, dome(face, .64, .08)), depth)
dress = ellipse(50, 68, 24, 16)
depth = np.where(dress <= 1, np.maximum(depth, dome(dress, .54, .08)), depth)
sleeve = polygon([(40, 44), (31, 56), (17, 71), (27, 75), (40, 64), (46, 54)])
depth = np.where(sleeve, np.maximum(depth, .62), depth)
torso = ellipse(49, 51, 12, 10)
depth = np.where(torso <= 1, np.maximum(depth, dome(torso, .62, .08)), depth)

# 6. 腿：膝盖最近，向脚尖逐渐退后
legs = polygon([(49, 50), (66, 49), (66.5, 74), (65.6, 77.4), (63.6, 80.2), (61.4, 83), (60.6, 86.2),
                (59.6, 87.2), (55.6, 87.4), (54.2, 84.6), (53.7, 79.6), (52, 75.2), (50, 66)])
leg_depth = .96 - .14 * np.clip((ys - 53) / 34, 0, 1)
depth = np.where(legs, np.maximum(depth, leg_depth), depth)

# 7. 抱着的水晶球与双手
ball = ellipse(54.5, 45.5, 7, 7)
depth = np.where(ball <= 1, np.maximum(depth, dome(ball, .84, .1)), depth)
for hand in (ellipse(49, 47, 4, 4.5), ellipse(60, 47, 3.5, 4.5)):
    depth = np.where(hand <= 1, np.maximum(depth, .86), depth)

# 8. 飘在前景的装饰：左下行星、右下蝴蝶、云朵
depth = np.where((ellipse(24, 86, 6, 5.5) <= 1) | (ellipse(26, 87, 12, 3.2) <= 1), .74, depth)
depth = np.where(ellipse(85, 82, 6, 7) <= 1, .72, depth)
depth = np.where(ellipse(79, 93, 8, 4.5) <= 1, .6, depth)

# 透明区域：用"按 alpha 加权的归一化卷积"从周围外推，避免边缘处深度突变
w = cv2.GaussianBlur(alpha, (0, 0), N * .03) + 1e-4
filled = cv2.GaussianBlur(depth * alpha, (0, 0), N * .03) / w
depth = depth * alpha + filled * (1 - alpha)
# 近处略微外扩再平滑：视差拉伸落在背景里而不是角色边缘
depth = cv2.dilate(depth, np.ones((3, 3), np.uint8))
depth = cv2.GaussianBlur(depth, (0, 0), N * .009)

# 小腿遮罩与投影
leg_mask = cv2.GaussianBlur(polygon([(51.8, 69), (64.5, 69), (64.6, 73.6), (65.6, 75.2), (65.6, 77.4), (64.4, 78.6), (63.6, 80.2), (62.8, 82),
                                     (61.4, 83), (60.9, 84.6), (60.6, 86.2), (59.6, 87.2), (57.6, 87.6), (55.6, 87.4), (54.6, 86.6), (54.2, 84.6),
                                     (54, 82), (53.7, 79.6), (53, 78.6), (52.2, 77.6), (52, 75.2)]).astype(np.float32), (0, 0), N * .0025)
# 受影遮罩排除压在上面的各身体部位，再略微柔化
receiver &= ~legs & (ball > 1) & (head > 1) & (dress > 1) & ~sleeve
receiver_soft = cv2.GaussianBlur(receiver.astype(np.float32) * alpha, (0, 0), N * .004)

data = np.stack([depth, leg_mask, receiver_soft], axis=2)
Image.fromarray((np.clip(data, 0, 1) * 255 + .5).astype(np.uint8), 'RGB').save(OUT, optimize=True)
print(f'{OUT.relative_to(ROOT)}: {OUT.stat().st_size // 1024} KB, depth {depth.min():.2f}..{depth.max():.2f}')


# 动作权重：硬遮罩先模糊成平滑的权重场，再相乘
def blur(m, sigma):
    """sigma 为图片宽度的百分比"""
    return cv2.GaussianBlur(m.astype(np.float32), (0, 0), N * sigma / 100)


# 身体各部位（同上）保持静止
body = (ball <= 1.18) | (ellipse(49, 47, 4.5, 5) <= 1) | (ellipse(60, 47, 4, 5) <= 1) | (torso <= 1) | (dress <= 1) | sleeve | legs
still = 1 - np.clip(blur(body, 1.2) * 1.6, 0, 1)

# 头部：头发外轮廓（含呆毛、发饰和贴脸的鬓发），下沿到下巴
head_outline = polygon([(29, 12), (33, 4.5), (40, 3.5), (48, 4.5), (55, 6.5), (60, 10), (64, 16), (66, 24), (66.5, 32), (64.5, 39),
                        (58, 39.5), (54, 38), (47, 40), (40, 40), (33, 40.5), (28, 36), (25.5, 28), (26.5, 19)])
head_weight = np.clip(blur(head_outline, 2.2) * 1.25, 0, 1) * still

# 发梢：按离两侧发根（与着色器的 ROOT_L / ROOT_R 一致）的距离渐增，只取肩膀以下（头顶的星饰、轨道环离发根也远，但不该动）；
# 月牙、云朵、星空窗和各处星饰不动
decor = moon & warm
for cx, cy, rx, ry in ((13, 35, 12, 5.5), (10, 32, 6, 5), (24, 86, 6, 5.5), (26, 87, 12, 3.2), (85, 82, 6, 7), (79, 93, 8, 4.5),
                       (84.5, 65, 4.5, 3), (69.5, 24, 17.5, 17.5), (86, 17, 4, 4), (91, 28, 3, 3), (23, 22, 4, 5), (87, 37, 4, 4)):
    decor |= ellipse(cx, cy, rx, ry) <= 1
reach = np.where(xs < 47, np.hypot(xs - 35, ys - 36), np.hypot(xs - 59, ys - 34))
ramp = np.clip((reach - 12) / 30, 0, 1) ** 1.3 * np.clip((ys - 33) / 8, 0, 1)
hair_weight = np.clip(blur(ramp * (alpha > .05) * (1 - blur(decor, .8)) * still * (1 - head_weight), 1), 0, 1)

rig = np.stack([head_weight, hair_weight, np.zeros_like(hair_weight)], axis=2)
# 权重场很平滑，256×256 足够（着色器按 uv 线性采样）
rig = cv2.resize(rig, (N // 2, N // 2), interpolation=cv2.INTER_AREA)
Image.fromarray((np.clip(rig, 0, 1) * 255 + .5).astype(np.uint8), 'RGB').save(RIG, optimize=True)
print(f'{RIG.relative_to(ROOT)}: {RIG.stat().st_size // 1024} KB')


# 闭眼底色：在原图分辨率上处理眼睛附近这一块
LIDS_BOX = (.34, .21, .64, .43)   # 与着色器的 LIDS_ORIGIN / LIDS_SIZE 一致
# 眼睛在脸部坐标系里（脸向左倾约 15°）：中心、开口（u 起点, u 终点, 中线偏移, 中线斜率）、（上半高, 下半高, 睫毛带厚）
EYES = (((.4235, .3365), (-.0362, .0298, .0003, -.07), (.0262, .0255, .0085)),
        ((.545, .299), (-.0348, .0305, -.002, .045), (.0255, .0252, .008)))
EYE_X, EYE_Y = np.array([.9659, -.2588]), np.array([.2588, .9659])
TIP, RIM = .0035, .003   # 睫毛尖高出睫毛带上沿的距离、眼睛下沿细线的宽度


def harmonic_fill(color, known, iters=300):
    """已知像素保持不变，其余像素解拉普拉斯方程（由粗到细逐级求解），得到与四周连续的平滑填充"""
    h, w = known.shape
    if min(h, w) > 12:
        weight = cv2.resize(known.astype(np.float32), (w // 2, h // 2), interpolation=cv2.INTER_AREA)
        small = cv2.resize(color * known[..., None], (w // 2, h // 2), interpolation=cv2.INTER_AREA) / np.maximum(weight, 1e-6)[..., None]
        coarse = cv2.resize(harmonic_fill(small, weight > .3, iters), (w, h), interpolation=cv2.INTER_LINEAR)
    else:
        coarse = np.broadcast_to(color[known].mean(0) if known.any() else color.mean((0, 1)), color.shape)
    f = np.where(known[..., None], color, coarse)
    pad = cv2.BORDER_REPLICATE
    for _ in range(iters):
        p = cv2.copyMakeBorder(f, 1, 1, 1, 1, pad)
        f = np.where(known[..., None], color, (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) * .25)
    return f


full = np.array(Image.open(SRC).convert('RGBA')).astype(np.float32) / 255
H, W = full.shape[:2]
bx0, by0, bx1, by1 = (int(LIDS_BOX[0] * W), int(LIDS_BOX[1] * H), int(LIDS_BOX[2] * W), int(LIDS_BOX[3] * H))
patch = full[by0:by1, bx0:bx1]
py, px = (np.mgrid[by0:by1, bx0:bx1] + .5) / np.array([H, W])[:, None, None]
# 需要填平的区域 = 闭眼时会被盖住的最大范围：睫毛尖到眼睛下沿细线
hole = np.zeros(px.shape, bool)
for (cx, cy), (u0, u1, mid0, slope), (top_h, bottom_h, _) in EYES:
    u = (px - cx) * EYE_X[0] + (py - cy) * EYE_X[1]
    v = (px - cx) * EYE_Y[0] + (py - cy) * EYE_Y[1]
    uc, half = (u0 + u1) / 2, (u1 - u0) / 2
    x = np.clip(np.abs(u - uc) / half, 0, 1)
    mid = mid0 + slope * (u - uc)
    top = mid - top_h * (1 - x ** 2.4) ** (1 / 2.4)
    bottom = mid + bottom_h * (1 - x ** 3.2) ** (1 / 3.2)
    hole |= (np.abs(u - uc) < half) & (v >= top - TIP * (1 - x ** 4)) & (v <= bottom + RIM)
rgb = patch[..., :3]
lum = rgb @ np.array([.299, .587, .114])
# 皮肤：不透明、够亮、偏暖（头发偏冷、睫毛和眼线偏暗）；开运算去掉发丝间隙里零星的点
skin = (patch[..., 3] > .99) & (lum > .8) & (rgb[..., 0] - rgb[..., 2] > .035) & (rgb[..., 0] > .9) & ~hole
skin = cv2.morphologyEx(skin.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
plate = harmonic_fill(rgb, skin)
# 底色很平滑，半分辨率足够
plate = cv2.resize(plate, (plate.shape[1] // 2, plate.shape[0] // 2), interpolation=cv2.INTER_AREA)
Image.fromarray((np.clip(plate, 0, 1) * 255 + .5).astype(np.uint8), 'RGB').save(LIDS, optimize=True)
print(f'{LIDS.relative_to(ROOT)}: {LIDS.stat().st_size // 1024} KB, {plate.shape[1]}×{plate.shape[0]}')

parser = argparse.ArgumentParser()
parser.add_argument('--preview')
args = parser.parse_args()
if args.preview:
    color = cv2.applyColorMap((depth * 255).astype(np.uint8), cv2.COLORMAP_TURBO)[:, :, ::-1]
    base = Image.new('RGB', (N, N), (255, 255, 255))
    base.paste(source, mask=source)
    over = Image.blend(base, Image.fromarray(color), .55)
    sheet = Image.new('RGB', (N * 2, N), (255, 255, 255))
    sheet.paste(over, (0, 0))
    sheet.paste(Image.fromarray(color), (N, 0))
    sheet.save(args.preview)
