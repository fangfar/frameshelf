import io
import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw


def draw_sample(role, variant):
    palette = [('#d8e1d2', '#5e796a'), ('#e6d7cb', '#a86d57')]
    background, accent = palette[variant]
    image = Image.new('RGB', (480, 600), background)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((32, 32, 448, 568), radius=32, outline='#ffffff', width=4)
    if role == '人脸':
        draw.ellipse((132, 106, 348, 382), fill='#473c39')
        draw.ellipse((158, 149, 322, 350), fill='#d69f8a')
        draw.ellipse((187, 233, 207, 246), fill='#473c39')
        draw.ellipse((273, 233, 293, 246), fill='#473c39')
        draw.arc((216, 265, 264, 296), 15, 165, fill='#a65f58', width=4)
        draw.rounded_rectangle((93, 355, 387, 508), radius=74, fill=accent)
    elif role == '服饰':
        draw.polygon([(171, 157), (206, 134), (274, 134), (309, 157), (373, 228),
                      (313, 281), (285, 249), (285, 465), (195, 465), (195, 249),
                      (167, 281), (107, 228)], fill=accent)
        draw.line((240, 141, 240, 465), fill='#f7f4ef', width=5)
    elif role == '整图参考':
        draw.ellipse((210, 104, 270, 164), fill=accent)
        points = [(240, 169), (235, 306), (316, 338), (350, 458)]
        draw.line(points, fill=accent, width=18, joint='curve')
        draw.line([(147, 345), (205, 221), (240, 193), (294, 241), (338, 287)], fill=accent, width=17)
        draw.line([(235, 306), (178, 396), (270, 466)], fill=accent, width=18)
    else:
        draw.rectangle((100, 92, 374, 390), fill='#f2ebd8', outline=accent, width=10)
        draw.line((240, 96, 240, 388), fill=accent, width=8)
        draw.line((104, 233, 372, 233), fill=accent, width=8)
        draw.polygon([(99, 390), (373, 390), (430, 530), (168, 530)], fill='#e7c68e')
    return image


def write_demo(path):
    examples = [
        ('人脸', '人脸', '示例人脸', '正面', '以人脸参考保持人物五官和脸型。'),
        ('人脸', '人脸', '示例人脸', '近正面', '保持人物长相和近正面朝向。'),
        ('服饰', '服饰', '极简开衫', '', '穿着鼠尾草绿长袖开衫。'),
        ('服饰', '服饰', '暖棕开衫', '', '穿着暖棕色长袖开衫。'),
        ('整图参考', '姿势', '正面坐姿', '全身', '保持参考中的正面全身坐姿、动作与构图。'),
        ('场景', '场景', '午后窗光', '', '侧窗透入午后的柔光，保留室内的明暗层次。'),
    ]
    index = {'format': 'drawing-mobile-library', 'version': 1, 'revision': '演示', 'items': []}
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, 'w') as archive:
        for number, (role, category, name, angle, prompt) in enumerate(examples, 1):
            file = f'images/{number}.jpg'
            thumb = f'thumbs/{number}.jpg'
            image = draw_sample(role, (number - 1) % 2)
            for member in (file, thumb):
                if member == thumb:
                    image.thumbnail((280, 280))
                content = io.BytesIO()
                image.save(content, 'JPEG', quality=85)
                archive.writestr(member, content.getvalue())
            index['items'].append(dict(id=str(number), role=role, category=category, name=name,
                                       angle=angle, zh=prompt, en='', image=file, thumb=thumb))
        archive.writestr('素材索引.json', json.dumps(index, ensure_ascii=False))


if __name__ == '__main__':
    write_demo(Path(__file__).resolve().parents[1] / '导出' / 'demo.zip')
