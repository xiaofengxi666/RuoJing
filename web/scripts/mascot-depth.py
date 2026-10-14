"""生成首页星灵的深度数据贴图 public/mascot-depth.png（供 Mascot.tsx 的 WebGL 着色器使用）。

用法（web/ 目录下）：python scripts/mascot-depth.py [--preview out.png]
依赖：numpy、opencv-python、Pillow。

贴图只用 RGB 三个通道（不用 alpha，避免浏览器预乘破坏数据）：
  R 深度：0 = 最远（星空窗），255 = 最近（膝盖/水晶球），手工按部位分层后平滑
  G 小腿遮罩：落座线以下只显示这部分，形成"腿垂在输入框前面"；着色器取它的模糊 mipmap 作为投在输入框上的影子
  B 受影遮罩：只有月牙和云朵接收角色的投影（星空窗是远处的天空；深度过渡带也不能当成受影面）
所有坐标都是原图宽高的百分比；换图时需要重新标定各部位。
"""
import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'public' / 'mascot.webp'
OUT = ROOT / 'public' / 'mascot-depth.png'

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
