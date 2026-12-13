from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

cache = Path(__file__).resolve().parents[2] / '.validation' / 'ruojing-film'
frames = sorted((cache / 'review').glob('*.jpg'))
font = ImageFont.truetype('C:/Windows/Fonts/arial.ttf', 14)
for start in range(0, len(frames), 20):
    sheet = Image.new('RGB', (1640, 1250), '#272334')
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(frames[start:start+20]):
        image = Image.open(path)
        image.draft('RGB', (408, 230))
        image.thumbnail((408, 230))
        left, top = (index % 4) * 410, index // 4 * 250
        sheet.paste(image, (left, top))
        frame = int(path.stem)
        draw.text((left+8, top+231), f'{frame/60:.2f} s     /    {frame/28.125:.2f} beats     /    {frame:04}', font=font)
    sheet.save(cache / f'review-{start//20+1}.jpg', quality=94)
