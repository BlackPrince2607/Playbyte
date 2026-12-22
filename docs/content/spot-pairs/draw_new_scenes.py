"""Draw additional flat spot-the-difference base scenes with Pillow."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "apps" / "mobile" / "assets" / "spot-pairs"
W, H, S = 800, 500, 3
OUTLINE = (72, 48, 36)


def canvas(bg):
    im = Image.new("RGB", (W * S, H * S), bg)
    return im, ImageDraw.Draw(im)


def box(x0, y0, x1, y1):
    return [int(x0 * S), int(y0 * S), int(x1 * S), int(y1 * S)]


def rect(d, xy, fill, outline=OUTLINE, width=3, radius=0):
    b = box(*xy)
    if radius:
        d.rounded_rectangle(b, radius=int(radius * S), fill=fill, outline=outline, width=width * S)
    else:
        d.rectangle(b, fill=fill, outline=outline, width=width * S)


def ellipse(d, xy, fill, outline=OUTLINE, width=3):
    d.ellipse(box(*xy), fill=fill, outline=outline, width=width * S)


def poly(d, pts, fill, outline=OUTLINE, width=3):
    p = [(int(x * S), int(y * S)) for x, y in pts]
    d.polygon(p, fill=fill, outline=outline)
    if width:
        d.line(p + [p[0]], fill=outline, width=width * S, joint="curve")


def line(d, pts, fill=OUTLINE, width=3):
    d.line([(int(x * S), int(y * S)) for x, y in pts], fill=fill, width=width * S, joint="curve")


def save(im, name):
    im.resize((W, H), Image.Resampling.LANCZOS).save(ASSETS / f"{name}.jpg", "JPEG", quality=94)
    print("wrote", name)


def cloud(d, x, y, scale=1):
    ellipse(d, (x, y, x + 70 * scale, y + 34 * scale), (255, 255, 255), outline=(255, 255, 255), width=1)
    ellipse(d, (x + 18 * scale, y - 18 * scale, x + 58 * scale, y + 28 * scale), (255, 255, 255), outline=(255, 255, 255), width=1)


def star(d, x, y, r, fill):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((x + rr * math.cos(ang), y + rr * math.sin(ang)))
    poly(d, pts, fill, outline=fill, width=1)


def bedroom():
    im, d = canvas((255, 226, 196))
    rect(d, (0, 380, 800, 500), (196, 142, 98), outline=(196, 142, 98), width=0)
    for x in range(0, 800, 80):
        line(d, [(x, 380), (x - 30, 500)], (170, 116, 76), 2)
    # window
    rect(d, (540, 50, 740, 230), (140, 205, 245), width=5)
    line(d, [(640, 50), (640, 230)], OUTLINE, 4)
    line(d, [(540, 140), (740, 140)], OUTLINE, 4)
    rect(d, (520, 40, 548, 245), (236, 92, 120), radius=6)
    rect(d, (732, 40, 760, 245), (236, 92, 120), radius=6)
    # clock
    ellipse(d, (390, 45, 480, 135), (255, 250, 235))
    line(d, [(435, 90), (435, 62)], OUTLINE, 4)
    line(d, [(435, 90), (456, 100)], OUTLINE, 4)
    # bed
    rect(d, (40, 230, 90, 410), (150, 96, 62), radius=10)
    rect(d, (70, 290, 390, 410), (244, 236, 220), radius=12)
    rect(d, (150, 300, 390, 400), (86, 150, 220), radius=10)
    for x in (190, 250, 310):
        rect(d, (x, 302, x + 22, 398), (255, 214, 90), outline=(255, 214, 90), width=0)
    ellipse(d, (92, 300, 165, 350), (255, 255, 255))
    # teddy
    ellipse(d, (245, 245, 315, 315), (176, 116, 68))
    ellipse(d, (238, 232, 262, 258), (176, 116, 68))
    ellipse(d, (298, 232, 322, 258), (176, 116, 68))
    ellipse(d, (268, 278, 292, 298), (232, 190, 140), width=2)
    ellipse(d, (262, 266, 270, 275), (40, 30, 25), width=1)
    ellipse(d, (290, 266, 298, 275), (40, 30, 25), width=1)
    # rug
    ellipse(d, (180, 410, 560, 490), (92, 184, 150))
    ellipse(d, (230, 424, 510, 476), (250, 206, 92), width=2)
    # toy train
    rect(d, (590, 410, 670, 455), (220, 60, 60), radius=8)
    rect(d, (675, 420, 740, 455), (60, 120, 210), radius=8)
    ellipse(d, (600, 446, 624, 470), (45, 45, 55))
    ellipse(d, (638, 446, 662, 470), (45, 45, 55))
    ellipse(d, (690, 446, 714, 470), (45, 45, 55))
    rect(d, (610, 385, 635, 412), (45, 45, 55), radius=3)
    # bookshelf
    rect(d, (420, 190, 520, 380), (160, 104, 64))
    for y in (245, 305):
        line(d, [(420, y), (520, y)], OUTLINE, 3)
    colors = [(220, 70, 70), (70, 150, 220), (240, 190, 50), (80, 180, 100), (170, 90, 200)]
    for row, y in enumerate((200, 255, 315)):
        for i, c in enumerate(colors[: 4 if row == 1 else 5]):
            x = 430 + i * 17
            rect(d, (x, y, x + 13, y + 42), c, width=2)
    # lamp
    rect(d, (120, 160, 132, 225), (90, 90, 100), width=2)
    poly(d, [(92, 165), (160, 165), (145, 115), (107, 115)], (255, 210, 80))
    rect(d, (98, 224, 154, 236), (90, 90, 100), radius=4)
    # ball
    ellipse(d, (470, 420, 530, 480), (240, 90, 70))
    line(d, [(472, 450), (528, 450)], (255, 255, 255), 4)
    save(im, "shapes_bedroom_1")


def studio():
    im, d = canvas((232, 240, 226))
    rect(d, (0, 390, 800, 500), (176, 128, 90), outline=(176, 128, 90), width=0)
    # framed pictures
    rect(d, (50, 40, 170, 140), (120, 80, 50))
    rect(d, (62, 52, 158, 128), (120, 190, 230), width=2)
    ellipse(d, (110, 62, 140, 92), (255, 210, 60), width=2)
    poly(d, [(66, 124), (100, 84), (130, 124)], (70, 160, 90), width=2)
    rect(d, (200, 50, 300, 130), (120, 80, 50))
    rect(d, (212, 62, 288, 118), (250, 170, 120), width=2)
    ellipse(d, (232, 76, 268, 108), (230, 70, 90), width=2)
    # window
    rect(d, (600, 40, 760, 210), (150, 210, 245), width=5)
    line(d, [(680, 40), (680, 210)], OUTLINE, 4)
    cloud(d, 625, 90)
    # easel
    line(d, [(250, 420), (330, 150)], (150, 96, 50), 8)
    line(d, [(430, 420), (350, 150)], (150, 96, 50), 8)
    line(d, [(340, 150), (340, 430)], (150, 96, 50), 8)
    rect(d, (245, 150, 435, 310), (255, 252, 240), width=4)
    ellipse(d, (300, 175, 380, 245), (255, 190, 50), width=2)
    poly(d, [(255, 300), (320, 230), (380, 300)], (80, 170, 110), width=2)
    poly(d, [(340, 300), (400, 245), (425, 300)], (70, 130, 200), width=2)
    rect(d, (235, 308, 445, 322), (150, 96, 50))
    # stool
    ellipse(d, (500, 300, 600, 330), (190, 120, 70))
    line(d, [(515, 325), (505, 420)], (120, 75, 45), 7)
    line(d, [(585, 325), (595, 420)], (120, 75, 45), 7)
    # table
    rect(d, (40, 300, 210, 325), (160, 105, 65))
    line(d, [(55, 325), (55, 430)], (120, 75, 45), 8)
    line(d, [(195, 325), (195, 430)], (120, 75, 45), 8)
    # palette
    ellipse(d, (60, 255, 160, 300), (214, 170, 110))
    for i, c in enumerate([(220, 50, 50), (250, 200, 40), (50, 120, 220), (60, 170, 80), (160, 70, 190)]):
        ellipse(d, (72 + i * 16, 268, 86 + i * 16, 284), c, width=1)
    # brush jar
    rect(d, (165, 250, 205, 300), (140, 200, 230), radius=4)
    for i, x in enumerate((172, 182, 192)):
        line(d, [(x, 255), (x - 8 + i * 8, 205)], (170, 110, 60), 4)
        ellipse(d, (x - 12 + i * 8, 196, x - 4 + i * 8, 210), [(200, 40, 40), (40, 90, 200), (30, 30, 30)][i], width=1)
    # plant
    rect(d, (660, 330, 730, 410), (210, 100, 70), radius=8)
    for dx, dy in ((-30, -50), (0, -80), (30, -50), (-15, -20), (20, -25)):
        ellipse(d, (680 + dx, 330 + dy, 715 + dx, 370 + dy), (60, 160, 80))
    # paint tubes
    for i, c in enumerate([(230, 60, 60), (60, 140, 220), (250, 210, 50)]):
        rect(d, (520 + i * 32, 430, 544 + i * 32, 470), c, radius=4)
    save(im, "shapes_studio_1")


def harbor():
    im, d = canvas((150, 210, 245))
    cloud(d, 80, 60)
    cloud(d, 560, 40, 1.2)
    ellipse(d, (660, 40, 730, 110), (255, 214, 70))
    rect(d, (0, 260, 800, 500), (48, 140, 210), outline=(48, 140, 210), width=0)
    for y in range(290, 500, 36):
        for x in range((y // 36) % 2 * 30, 800, 90):
            line(d, [(x, y), (x + 18, y - 6), (x + 36, y)], (150, 205, 240), 3)
    # buildings
    for x, h, c in ((20, 120, (240, 150, 110)), (110, 160, (250, 210, 120)), (200, 100, (150, 200, 160))):
        rect(d, (x, 260 - h, x + 80, 265), c)
        for wy in range(260 - h + 18, 245, 34):
            for wx in (x + 14, x + 46):
                rect(d, (wx, wy, wx + 18, wy + 20), (90, 130, 170), width=2)
    # lighthouse
    poly(d, [(650, 270), (670, 90), (720, 90), (740, 270)], (250, 250, 245))
    for y in (130, 190):
        poly(d, [(662 + (y - 90) * 0.1, y), (728 - (y - 90) * 0.1, y), (732 - (y - 90) * 0.1, y + 24), (658 + (y - 90) * 0.1, y + 24)], (220, 50, 50), width=1)
    rect(d, (662, 60, 728, 92), (60, 60, 80))
    poly(d, [(655, 62), (695, 30), (735, 62)], (200, 40, 40))
    ellipse(d, (684, 66, 706, 86), (255, 230, 90), width=1)
    # sailboat
    poly(d, [(330, 330), (470, 330), (445, 370), (355, 370)], (170, 90, 50))
    line(d, [(400, 330), (400, 170)], (90, 60, 40), 5)
    poly(d, [(406, 180), (406, 320), (470, 320)], (255, 255, 255))
    poly(d, [(394, 200), (394, 320), (340, 320)], (240, 80, 80))
    # small boat
    poly(d, [(120, 410), (230, 410), (210, 440), (140, 440)], (240, 200, 60))
    # pier
    rect(d, (560, 360, 800, 390), (160, 110, 70))
    for x in (580, 660, 740):
        rect(d, (x, 390, x + 14, 460), (120, 80, 50), width=2)
    rect(d, (600, 320, 640, 360), (190, 130, 70))
    rect(d, (650, 330, 690, 360), (90, 150, 110))
    # buoy
    ellipse(d, (270, 430, 310, 475), (230, 50, 50))
    rect(d, (270, 446, 310, 458), (255, 255, 255), outline=(255, 255, 255), width=0)
    # gulls
    for x, y in ((300, 90), (360, 120), (480, 70)):
        line(d, [(x, y), (x + 14, y - 10), (x + 28, y)], (50, 50, 60), 3)
        line(d, [(x + 28, y), (x + 42, y - 10), (x + 56, y)], (50, 50, 60), 3)
    save(im, "city_harbor_1")


def plaza():
    im, d = canvas((160, 215, 245))
    cloud(d, 120, 50)
    cloud(d, 600, 60)
    rect(d, (0, 330, 800, 500), (214, 196, 170), outline=(214, 196, 170), width=0)
    # buildings
    for x, w, h, c in ((0, 150, 230, (236, 170, 140)), (150, 120, 190, (250, 220, 150)), (560, 120, 200, (170, 200, 230)), (680, 120, 240, (220, 160, 190))):
        rect(d, (x, 330 - h, x + w, 335), c)
        for wy in range(330 - h + 24, 270, 42):
            for wx in range(x + 16, x + w - 24, 38):
                rect(d, (wx, wy, wx + 20, wy + 26), (245, 245, 220), width=2)
    # awnings
    rect(d, (0, 250, 150, 280), (220, 60, 70))
    rect(d, (560, 255, 680, 285), (60, 140, 200))
    # fountain
    ellipse(d, (280, 360, 520, 440), (170, 180, 190))
    ellipse(d, (300, 370, 500, 425), (90, 180, 230), width=2)
    rect(d, (385, 270, 415, 390), (190, 195, 200))
    ellipse(d, (350, 255, 450, 285), (190, 195, 200))
    line(d, [(400, 255), (400, 215)], (160, 215, 245), 6)
    line(d, [(400, 225), (370, 260)], (170, 220, 250), 4)
    line(d, [(400, 225), (430, 260)], (170, 220, 250), 4)
    # cafe
    rect(d, (70, 350, 76, 420), (90, 70, 50), width=0)
    ellipse(d, (30, 335, 120, 360), (150, 100, 60))
    poly(d, [(20, 300), (130, 300), (75, 250)], (240, 190, 60))
    line(d, [(75, 300), (75, 340)], (90, 70, 50), 4)
    # umbrella 2
    poly(d, [(640, 330), (760, 330), (700, 280)], (230, 80, 110))
    line(d, [(700, 330), (700, 420)], (90, 70, 50), 4)
    ellipse(d, (655, 400, 745, 425), (150, 100, 60))
    # lamp
    line(d, [(230, 420), (230, 210)], (50, 55, 65), 6)
    ellipse(d, (214, 190, 246, 222), (255, 225, 120))
    # bench
    rect(d, (540, 420, 650, 440), (150, 95, 55))
    rect(d, (540, 390, 650, 405), (150, 95, 55))
    line(d, [(550, 440), (550, 470)], (70, 50, 40), 5)
    line(d, [(640, 440), (640, 470)], (70, 50, 40), 5)
    # tree planter
    rect(d, (150, 400, 210, 450), (180, 110, 80))
    ellipse(d, (135, 310, 225, 405), (70, 160, 80))
    # bicycle
    ellipse(d, (250, 440, 300, 490), None, width=4)
    ellipse(d, (330, 440, 380, 490), None, width=4)
    line(d, [(275, 465), (310, 430), (355, 465), (300, 465), (275, 465)], (200, 50, 50), 4)
    line(d, [(310, 430), (350, 430)], (200, 50, 50), 4)
    save(im, "city_plaza_1")


def pond():
    im, d = canvas((170, 220, 245))
    cloud(d, 560, 50)
    rect(d, (0, 150, 800, 500), (110, 180, 90), outline=(110, 180, 90), width=0)
    ellipse(d, (-80, 90, 180, 260), (60, 140, 70))
    ellipse(d, (620, 80, 880, 250), (60, 140, 70))
    rect(d, (40, 150, 60, 250), (120, 80, 50), width=2)
    rect(d, (720, 140, 740, 250), (120, 80, 50), width=2)
    ellipse(d, (70, 230, 730, 500), (60, 150, 210))
    ellipse(d, (100, 250, 700, 485), (80, 170, 220), outline=(80, 170, 220), width=0)
    # lily pads
    for x, y, flower in ((170, 330, True), (300, 410, False), (470, 320, True), (560, 420, False), (250, 280, False), (620, 350, True)):
        ellipse(d, (x, y, x + 80, y + 42), (70, 160, 80))
        poly(d, [(x + 40, y + 21), (x + 80, y + 8), (x + 80, y + 30)], (80, 170, 220), outline=(80, 170, 220), width=0)
        if flower:
            for a in range(0, 360, 60):
                dx = 14 * math.cos(math.radians(a))
                dy = 8 * math.sin(math.radians(a))
                ellipse(d, (x + 36 + dx, y + 8 + dy, x + 50 + dx, y + 22 + dy), (245, 140, 190), width=1)
            ellipse(d, (x + 38, y + 11, x + 48, y + 21), (255, 220, 70), width=1)
    # frogs
    for x, y in ((315, 395), (565, 405)):
        ellipse(d, (x, y, x + 46, y + 30), (90, 180, 60))
        ellipse(d, (x + 4, y - 10, x + 18, y + 6), (90, 180, 60), width=2)
        ellipse(d, (x + 28, y - 10, x + 42, y + 6), (90, 180, 60), width=2)
        ellipse(d, (x + 8, y - 6, x + 14, y), (20, 20, 20), width=1)
        ellipse(d, (x + 32, y - 6, x + 38, y), (20, 20, 20), width=1)
    # bridge
    poly(d, [(380, 250), (560, 250), (560, 270), (380, 270)], (160, 105, 60))
    for x in range(385, 560, 22):
        line(d, [(x, 250), (x, 270)], (110, 70, 40), 2)
    line(d, [(385, 235), (555, 235)], (120, 75, 45), 4)
    for x in (390, 470, 550):
        line(d, [(x, 235), (x, 252)], (120, 75, 45), 4)
    # reeds
    for x in (90, 105, 120, 690, 705, 720):
        line(d, [(x, 330), (x + 4, 220)], (60, 120, 50), 4)
        ellipse(d, (x - 2, 205, x + 10, 232), (120, 80, 45), width=1)
    # dragonfly
    ellipse(d, (400, 150, 450, 160), (60, 90, 160), width=1)
    ellipse(d, (410, 132, 432, 152), (190, 220, 250), width=1)
    ellipse(d, (420, 150, 442, 170), (190, 220, 250), width=1)
    # stepping stones
    for x, y in ((150, 455), (210, 470), (640, 460)):
        ellipse(d, (x, y, x + 50, y + 24), (160, 160, 155))
    # flowers on bank
    for x, y, c in ((40, 380, (250, 210, 60)), (760, 400, (240, 100, 140)), (30, 450, (180, 110, 220))):
        ellipse(d, (x, y, x + 26, y + 26), c)
        ellipse(d, (x + 8, y + 8, x + 18, y + 18), (255, 230, 80), width=1)
    save(im, "garden_pond_1")


def veggie():
    im, d = canvas((165, 215, 245))
    cloud(d, 80, 45)
    cloud(d, 520, 55, 1.1)
    ellipse(d, (680, 30, 750, 100), (255, 215, 70))
    rect(d, (0, 200, 800, 500), (120, 185, 90), outline=(120, 185, 90), width=0)
    # fence
    for x in range(0, 800, 40):
        rect(d, (x + 6, 170, x + 24, 240), (220, 190, 150), width=2)
    rect(d, (0, 185, 800, 197), (200, 165, 125), width=2)
    rect(d, (0, 215, 800, 227), (200, 165, 125), width=2)
    # shed
    rect(d, (620, 120, 770, 250), (190, 110, 70))
    poly(d, [(605, 125), (695, 60), (785, 125)], (140, 60, 50))
    rect(d, (670, 175, 720, 250), (120, 70, 45))
    # beds
    for x, y in ((40, 280), (300, 280), (40, 400), (300, 400)):
        rect(d, (x, y, x + 220, y + 90), (130, 85, 55), radius=6)
        rect(d, (x + 10, y + 10, x + 210, y + 80), (105, 70, 45), width=1)
    # carrots
    for i in range(5):
        x = 65 + i * 38
        poly(d, [(x, 310), (x + 18, 310), (x + 9, 350)], (240, 130, 40), width=2)
        line(d, [(x + 9, 310), (x + 2, 292)], (60, 150, 60), 3)
        line(d, [(x + 9, 310), (x + 16, 290)], (60, 150, 60), 3)
    # tomatoes
    for i in range(4):
        x = 325 + i * 48
        line(d, [(x + 12, 350), (x + 12, 300)], (60, 130, 50), 4)
        ellipse(d, (x, 312, x + 24, 336), (220, 50, 45))
        ellipse(d, (x - 4, 300, x + 12, 314), (60, 150, 60), width=1)
    # cabbages
    for i in range(4):
        x = 65 + i * 48
        ellipse(d, (x, 425, x + 40, 465), (130, 190, 90))
        ellipse(d, (x + 10, 435, x + 30, 455), (170, 215, 120), width=2)
    # pumpkins? sunflowers near right
    for x in (560, 610):
        line(d, [(x, 470), (x, 300)], (70, 130, 50), 5)
        ellipse(d, (x - 28, 265, x + 28, 321), (250, 195, 40))
        ellipse(d, (x - 13, 280, x + 13, 306), (120, 75, 35), width=1)
        ellipse(d, (x - 30, 360, x - 2, 380), (70, 150, 60), width=1)
    # scarecrow
    line(d, [(560, 260), (560, 140)], (130, 90, 50), 6)
    line(d, [(520, 175), (600, 175)], (130, 90, 50), 6)
    rect(d, (535, 165, 585, 225), (80, 130, 200))
    ellipse(d, (538, 112, 582, 156), (230, 190, 120))
    poly(d, [(525, 118), (595, 118), (560, 88)], (220, 180, 70))
    ellipse(d, (548, 128, 554, 134), (30, 30, 30), width=1)
    ellipse(d, (566, 128, 572, 134), (30, 30, 30), width=1)
    # watering can
    rect(d, (640, 400, 710, 455), (90, 160, 200), radius=8)
    poly(d, [(710, 415), (760, 390), (764, 400), (710, 430)], (90, 160, 200))
    ellipse(d, (650, 380, 695, 410), None, width=4)
    # wheelbarrow
    poly(d, [(560, 430), (650, 430), (635, 470), (575, 470)], (200, 70, 60))
    ellipse(d, (590, 462, 620, 492), (50, 50, 50))
    line(d, [(560, 435), (520, 420)], (110, 75, 45), 4)
    # butterfly
    ellipse(d, (400, 200, 425, 225), (250, 150, 40), width=2)
    ellipse(d, (430, 200, 455, 225), (250, 150, 40), width=2)
    line(d, [(427, 198), (427, 228)], (50, 40, 30), 3)
    save(im, "garden_veggie_1")


def rocket():
    im, d = canvas((38, 24, 72))
    import random
    rng = random.Random(7)
    for _ in range(70):
        x, y = rng.randint(5, 795), rng.randint(5, 495)
        r = rng.choice([1, 1, 2, 3])
        ellipse(d, (x, y, x + r * 2, y + r * 2), (255, 255, 240), outline=(255, 255, 240), width=0)
    for x, y in ((80, 60), (700, 420), (420, 40), (120, 430)):
        star(d, x, y, 12, (255, 230, 120))
    # ringed planet
    ellipse(d, (540, 250, 760, 300), (214, 180, 120))
    ellipse(d, (575, 150, 725, 300), (230, 150, 90))
    ellipse(d, (600, 180, 650, 215), (200, 120, 70), outline=(200, 120, 70), width=0)
    ellipse(d, (660, 230, 705, 265), (200, 120, 70), outline=(200, 120, 70), width=0)
    d.arc(box(540, 250, 760, 300), 0, 180, fill=(214, 180, 120), width=10 * S)
    # moon
    ellipse(d, (560, 40, 680, 160), (220, 220, 210))
    for x, y, r in ((590, 70, 12), (630, 100, 16), (600, 120, 8)):
        ellipse(d, (x, y, x + r * 2, y + r * 2), (185, 185, 178), width=1)
    # planets
    ellipse(d, (60, 300, 190, 430), (80, 160, 220))
    ellipse(d, (85, 330, 130, 360), (70, 180, 110), outline=(70, 180, 110), width=0)
    ellipse(d, (130, 370, 170, 405), (70, 180, 110), outline=(70, 180, 110), width=0)
    ellipse(d, (330, 380, 410, 460), (220, 90, 120))
    # rocket
    poly(d, [(250, 120), (290, 40), (330, 120)], (220, 60, 60))
    rect(d, (250, 120, 330, 300), (240, 240, 245), radius=20)
    ellipse(d, (272, 150, 308, 186), (90, 180, 230))
    poly(d, [(250, 240), (215, 310), (250, 300)], (220, 60, 60))
    poly(d, [(330, 240), (365, 310), (330, 300)], (220, 60, 60))
    poly(d, [(262, 300), (318, 300), (300, 370), (290, 390), (280, 370)], (255, 170, 40))
    poly(d, [(275, 300), (305, 300), (290, 350)], (255, 230, 90), width=1)
    # satellite
    rect(d, (420, 200, 470, 240), (190, 190, 200))
    rect(d, (370, 205, 415, 235), (50, 90, 180))
    rect(d, (475, 205, 520, 235), (50, 90, 180))
    line(d, [(445, 200), (445, 175)], (190, 190, 200), 3)
    ellipse(d, (437, 165, 453, 178), (230, 230, 230), width=1)
    # comet
    poly(d, [(760, 30), (690, 80), (705, 95), (770, 50)], (160, 210, 255), outline=(160, 210, 255), width=0)
    ellipse(d, (675, 72, 710, 107), (255, 250, 220))
    # astronaut
    ellipse(d, (150, 120, 200, 170), (245, 245, 245))
    ellipse(d, (160, 132, 190, 158), (60, 110, 170), width=1)
    rect(d, (150, 170, 200, 230), (245, 245, 245), radius=10)
    line(d, [(150, 185), (120, 210)], (245, 245, 245), 10)
    line(d, [(200, 185), (228, 165)], (245, 245, 245), 10)
    line(d, [(165, 230), (155, 270)], (245, 245, 245), 10)
    line(d, [(185, 230), (200, 268)], (245, 245, 245), 10)
    rect(d, (160, 180, 190, 205), (220, 60, 60), width=1)
    save(im, "space_rocket_1")


def moon():
    im, d = canvas((16, 14, 36))
    import random
    rng = random.Random(11)
    for _ in range(80):
        x, y = rng.randint(5, 795), rng.randint(5, 280)
        r = rng.choice([1, 1, 2])
        ellipse(d, (x, y, x + r * 2, y + r * 2), (255, 255, 240), outline=(255, 255, 240), width=0)
    for x, y in ((60, 50), (500, 40), (760, 200)):
        star(d, x, y, 10, (255, 230, 120))
    # earth
    ellipse(d, (600, 40, 730, 170), (60, 130, 220))
    ellipse(d, (625, 65, 670, 105), (80, 170, 90), outline=(80, 170, 90), width=0)
    ellipse(d, (675, 110, 715, 145), (80, 170, 90), outline=(80, 170, 90), width=0)
    # surface
    ellipse(d, (-100, 270, 900, 800), (190, 190, 185))
    for x, y, w in ((60, 360, 90), (250, 430, 120), (520, 380, 70), (680, 440, 100), (400, 330, 50)):
        ellipse(d, (x, y, x + w, y + w * 0.4), (160, 160, 156))
        ellipse(d, (x + 8, y + 4, x + w - 8, y + w * 0.32), (175, 175, 170), outline=(175, 175, 170), width=0)
    # dome
    d.pieslice(box(250, 190, 470, 410), 180, 360, fill=(170, 215, 235), outline=OUTLINE, width=3 * S)
    rect(d, (250, 295, 470, 320), (150, 155, 165))
    line(d, [(360, 190), (360, 300)], (110, 150, 170), 3)
    line(d, [(305, 210), (305, 300)], (110, 150, 170), 3)
    line(d, [(415, 210), (415, 300)], (110, 150, 170), 3)
    rect(d, (340, 270, 380, 320), (90, 100, 120))
    # rover
    rect(d, (520, 330, 640, 380), (220, 220, 225), radius=8)
    rect(d, (545, 300, 610, 332), (180, 190, 200), radius=6)
    for x in (530, 575, 615):
        ellipse(d, (x, 370, x + 28, 398), (60, 60, 65))
    line(d, [(580, 300), (580, 270)], (80, 80, 90), 3)
    ellipse(d, (570, 258, 590, 274), (230, 80, 70), width=1)
    # flag
    line(d, [(150, 400), (150, 270)], (220, 220, 220), 4)
    rect(d, (152, 272, 215, 312), (240, 140, 40))
    ellipse(d, (172, 282, 194, 302), (255, 255, 255), width=1)
    # solar panels
    for x in (60, 690):
        line(d, [(x + 40, 420), (x + 40, 370)], (120, 120, 130), 5)
        poly(d, [(x, 350), (x + 80, 335), (x + 80, 370), (x, 385)], (40, 70, 160))
        for i in range(1, 4):
            line(d, [(x + i * 20, 350 - i * 4), (x + i * 20, 385 - i * 4)], (120, 150, 220), 2)
    # antenna
    line(d, [(470, 300), (500, 220)], (200, 200, 210), 4)
    d.arc(box(475, 195, 525, 240), 200, 340, fill=(200, 200, 210), width=4 * S)
    # rocks
    for x, y in ((200, 450), (330, 460), (760, 330), (450, 440)):
        ellipse(d, (x, y, x + 36, y + 22), (140, 140, 138))
    save(im, "space_moon_1")


if __name__ == "__main__":
    bedroom()
    studio()
    harbor()
    plaza()
    pond()
    veggie()
    rocket()
    moon()
