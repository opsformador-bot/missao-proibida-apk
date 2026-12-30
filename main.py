"""MISSÃO PROIBIDA - FPS 3D em Python (raycasting). Instale: pip install pygame
Versao MOBILE: joystick na esquerda, arraste a direita para mirar, botoes FOGO / R / II.
Teclado e mouse tambem funcionam."""
import array
import base64
import io
import json
import os
import math
import random
import sys

import pygame

FOV, N = 0.66, 24
RENDER_DIST = 30.0  # alcance maximo de desenho (paredes e sprites)
pygame.mixer.pre_init(22050, -16, 1, 512)
pygame.init()
try:
    display = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
except Exception:
    display = pygame.display.set_mode((960, 540))
DW, DH = display.get_size()
if DW < 200 or DH < 200:
    display = pygame.display.set_mode((960, 540))
    DW, DH = 960, 540
# o jogo desenha num buffer menor e so estica uma vez no fim (bem mais leve)
RES_MAX = 1200  # resolucao interna: maior = mais nitido (e mais pesado). Se travar, use 800
_k = min(1.0, RES_MAX / max(DW, DH))
SW, SH = int(DW * _k), int(DH * _k)
screen = pygame.Surface((SW, SH))
pygame.display.set_caption("Missão Proibida")
RAYS = 320  # colunas do cenario 3D: maior = paredes mais detalhadas (e mais pesado)
RW = RAYS if SW >= SH else int(RAYS * 0.62)
RH = max(120, int(RW * SH / SW))
U = max(0.6, min(SW / 960, SH / 540))
clock = pygame.time.Clock()
view = pygame.Surface((RW, RH))
F = pygame.font.SysFont(None, int(30 * U))
FB = pygame.font.SysFont(None, int(84 * U))
FS = pygame.font.SysFont(None, int(22 * U))


# ---------------- mapa ----------------
def build_map():
    m = [[0] * N for _ in range(N)]
    for i in range(N):
        m[0][i] = m[N - 1][i] = m[i][0] = m[i][N - 1] = 1

    def box(x, y, w, h, t):
        for j in range(y, y + h):
            for i in range(x, x + w):
                m[j][i] = t
    for (x, y, w, h) in [(5, 5, 4, 1), (5, 5, 1, 4), (15, 5, 4, 1), (18, 5, 1, 4),
                         (5, 18, 4, 1), (5, 15, 1, 4), (15, 18, 4, 1), (18, 15, 1, 4)]:
        box(x, y, w, h, 2)
    box(10, 10, 4, 4, 3)
    for (x, y) in [(11, 11), (12, 11), (11, 12), (12, 12), (11, 13)]:
        m[y][x] = 0
    for (x, y) in [(8, 2), (15, 2), (2, 8), (21, 8), (2, 15), (21, 15), (8, 21), (15, 21), (11, 6), (12, 17)]:
        m[y][x] = 1
    return m


MAP = build_map()
SPAWNS = [(2.5, 2.5), (21.5, 2.5), (2.5, 21.5), (21.5, 21.5), (12.5, 2.5), (12.5, 21.5), (2.5, 12.5), (21.5, 12.5)]


def raydist(px, py, rx, ry, maxd=1e9):
    mx, my = int(px), int(py)
    ddx = abs(1 / rx) if rx else 1e30
    ddy = abs(1 / ry) if ry else 1e30
    sx, sdx = (-1, (px - mx) * ddx) if rx < 0 else (1, (mx + 1 - px) * ddx)
    sy, sdy = (-1, (py - my) * ddy) if ry < 0 else (1, (my + 1 - py) * ddy)
    while True:
        if min(sdx, sdy) > maxd:
            return maxd, 0, 0
        if sdx < sdy:
            sdx += ddx
            mx += sx
            side = 0
        else:
            sdy += ddy
            my += sy
            side = 1
        if MAP[my][mx]:
            return (sdx - ddx if side == 0 else sdy - ddy), side, MAP[my][mx]


DEFAULT_MAP = MAP
BLOCK = set()  # celulas ocupadas por moveis (dentro das casas)
DIRS4 = ((0, -1), (0, 1), (1, 0), (-1, 0))  # cima, baixo, direita, esquerda


def set_map(g):
    global MAP
    MAP = g


def hitwall(x, y, r=0.28):
    return any(MAP[int(b)][int(a)] or (int(a), int(b)) in BLOCK
               for a, b in ((x - r, y - r), (x + r, y - r), (x - r, y + r), (x + r, y + r)))


def walk(o, mx, my):
    if not hitwall(o.x + mx, o.y):
        o.x += mx
    if not hitwall(o.x, o.y + my):
        o.y += my


# ---------------- som ----------------
def noise_snd(dur, vol, soft=True):
    try:
        n, v, b = int(22050 * dur), 0.0, array.array("h")
        for i in range(n):
            r = random.uniform(-1, 1)
            if soft:
                v = v * 0.88 + r * 0.12
                r = v * 3
            b.append(int(max(-32000, min(32000, vol * r * (1 - i / n) ** 2))))
        return pygame.mixer.Sound(buffer=b.tobytes())
    except Exception:
        return None


S_SHOT, S_ENEMY = noise_snd(0.2, 14000), noise_snd(0.13, 4500)
S_HIT, S_CLICK, S_HURT = noise_snd(0.05, 9000, False), noise_snd(0.04, 7000, False), noise_snd(0.15, 11000)


def play(s, vol=1.0):
    if s:
        s.set_volume(vol)
        s.play()


# ---------------- texturas procedurais ----------------
def make_tex(kind):
    s = pygame.Surface((64, 64))
    for y in range(64):
        for x in range(64):
            n = random.randint(-12, 12)
            if kind == 1:
                off = 16 if (y // 16) % 2 else 0
                if y % 16 < 2 or (x + off) % 32 < 2:
                    c = (155 + n, 152 + n, 140 + n)
                else:
                    b = (((y // 16) * 7 + (x + off) // 32 * 13) % 23) - 11
                    c = (142 + n + b, 62 + n // 2 + b // 2, 46 + n // 2)
            elif kind == 2:
                c = (120 + n, 120 + n, 114 + n)
            else:
                c = (72 + n // 2, 80 + n // 2, 90 + n // 2)
            s.set_at((x, y), tuple(max(0, min(255, v)) for v in c))
    if kind == 2:
        for _ in range(3):
            x, y = random.randint(5, 58), random.randint(0, 20)
            pts = [(x, y)]
            for _ in range(6):
                x += random.randint(-5, 5)
                y += random.randint(4, 10)
                pts.append((x, y))
            pygame.draw.lines(s, (60, 60, 56), False, pts, 1)
    if kind == 3:
        pygame.draw.rect(s, (40, 46, 54), (0, 0, 64, 64), 2)
        pygame.draw.line(s, (40, 46, 54), (0, 32), (63, 32), 2)
        for (a, b) in [(6, 6), (57, 6), (6, 57), (57, 57), (6, 38), (57, 38)]:
            pygame.draw.circle(s, (110, 116, 126), (a, b), 2)
        for i in range(0, 64, 8):
            pygame.draw.line(s, (200, 170, 40), (i, 54), (i + 6, 62), 3)
    return s


def shades(t):
    out = []
    for lv in range(8):
        f = 1 - lv / 8 * 0.93
        s = t.copy()
        s.fill((int(255 * f),) * 3, special_flags=pygame.BLEND_RGB_MULT)
        s.fill((int(9 * lv / 8), int(11 * lv / 8), int(16 * lv / 8)), special_flags=pygame.BLEND_RGB_ADD)
        out.append(s)
    return out


TEX = {k: shades(make_tex(k)) for k in (1, 2, 3)}
CACHE = {}


def make_tex2(kind):
    s = pygame.Surface((64, 64))
    base = {5: (206, 176, 74), 6: (72, 122, 184), 7: (92, 152, 96)}.get(kind, (110, 72, 42))
    rnd = random.Random(kind * 77)
    for y in range(64):
        for x in range(64):
            n = rnd.randint(-10, 10)
            if kind == 4:
                pl = (x // 10) % 2
                c = (112 + n + pl * 10, 72 + n // 2 + pl * 6, 42 + n // 3)
                if x % 10 == 0:
                    c = (60, 38, 22)
            else:
                c = (base[0] + n, base[1] + n, base[2] + n)
                if y > 52:
                    c = (c[0] * 7 // 10, c[1] * 7 // 10, c[2] * 7 // 10)
            s.set_at((x, y), tuple(max(0, min(255, v)) for v in c))
    if kind == 4:
        pygame.draw.rect(s, (40, 26, 16), (0, 0, 64, 64), 3)
        pygame.draw.rect(s, (225, 200, 70), (46, 30, 5, 6))
        pygame.draw.rect(s, (30, 30, 36), (10, 8, 44, 3))
    else:
        for _ in range(7):  # reboco caindo, aparecendo o tijolo
            px, py = rnd.randint(2, 54), rnd.randint(2, 50)
            pygame.draw.rect(s, (150, 74, 52), (px, py, rnd.randint(4, 9), rnd.randint(3, 7)))
        pygame.draw.line(s, (60, 54, 48), (rnd.randint(8, 56), 0), (rnd.randint(8, 56), 63), 1)
    return s


for _k in (4, 5, 6, 7):
    TEX[_k] = shades(make_tex2(_k))

# ---- estilo favela: casas coladas, de 1 a 3 andares, tijolo aparente e reboco colorido ----
KINDS = [("tijolo", (176, 84, 56)), ("laranja", (214, 128, 60)), ("amarelo", (222, 180, 60)),
         ("verde-agua", (60, 160, 150)), ("azul", (66, 110, 180)), ("creme", (222, 214, 200)),
         ("concreto", (140, 140, 146)), ("verde", (96, 150, 96))]
KIND_W = [26, 16, 10, 12, 12, 8, 10, 6]
HAZE = (172, 180, 192)


def shades_haze(t):
    out = []
    for lv in range(8):
        a_ = lv / 8 * 0.82
        s = t.copy()
        s.fill((int(255 * (1 - a_)),) * 3, special_flags=pygame.BLEND_RGB_MULT)
        s.fill((int(HAZE[0] * a_), int(HAZE[1] * a_), int(HAZE[2] * a_)), special_flags=pygame.BLEND_RGB_ADD)
        out.append(s)
    return out


def _noise_tex(kind):
    base = KINDS[kind][1]
    rnd = random.Random(900 + kind)
    s = pygame.Surface((64, 64))
    for y in range(64):
        for x in range(64):
            n = rnd.randint(-9, 9)
            if kind == 0:  # tijolo aparente
                off = 8 if (y // 8) % 2 else 0
                if y % 8 < 1 or (x + off) % 16 < 1:
                    c = (206, 188, 168)
                else:
                    bb = (((y // 8) * 5 + (x + off) // 16 * 11) % 17) - 8
                    c = (base[0] + n + bb, base[1] + n // 2 + bb // 2, base[2] + n // 2)
            else:
                c = (base[0] + n, base[1] + n, base[2] + n)
                if (x * 7 + kind * 13) % 23 < 3:  # mancha de umidade escorrendo
                    d = int(20 * y / 64)
                    c = (c[0] - d, c[1] - d, c[2] - d)
            s.set_at((x, y), tuple(max(0, min(255, v)) for v in c))
    if kind != 0:  # reboco caindo, aparecendo o tijolo
        for _ in range(4):
            pygame.draw.rect(s, (176, 84, 56), (rnd.randint(2, 52), rnd.randint(30, 54), rnd.randint(4, 9), rnd.randint(3, 7)))
    pygame.draw.rect(s, tuple(int(v * 0.72) for v in base), (0, 57, 64, 7))  # rodape sujo
    return s


def _with_window(tex, variant, kind):
    s = tex.copy()
    rnd = random.Random(kind * 31 + variant)
    wx, wy, ww, wh = 18, 14, 28, 30
    glass = rnd.choice([(26, 34, 44), (30, 40, 52), (255, 214, 130)])
    pygame.draw.rect(s, (236, 236, 232), (wx - 3, wy - 3, ww + 6, wh + 6))
    pygame.draw.rect(s, glass, (wx, wy, ww, wh))
    pygame.draw.line(s, (236, 236, 232), (wx + ww // 2, wy), (wx + ww // 2, wy + wh), 2)
    pygame.draw.rect(s, (160, 160, 156), (wx - 4, wy + wh + 1, ww + 8, 3))
    if variant == 2:  # com venezianas coloridas
        sc = rnd.choice([(40, 110, 60), (60, 90, 170), (120, 80, 44)])
        dk = tuple(int(v * 0.7) for v in sc)
        for sx in (wx - 11, wx + ww + 3):
            pygame.draw.rect(s, sc, (sx, wy - 2, 8, wh + 4))
            for yy in range(wy, wy + wh, 4):
                pygame.draw.line(s, dk, (sx, yy), (sx + 7, yy))
    return s


def _capped(tex):
    s = tex.copy()  # laje no alto da casa
    pygame.draw.rect(s, (96, 92, 88), (0, 0, 64, 7))
    pygame.draw.rect(s, (150, 146, 140), (0, 0, 64, 2))
    pygame.draw.rect(s, (58, 56, 54), (0, 7, 64, 2))
    return s


def _with_door(tex, kind):
    s = tex.copy()
    col = [(120, 78, 46), (60, 100, 170), (70, 130, 80), (170, 60, 50)][kind % 4]
    pygame.draw.rect(s, (46, 38, 32), (14, 10, 36, 54))
    pygame.draw.rect(s, col, (17, 13, 30, 51))
    for xx in range(23, 46, 7):
        pygame.draw.line(s, tuple(int(v * 0.7) for v in col), (xx, 13), (xx, 63))
    pygame.draw.rect(s, (225, 200, 70), (41, 38, 4, 4))
    return s


# TX[tile] = quadros de parede: body (andar de baixo), cap (com laje), mid (andar do meio), capup (ultimo andar)
TX = {k: dict(body=TEX[k], cap=TEX[k], mid=TEX[k], capup=TEX[k]) for k in TEX}
for _kd in range(8):
    _plain = _noise_tex(_kd)
    for _v, _tv in enumerate([_plain, _with_window(_plain, 1, _kd), _with_window(_plain, 2, _kd)]):
        _sb, _sc = shades_haze(_tv), shades_haze(_capped(_tv))
        TX[10 + 3 * _kd + _v] = dict(body=_sb, cap=_sc, mid=_sb, capup=_sc)
    _dt = _with_door(_plain, _kd)
    TX[40 + _kd] = dict(body=shades_haze(_dt), cap=shades_haze(_capped(_dt)),
                        mid=TX[10 + 3 * _kd]["body"], capup=TX[10 + 3 * _kd]["cap"])

# ceu de dia, meio nublado, e o morro distante (uma imagem so, que gira com a camera)
FV_BG = pygame.Surface((RW, RH * 2))
for _yy in range(RH * 2):
    if _yy < RH:
        _t = _yy / RH
        _c = (int(104 + 86 * _t), int(146 + 54 * _t), int(206 + 6 * _t))
    else:
        _t = (_yy - RH) / RH
        _c = (int(172 - 74 * _t), int(176 - 76 * _t), int(184 - 82 * _t))
    pygame.draw.line(FV_BG, _c, (0, _yy), (RW, _yy))
PW, PH = int(RW * 5.4), max(30, int(RH * 0.5))
PANO = pygame.Surface((PW, PH), pygame.SRCALPHA)
_pr = random.Random(5)


def _mix(c, a_):
    return tuple(int(c[i] * (1 - a_) + HAZE[i] * a_) for i in range(3))


def _hill(x, layer):
    return PH * (0.5 + 0.17 * layer) - 0.14 * PH * math.sin(2 * math.pi * x / PW * 2 + layer) - 0.1 * PH * math.sin(2 * math.pi * x / PW * 5 + layer * 2)


for _layer, _haze in enumerate((0.72, 0.5, 0.26)):  # camadas de casas empilhadas morro acima
    _bc = _mix((120, 104, 96), _haze)
    for _x in range(PW):
        pygame.draw.line(PANO, _bc + (255,), (_x, int(_hill(_x, _layer))), (_x, PH))
    for _ in range(int(PW / (4 + _layer * 2))):
        _hx, _w, _h = _pr.randrange(PW), _pr.randint(6 + _layer * 2, 12 + _layer * 3), _pr.randint(6 + _layer * 2, 14 + _layer * 4)
        _top = int(_hill(_hx, _layer)) - _h + _pr.randint(0, 5)
        _col = _mix(KINDS[_pr.choices(range(8), KIND_W)[0]][1], _haze)
        for _off in (-PW, 0, PW):
            pygame.draw.rect(PANO, _col + (255,), (_hx + _off, _top, _w, _h))
            pygame.draw.rect(PANO, _mix((90, 88, 86), _haze) + (255,), (_hx + _off, _top, _w, 2))
            if _pr.random() < 0.7:
                pygame.draw.rect(PANO, _mix((40, 48, 60), _haze) + (255,), (_hx + _off + 2, _top + 4, 2, 3))
BG = pygame.Surface((RW, RH * 2))
for yy in range(RH * 2):
    if yy < RH:
        t = yy / RH
        c = (12 + int(14 * t), 14 + int(16 * t), 20 + int(20 * t))
    else:
        t = (yy - RH) / RH
        c = (24 + int(36 * t), 26 + int(34 * t), 30 + int(30 * t))
    pygame.draw.line(BG, c, (0, yy), (RW, yy))


# ---------------- sprites ----------------
def make_soldier(col):
    s = pygame.Surface((64, 96), pygame.SRCALPHA)
    dk = tuple(int(c * 0.6) for c in col)
    for lx in (20, 34):
        pygame.draw.rect(s, (40, 40, 46), (lx, 58, 10, 34), border_radius=3)
        pygame.draw.rect(s, (22, 22, 24), (lx - 2, 88, 14, 8), border_radius=2)
    pygame.draw.rect(s, col, (16, 26, 32, 38), border_radius=6)
    pygame.draw.rect(s, dk, (20, 32, 24, 22), border_radius=4)
    pygame.draw.rect(s, col, (8, 28, 10, 30), border_radius=4)
    pygame.draw.rect(s, col, (46, 28, 10, 28), border_radius=4)
    pygame.draw.rect(s, (28, 28, 30), (30, 42, 32, 6))
    pygame.draw.rect(s, (28, 28, 30), (42, 46, 6, 12))
    pygame.draw.circle(s, (196, 156, 126), (32, 17), 10)
    pygame.draw.ellipse(s, dk, (20, 4, 24, 15))
    pygame.draw.rect(s, (24, 24, 24), (25, 17, 14, 5))
    return s


def make_pickup(kind):
    s = pygame.Surface((32, 32), pygame.SRCALPHA)
    if kind == "health":
        pygame.draw.rect(s, (235, 235, 235), (3, 6, 26, 22), border_radius=3)
        pygame.draw.rect(s, (200, 20, 20), (13, 9, 6, 16))
        pygame.draw.rect(s, (200, 20, 20), (8, 14, 16, 6))
    else:
        pygame.draw.rect(s, (80, 90, 50), (3, 8, 26, 20), border_radius=3)
        for i in range(4):
            pygame.draw.rect(s, (230, 190, 60), (7 + i * 6, 11, 4, 12))
    return s


SOLDIERS = [make_soldier(c) for c in [(80, 96, 62), (96, 84, 62), (62, 76, 96)]]

# ---- soldado do pacote de animacao (embutido no codigo) ----
SHEET_B64 = (
    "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"
)
_A = pygame.image.load(io.BytesIO(base64.b64decode(SHEET_B64)), "sheet.png").convert_alpha()
_A.fill((22, 22, 22), special_flags=pygame.BLEND_RGB_ADD)  # clareia um pouco o sprite escuro
FW, FH = 248, 192  # tamanho de cada quadro (4x o original)
S2 = 4


def _pair(sf):
    return (sf, pygame.transform.flip(sf, True, False))


def _row(r, n):
    return [_pair(_A.subsurface((i * FW, r * FH, FW, FH)).copy()) for i in range(n)]


R_IDLE, R_MOVE, R_RUN, R_SHOT1, R_SHOT2 = _row(0, 7), _row(1, 7), _row(2, 8), _row(3, 4), _row(4, 4)


def _front(sf, flash=0):
    """Tira o cano que aponta pro lado e poe a arma virada pra frente (pra quem olha)."""
    sw_, sh_ = FW // S2, FH // S2  # a analise e feita no tamanho original (rapido)
    m = pygame.mask.from_surface(pygame.transform.smoothscale(sf, (sw_, sh_)), 40)
    cols = [sum(m.get_at((x, y)) for y in range(sh_)) for x in range(sw_)]
    best, x = (0, 0), 0
    while x < sw_:  # maior trecho de colunas altas = corpo (arma e clarao sao finos)
        if cols[x] >= 8:
            s0 = x
            while x < sw_ and cols[x] >= 8:
                x += 1
            if x - s0 > best[1] - best[0]:
                best = (s0, x)
        else:
            x += 1
    l, r = best
    if r - l < 4:
        l, r = 0, sw_ - 1
    ys = sorted(y for x in range(r, sw_) for y in range(sh_) if m.get_at((x, y)))
    gy = ys[len(ys) // 2] * S2 + S2 // 2 if len(ys) > 12 else None
    out = pygame.Surface((FW, FH), pygame.SRCALPHA)
    out.blit(sf, ((sw_ // 2 - (l + r) // 2) * S2, 0), (0, 0, min(FW, (r + 1) * S2), FH))  # corpo, sem o cano, recentralizado
    if gy is not None:
        bx = FW // 2 + 4 * S2
        pygame.draw.rect(out, (28, 28, 32), (bx - 3 * S2, gy - 2 * S2, 7 * S2, 5 * S2))
        pygame.draw.rect(out, (90, 90, 98), (bx - S2, gy - S2, 3 * S2, 3 * S2))
        pygame.draw.rect(out, (8, 8, 8), (bx, gy, S2, S2))
        if flash:
            rad = (9 if flash == 2 else 5) * S2
            pts = [(bx + (rad if k % 2 == 0 else rad * 0.45) * math.cos(k * math.pi / 6),
                    gy + (rad if k % 2 == 0 else rad * 0.45) * math.sin(k * math.pi / 6)) for k in range(12)]
            pygame.draw.polygon(out, (255, 190, 50), pts)
            pygame.draw.circle(out, (255, 240, 170), (bx, gy), max(2, rad // 2))
            pygame.draw.circle(out, (255, 255, 255), (bx, gy), max(1, rad // 4))
    return _pair(out)


IDLE = [_front(fr[0]) for fr in R_IDLE]
MOVE = [_front(fr[0]) for fr in R_MOVE]
RUN = [_front(fr[0]) for fr in R_RUN]
SHOT1 = [_front(fr[0], f) for fr, f in zip(R_SHOT1, (0, 1, 2, 0))]
SHOT2 = [_front(fr[0], f) for fr, f in zip(R_SHOT2, (0, 1, 2, 0))]
TINT, SPR_CACHE = {}, {}

# ---- skin Hazmat, zumbis e retratos (embutidos no codigo) ----
HAZ_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAABYAAAAtCAYAAACqCZtVAAADn0lEQVR42p1XIYzjOBR9aQsKOlLAgsCAOSlkpQ8LFpSMZHCVAgsL"
    "S04qWSlwlwUWFg4ceDCwYEBgYMACgwMBCyzNaFQwlQ8kP3JcO51ZS1ES23l+fv/52wlwo4RhqH1tSqnA1xbcAj0cj972/W7nBZ/8"
    "KSgAHI5H74xmt6TY73ajwJ+Sgtmulstb4+JUlqOSXAGLNNXT6fTqAqAB9O8iTbVLjsnYAA/rNS6XC+7u7vCwXuOf798h0hRhGOJy"
    "ueBhvQYAvL294UMlIdIJkQ7DUJfblZZ5y4rZcd10OtXc9ybjhEgLIZBlWV/X1OpqcK7LsgxCCNjgtisGjVEcQ/xb9c923VgxgbWU"
    "EiJNAQBV1X68XK3amSRJfy+Kov1Cyr6fz2768ekJALDdbJAQDact5cCz7O2Xlxf89fUrAKBuBwicwNvNpmdcnk6I4hiNlNjudqjr"
    "GlJKxHGMJEnweDxCKeUlO+1eftS/fuFLFCEMQwDAe8cUAOaLBWT3rJTC+/s7/pMS5/O5nUGWYfntG8rnZwD4OXAFR5cB4jjuGXEd"
    "F/sdAIgI+9ZJmoH1PsuwWi5BRAPwhAhKqZ65qblSCgkRRJrikOfu7EZEOJVlP7Ij76KRsr8Y1MXam93YPuZ098ZiATBgyP2qqurl"
    "KIpCTxIirxe9qTTL2F5XpIqiQF1VmNkdevM7Ck/VRaQoCgghIIRAXVWtxkKIvrH2sHdpP1Ymtz5KiHpNOfEf8nwQPPOZsSYfkcAE"
    "tXeVuEtONsaENWM5uDNf5hbkKrzMWVLW37uZ2qtru9l8SuPAzsG2Zpy5Hp+esFoucSrLqwzoCnjAS3rMFa5VZvdLunTAwXUyNsFM"
    "K2ZZhjzPB/HwkZmZS5Y7maOTZ2VyPS8Im7Fz+zcZ+RaLOZgpFVtu4vMwEV0B8DMnHDLkqo08wVIEdVXpMabmB7XleXNw7hPNEbCP"
    "g7qqdF1VVylyzAlj58GJ64BIRB86EDr6BADQnEfObvYRlQNkBmrsGOsE5uAwe5/2NLJJ2MCBa2O006r93n0TdIFDNB+RwmUz850v"
    "k0g0Bzb7NvhTB+bP8vn5h3p9xWKxQNM0A7v9bhqo11fc39+jKAr8bpqe7WIGzMIvWP2dev+aND5XgmgOhAn1+Xzsv0GzA1yZzD4I"
    "RvPuN6MD9zLmheIKppm4DnmOaI4gTGiw40x8TMnwrb1x2u3NuZVOStnvPIEL1PatGbyx9mh+fT7+06B5/xv/B+92GDylRvGeAAAA"
    "AElFTkSuQmCC"
)
ZOMB_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAMAAAAAwCAMAAABwkIUsAAAAeFBMVEUAAAAODg5pg0+uuHiJhj1nVi9FYzMdOSg7KxsREhGYhhUv"
    "QyU4VDFlSRFHVDVEPBBadENWBwRTcD5vYSqEl2EXJhwwOidWakp6YRKEKif/HAAkMB1YUx4PDw8ZLiIdOSgAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAACaobR6AAAAKHRSTlMA/v7//////v///////////////////////////4D/1gAAAAAAAAAAiCFA8AAABahJREFU"
    "eNq9mQl7ojAQhp1EcpiIthXo1j3+/7/cmSRgLkCLNvvYRd4J+WYyuXC3+9ECVF7IX65+T2VOw1b+cv0NNs45x78NvIC/3gHfvlMA"
    "L+A/0QGcBwWVEG7lP9cBMyHcyn9sCMwl8VZ+d9H6mw6oaBAqeDq/W+Ayn6fQqP1YVDXC2/iaBHcbIKwkszoXHFAKoGmo++ny6XxN"
    "oNb/kAsBxsw4QPemB5QWAPrtTWEKqLc3XVmKtvJVgRKBENrQp7oWOgecEcJ/pQNKf305AV9fuhrhbXxdoBVSIMSPMcJUV3qDlD7o"
    "h9z9cA+sCQT0TjLGOWOCCj4iC7Khev4BUtjKPN4oxaEBrnA+gefzJYFaSym1ZmEhYYzhd0iyh+pj8U+Qrn7eAk2BtCHD/6tbhQ18"
    "XaCU1oycMWeQPASwAmPTA8ID8xRr3Dze1LeTW/gdAim4QSF7Z9RNuQMTJweMzRzAyGHDe/cPhRQSNvM1gYjfvQH+/07clPXf2RSA"
    "tD7GjCcCeBrFrXxNIICPrzfxRUgD8Qh2D3hnXj89ANL8xQ2YX4KwfcBFlT+Vrwj0CXK5jByvkiQDI8WtZjCSUYxwCQXlx18YiU2y"
    "G9jM1wT6CSpkR7iK+Ur9HW5eYEcR3FPz2LaCRMBWvioQE4Syjl9cnrcA7SXOcudAUT9KIrVX1M/TLEJ3EoGP88yBFYFCXDj8Aq8Q"
    "r/Ay48v1XYdHOUzrUpZhOW/WOeweE/gYvyQOUGNRDruFFaYRqCo8UohcFVzxaD2+RyALEWYu1i2N8nvr+5glOUwHLJj2CFwV/KZw"
    "9C/njeL3C/SzFA/pHRZriMZArb6YFHLfZJzDU45M+jM+KpznHO4WiBZnNzw/AD4+wE+z5ToxUx9jOSrAHB4zY8wR3JyNyZTwoPCm"
    "v+TJMF4USH1EBi1y5Xm2UhuR1z9DtI+spMCYI9hvcBspEfcKY/9y/ohAGLOESrHZW64Pt5jHKTDlSDRUEh5u8kV+r0DjDCYucZnO"
    "N3NZ/cp+Gnf0TdPcdvNxFtd4lih1Ph4GqEXmEgA+GDMkKB4j2/i0n8wEZBu2eYHLnFrDkFkJYRC2YKW75RtY4+C5tDj3+EUY0Njx"
    "ZKA3mMEKT1X7ehJ/nwPzAu0oEIw17lYLd/HWfcGbMDpgvQMsTma/Cdv7v5Uj4fc56rIYM3eOdOWMl39l17PRgTpnI29Z38m/ePMc"
    "DPAS+8uyyAE/FYWXLpWJZAv3AqU4i7Y9n89ti1fCyNayHhY4jVXPe2ZbiSeC2ECmDlD/x92xz461WzgtAZb/ASvOYUPv9HWt7W8O"
    "VDi3kwO9bTvnwWRg4Q/xM0T9v6tOjps5BXKwNBFaEfbzlAAd9OIK3WRR8smBDq6ih46SLBxoKIF2Ozvgl+qE6fZl6Ynr+9y02C7d"
    "Oxzg95HK7xNdg75ex1mKLApOa1WYZa5XDXTvFAzoGm+jRTtlQPGyHLIUSb9nObTEQyrD8Xj4/Pw8HA74QRXogb6ZQMk7IW5vNQDx"
    "0SFnhDh0Xb39woHcxYe4X+lJ4FhOpD99KVBy6LrE5Hg8TQbBAYCZ9ssbkB+CcwdgmTuTE4Xw83A6QX23scbhdHIGh1P52qZpFiNa"
    "CXHO98vcC3DhxeZZXxc4cVbynjkPDk5/+fRVB9YEpgZlfaBXOSgR9QnR9bDIad+W8x4HBXmA8ms8Twn1oMC8Rt5jpK/r3EqH2xpj"
    "DBSv7gSe0Tx3b38zjlVoCwtucJQeFAEu3g6mAgsHAfbNgodeX+cFaN0PQwuFA0GgdB5kuB2GniYj4l3Fw1wQ5D81pgILB+lHSljq"
    "kKDPXWs99L3OlkI+cBa4lMOQveIG3feD1iMvPMzjh4J4strmAjMH0ZYX0xCU+mZ//KOX84O8OTDzDn86IfPUwyJ+5fMLgRw4LP9w"
    "HvdYpO8Jv2nnHhbynvLDufPwP1IaUmHeohFQAAAAAElFTkSuQmCC"
)


def _img(b, name):
    return pygame.image.load(io.BytesIO(base64.b64decode(b)), name).convert_alpha()


HAZ_PORT = _img(HAZ_B64, "hazmat.png")
HAZANI_B64 = (
    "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"
    "4/2vX7+KiMjZ2ZmIiPzy6VOw6Z9fPn2S6cODRFEkw9FIkiSRsixlPptJXdeSXl6KiMjnz5/Rj/6goP1j/+j3U/85BvA8LuJYqqqS"
    "RVXJ/HokF0kkJp+JiMh8NpPppZGLJJIf//Kb/PTxo/zw4UN7z3j0o58OkPpHP/q9DQA0G0BiTJOmqRhj2vnPRVlvXGffy7JMiqX2"
    "piyKAfrRTwdI/aMf/V4GAMoNoOl2hOlD0T7vvhcg6Netn/aP/aPfc/3nGMDTtFdV1aY1V52aDEejZceYJO3P6XS6/EZVtdehH/10"
    "gNQ/+tHvawCg2QCa+8lEZvP5RirTpkKvrq7a9+5X+z8fHx/bsvA8BYp+3fpp/9g/+gPRP3hqAYiIXF9dSWLM2oeLqlo79MCmBh8f"
    "H+Wnjx/dAhj4bADXV1dtBzifzeQijmVRVXI9HktZllJVlcRxLEmSyP3dndR1/VLlj370v7l+2j/2j37/9Q8wgOP1204vXqU6beRn"
    "R0HV6rm9xq6EFhG5yTIREbnNc/Sjnw6Q+kc/+t+Md0/5Up7na5G/bfwi0jZ+WzBlWa599ybL2kLwlSzLJE3TVmccx20Fu5Xf91pE"
    "loumlmXQoB/9vkH7x/7RH4b+dxjAcdHfTZbJaDgUY8xaGSTGSF3XbUdoWVSV1HUtiTGSXl7ayM9X0K9bP+0f+0d/QPrfYQDHYYyR"
    "2XzePu9iy8A+rPa+34N+9NMBUv/oR/9bcf7cAmhX+ToFIE4nEJoBuNhVze4op5vedDs8e11RFO0oaDqdersnGv369NP+sX/0h6P/"
    "3fcogOvxuH24uAVgr02M8SYNmBhz9Fammyzr3fZRFIVMp1OvtsSgX7d+2j/2j/6w9L/DAA6nXP3PRVG0//+ukdK2UY79XpqmXnX4"
    "6Netn/aP/aM/LP3vMIDjsP/zrs4rhPQm+tFP+6f+0R+2/ncYwHHs0pYY0875jIZDEVnOAblzoO5zH8sJ/br10/6xf/SHo/8dBnA8"
    "u0Y+rnb702IPjjjkd6Af/XSA1D/60X9SAYB2AyiKYi11Gcdx+7DYVdJd7OlodiTl49no6Netn/aP/aM/HP3nTy0A24Bd4XaV72w+"
    "32j8bgFUVeV1B9iny+XauRmEBtCvRz/tH/tHfzj6zzGA4+geZNJ30tn9ZCKj4VBm8/lGWUwfHkTEyztiNcr1C/pp/9g/+kPSf+wB"
    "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"
)
_HZA = _img(HAZANI_B64, "hazmat_anim.png")
HZCW, HZCH = 64, 54  # tamanho de cada quadro da animacao


def _hzrow(r, n):
    return [_pair(_HZA.subsurface((i * HZCW, r * HZCH, HZCW, HZCH)).copy()) for i in range(n)]


H_IDLE, H_MOVE, H_RUN, H_SHOT = _hzrow(0, 2), _hzrow(1, 6), _hzrow(2, 8), _hzrow(3, 4)
_cls = R_IDLE[0][0]
CLASSIC_PORT = _cls.subsurface(_cls.get_bounding_rect()).copy()


ZW, ZH = 48, 48
_ZA = _img(ZOMB_B64, "zumbi.png")


def _zcanvas(i):
    c = pygame.Surface((ZW, ZH), pygame.SRCALPHA)
    c.blit(_ZA, (8, 0), (i * 32, 0, 32, 48))
    return c


ZSEQ, ZDEAD = {}, {}
for _n, _idx in (("zomb", (0, 1, 2)), ("skel", (3, 4, 5))):
    ZSEQ[_n] = [_pair(_zcanvas(i)) for i in _idx]
    _t = ZSEQ[_n][1][0].subsurface(ZSEQ[_n][1][0].get_bounding_rect()).copy()
    ZDEAD[_n] = []
    for _ang in (0, 12, 32, 58, 80, 90):
        _r = pygame.transform.rotate(_t, _ang) if _ang else _t
        _c = pygame.Surface((ZW, ZH), pygame.SRCALPHA)
        _c.blit(_r, _r.get_rect(midbottom=(ZW // 2, ZH - 1)))
        ZDEAD[_n].append(_pair(_c))

try:
    SAVE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "missao_save.txt")
except NameError:
    SAVE_FILE = "missao_save.txt"


# ---- economia do jogo (ajuste aqui) ----
PRECO_MOEDA = 0.05            # preco de cada moeda em reais
PACOTES = (100, 500, 1000, 2000)  # pacotes da loja (preco = moedas x PRECO_MOEDA)
SKIN_PRECO = {"hazmat": 300}    # preco das skins em moedas
MODO_TESTE = True             # True = compra SIMULADA (sem cobrar). Mude para False antes de publicar!


def load_save():
    d = {"skin": "classic", "coins": 0, "owned": ["classic"], "weapon": "m16"}
    try:
        t = open(SAVE_FILE).read().strip()
        if t in ("classic", "hunk", "hazmat"):  # formato antigo
            if t != "classic":
                d["skin"] = "hazmat"
                d["owned"].append("hazmat")
        else:
            d.update(json.loads(t))
    except Exception:
        pass
    d["owned"] = ["hazmat" if k == "hunk" else k for k in d["owned"]]
    if d["skin"] == "hunk":
        d["skin"] = "hazmat"
    if "classic" not in d["owned"]:
        d["owned"].insert(0, "classic")
    if d["skin"] not in d["owned"]:
        d["skin"] = "classic"
    if d.get("weapon") not in ("m16", "ia2", "ak47"):
        d["weapon"] = "m16"
    return d


def save_game(d):
    try:
        open(SAVE_FILE, "w").write(json.dumps(d))
    except Exception:
        pass

DEAD = []
_tight = IDLE[0][0].subsurface(IDLE[0][0].get_bounding_rect()).copy()
for _ang in (0, 12, 32, 58, 80, 90):
    _r = pygame.transform.rotate(_tight, _ang) if _ang else _tight
    _c = pygame.Surface((FW, FH), pygame.SRCALPHA)
    _c.blit(_r, _r.get_rect(midbottom=(FW // 2, FH - 1)))
    DEAD.append(_pair(_c))


# ---- favela: bandidos (soldado colorido), civis e moveis, tudo desenhado no codigo ----
BAND_A_B64 = (
    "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"
    "SUVORK5CYII="
)
BAND_B_B64 = (
    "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"
    "YII="
)
BCW, BCH = 72, 58  # tamanho de cada quadro dos ladroes


def _bset(b64, counts, s1, s2):
    sheet = _img(b64, "ladrao.png")
    rows = [[_pair(sheet.subsurface((i * BCW, r * BCH, BCW, BCH)).copy()) for i in range(n)]
            for r, n in enumerate(counts)]
    idle, move, run, shot, dead = rows
    return dict(idle=idle, move=move, run=run, s1=[shot[i] for i in s1], s2=[shot[i] for i in s2], dead=dead)


# ladrao A (terno, pistola) e ladrao B (chapeu, metralhadora)
BANDS = [_bset(BAND_A_B64, (7, 8, 8, 8, 5), (3, 4, 6, 7), (3, 5, 7, 6)),
         _bset(BAND_B_B64, (6, 8, 8, 4, 5), (0, 1, 2, 3), (0, 1, 2, 3))]
SOLDL = dict(idle=IDLE, move=MOVE, run=RUN, s1=SHOT1, s2=SHOT2, dead=DEAD)


CIV_B64 = (
    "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"
)
CVW, CVH = 36, 40  # tamanho de cada quadro dos civis
_CA = _img(CIV_B64, "civis.png")


def _ccell(c, r):
    return _pair(_CA.subsurface((c * CVW, r * CVH, CVW, CVH)).copy())


# civil A (cabelo ruivo, camisa azul) e civil B (camisa verde): parado, andando (5 quadros), maos pra cima, caido
CIV2 = [dict(idle=_ccell(0, r), walk=[_ccell(c, r) for c in range(1, 6)], up=_ccell(0, r + 1), dead=_ccell(1, r + 1))
        for r in (0, 2)]


def _prop(kind):
    if kind == "sofa":
        c = pygame.Surface((32, 18), pygame.SRCALPHA)
        pygame.draw.rect(c, (110, 44, 44), (0, 2, 32, 8))
        pygame.draw.rect(c, (150, 66, 66), (2, 8, 28, 8))
        pygame.draw.rect(c, (96, 36, 36), (0, 6, 4, 12))
        pygame.draw.rect(c, (96, 36, 36), (28, 6, 4, 12))
        return c, 0.42
    if kind == "table":
        c = pygame.Surface((24, 18), pygame.SRCALPHA)
        pygame.draw.rect(c, (150, 108, 64), (0, 2, 24, 5))
        pygame.draw.rect(c, (104, 72, 42), (2, 7, 3, 11))
        pygame.draw.rect(c, (104, 72, 42), (19, 7, 3, 11))
        pygame.draw.rect(c, (220, 220, 210), (9, 0, 6, 3))
        return c, 0.36
    if kind == "bed":
        c = pygame.Surface((34, 16), pygame.SRCALPHA)
        pygame.draw.rect(c, (104, 72, 42), (0, 4, 34, 12))
        pygame.draw.rect(c, (70, 112, 172), (3, 3, 28, 9))
        pygame.draw.rect(c, (235, 235, 235), (3, 1, 9, 5))
        return c, 0.34
    if kind == "tv":
        c = pygame.Surface((20, 24), pygame.SRCALPHA)
        pygame.draw.rect(c, (84, 62, 40), (1, 14, 18, 10))
        pygame.draw.rect(c, (20, 20, 26), (2, 2, 16, 12))
        pygame.draw.rect(c, (90, 120, 150), (4, 4, 6, 3))
        return c, 0.45
    if kind == "fridge":
        c = pygame.Surface((16, 34), pygame.SRCALPHA)
        pygame.draw.rect(c, (212, 218, 224), (0, 0, 16, 34))
        pygame.draw.rect(c, (150, 156, 162), (0, 12, 16, 2))
        pygame.draw.rect(c, (110, 116, 122), (12, 4, 2, 6))
        pygame.draw.rect(c, (110, 116, 122), (12, 17, 2, 8))
        return c, 0.86
    c = pygame.Surface((14, 26), pygame.SRCALPHA)
    pygame.draw.rect(c, (150, 80, 50), (3, 17, 8, 9))
    pygame.draw.circle(c, (50, 140, 60), (7, 8), 6)
    pygame.draw.circle(c, (70, 170, 80), (5, 6), 3)
    return c, 0.5


PROPS = {k: _prop(k) for k in ("sofa", "table", "bed", "tv", "fridge", "plant")}

# ---- mundo da favela (so o que esta num raio de 600 px "acorda") ----
CHUNK = 16
PX_PER_CELL = 20
ACTIVE_RADIUS = 600 / PX_PER_CELL  # 600 pixels = 30 celulas


def gen_favela(seed=11):
    rnd = random.Random(seed)
    Wd = Ht = 101
    g = [[0] * Wd for _ in range(Ht)]
    border = 10 + 3 * 6 + 100  # muro de concreto, 2 andares
    for i in range(Wd):
        g[0][i] = g[Ht - 1][i] = g[i][0] = g[i][Wd - 1] = border

    def avenue(v):  # ruas largas (sem casas) pra dar orientacao
        return v < 4 or 33 <= v <= 35 or 67 <= v <= 69 or v > 96
    blds = []
    for _try in range(9000):
        w, h = rnd.randint(3, 6), rnd.randint(3, 6)
        x, y = rnd.randint(1, Wd - 1 - w), rnd.randint(1, Ht - 1 - h)
        if any(avenue(xx) for xx in range(x, x + w)) or any(avenue(yy) for yy in range(y, y + h)):
            continue
        ok = True
        for yy in range(y - 1, y + h + 1):
            row = g[yy]
            for xx in range(x - 1, x + w + 1):
                if row[xx]:
                    ok = False
                    break
            if not ok:
                break
        if not ok:
            continue
        kind = rnd.choices(range(8), KIND_W)[0]
        fl = rnd.choices([1, 2, 3], [3, 4, 3])[0]
        if w * h >= 20 and fl < 3:
            fl += rnd.randint(0, 1)
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                g[yy][xx] = 10 + 3 * kind + rnd.choices([0, 1, 2], [45, 40, 15])[0] + 100 * (fl - 1)
        blds.append((x, y, w, h, kind, fl))
    houses, doors = {}, {}
    for hid, (x, y, w, h, kind, fl) in enumerate(blds):
        side = rnd.randrange(4)
        if side == 0:
            door, out = (x + rnd.randint(1, w - 2), y), (0, -1)
        elif side == 1:
            door, out = (x + rnd.randint(1, w - 2), y + h - 1), (0, 1)
        elif side == 2:
            door, out = (x, y + rnd.randint(1, h - 2)), (-1, 0)
        else:
            door, out = (x + w - 1, y + rnd.randint(1, h - 2)), (1, 0)
        g[door[1]][door[0]] = 40 + kind + 100 * (fl - 1)
        doors[door] = hid
        houses[hid] = dict(seed=rnd.randrange(1 << 30), bandit=rnd.random() < 0.45, cleared=False,
                           door=door, out=out, interior=None)
    reach, stack = {(2, 2)}, [(2, 2)]  # so fica porta onde da pra chegar
    while stack:
        cx, cy = stack.pop()
        for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = cx + ddx, cy + ddy
            if 0 <= nx < Wd and 0 <= ny < Ht and g[ny][nx] == 0 and (nx, ny) not in reach:
                reach.add((nx, ny))
                stack.append((nx, ny))
    for hid in list(houses):
        hh = houses[hid]
        if (hh["door"][0] + hh["out"][0], hh["door"][1] + hh["out"][1]) not in reach:
            bx, by, bw, bh, kind, fl = blds[hid]
            g[hh["door"][1]][hh["door"][0]] = 10 + 3 * kind + 100 * (fl - 1)
            del doors[hh["door"]]
            del houses[hid]
    nc = (Wd + CHUNK - 1) // CHUNK
    bych = {}
    for (x, y) in sorted(reach):
        if math.hypot(x - 2.5, y - 2.5) > 14:
            bych.setdefault((x // CHUNK, y // CHUNK), []).append((x, y))
    spawns, total = {}, 0
    for cy in range(nc):
        for cx in range(nc):
            cells = bych.get((cx, cy), [])
            lst = []
            for (x, y) in rnd.sample(cells, min(len(cells), rnd.randint(1, 2))):
                lst.append(dict(x=x + 0.5, y=y + 0.5, hp=60, alive=True, ck=(cx, cy)))
                total += 1
            spawns[(cx, cy)] = lst

    def tcol(t):
        b_ = t % 100
        if b_ >= 40:
            return tuple(int(c * 0.55) for c in KINDS[b_ - 40][1])
        if b_ >= 10:
            return KINDS[(b_ - 10) // 3][1]
        return (120, 120, 126)
    mm = pygame.Surface((Wd * FMS, Ht * FMS), pygame.SRCALPHA)
    mm.fill((0, 0, 0, 120))
    for y in range(Ht):
        for x in range(Wd):
            if g[y][x]:
                pygame.draw.rect(mm, tcol(g[y][x]) + (255,), (x * FMS, y * FMS, FMS, FMS))
    return dict(grid=g, doors=doors, houses=houses, spawns=spawns, total=total, nc=nc, W=Wd, H=Ht,
                start=(2.5, 2.5), mm=mm)


def gen_interior(seed, has_bandit):
    r = random.Random(seed)
    Wd, Ht = 13, 11
    wl = r.choice([5, 6, 7])
    g = [[0] * Wd for _ in range(Ht)]
    for x in range(Wd):
        g[0][x] = g[Ht - 1][x] = wl
    for y in range(Ht):
        g[y][0] = g[y][Wd - 1] = wl
    for y in list(range(1, 4)) + list(range(6, Ht - 1)):
        g[y][7] = wl
    g[Ht - 1][6] = 4
    ents, block = [], set()
    spots = [(1, 1), (3, 1), (5, 1), (1, 4), (1, 7), (4, 5), (9, 1), (11, 1), (11, 4), (9, 6), (11, 8), (9, 8)]
    r.shuffle(spots)
    for (x, y) in spots[:6]:
        img, psz = PROPS[r.choice(list(PROPS))]
        e = Ent(x + 0.5, y + 0.5, "prop", img)
        e.psz, e.aspect = psz, img.get_width() / img.get_height()
        ents.append(e)
        block.add((x, y))
    free = [(x, y) for y in range(1, 8) for x in range(1, Wd - 1) if g[y][x] == 0 and (x, y) not in block]
    r.shuffle(free)
    for (x, y) in free[:r.randint(1, 3)]:
        e = Ent(x + 0.5, y + 0.5, "enemy", None, 20)
        e.et, e.var = "civ", r.randrange(2)
        ents.append(e)
    if has_bandit:
        far = [c for c in free[3:] if math.hypot(c[0] - 6.5, c[1] - 9.3) > 4]
        for (x, y) in far[:r.choice([1, 1, 2])]:
            e = Ent(x + 0.5, y + 0.5, "enemy", None, 55)
            e.et, e.var = "band", r.randrange(2)
            ents.append(e)
    return dict(grid=g, start=(6.5, 9.3), ents=ents, block=block, exit=(6.5, 10.5))
PICK = {"health": make_pickup("health"), "ammo": make_pickup("ammo")}


# ---- arma em pixel art + sprite do tiro (embutidos no codigo) ----
GUN_B64 = (
    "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"
)
FLASH_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAHgAAAAoCAYAAAA16j4lAAADRUlEQVR42u1bMZKjMBAcUY72Usc8wg7Y9BxfwDsInN83CHgHL7DT"
    "JTg/wjHpOtUGaNhBljiBheQ1M1UUNlDlrp7pnpFsA3BwcHAAAIA8biWz8FyRMAWcYFbxqyWYk/TiCRZlK6Ym+ScUxRoLN/kfIZNI"
    "yVOWzE9JsChbMbfyQyqF28kDCu6TnKfuRAZWsWs7wWfWVhAbp6fqa5dkAKmr+1nsGRNnxEYx1ldWsM2qIU/H1ZxVo9a5lHpmOc1K"
    "hsCN85NKxT2RABKJtQHTr4+qy0cQp7F+Vp4ClG3UJC7Ow9SNjh4Q2ltW9WoxJle36wD2rTuNPO3kXaEph9Exh1T96MywAE+bWcCa"
    "QpFVmG26KYZg6ysEq1p0mqwCeSpkX5QUD5knIE9BHC4iuJJPO0l5oUOgT66SWQQaeu7g9di1ECqur99FqOYGo1oiDV2ibEXfTqia"
    "Nb6izBPyuJXytOuOzw8ppezO+uvPj+6ZwCCxbfT46IH48B6x8Sj9mOAYvFb4g1i0MUF04Lo1AG9Zd8bQ38dYF9fXroVk1T0ebCOx"
    "l0wUI/KWVQAZAPz944cP51HdNgBQcBi3xolAX71mgFnHOYIvRu819mIsQozz3hs24TQF2/opBWUKk4qbwt7THRJ/h9eWUBeMFB/F"
    "pWHyUYjGIjQVn44NcSlMU7GIhxfeamK9U4gpmZaELrlGNioEHcaCK+Q6tcf4+99Awb5WHpu5FiqPW2lNrt7zJqp0kZ0hE67QSzgb"
    "xqz6xnfed5zWfnqwn1903Johcee90S5F2Qo8grCHBairtSmCL+FGMTZFdygOxa934WvbNZlddZQ8kxXTaxG+iBhsyuCZDn94PeL+"
    "tTxupThcxGCgwl7rach6TMF6YmlvoyTGWLjjJoat5x8uIvYyaeBkBr58OF0yW71IHpJkAkcJDKjiXhnYDsYGO3Uv9rdQmEzf7Wue"
    "gnXCLO9F2YoYSrGSpOyZ3g86E0zlNcRO1p0yNDJcKl+UrcDN/dBfl/Wfn6cyxKbLs0XyqDIG15RN256LSuLKfsnhd5nkwz45FuEm"
    "8a6QZ1bKClWcrE0da3OQxCd5HK+u4JUOMquIyX9z4eAezPGEKmYWWMEcHBwcHE7xBatbW1G5dT0EAAAAAElFTkSuQmCC"
)
_g = pygame.image.load(io.BytesIO(base64.b64decode(GUN_B64)), "arma.png").convert_alpha()
def _fit(img, th, mw):
    f = min(th / img.get_height(), mw / img.get_width())
    if abs(f - 1) < 0.02:
        return img
    return pygame.transform.smoothscale(img, (max(1, int(img.get_width() * f)), max(1, int(img.get_height() * f))))


GUN = _fit(_g, SH * 0.6, SW * 0.5)
GUN_MUZ = (0.14, 0.02)  # ponta do cano (fracao do tamanho da arma)
_fa = pygame.image.load(io.BytesIO(base64.b64decode(FLASH_B64)), "tiro.png").convert_alpha()
_fs = _fa.get_height()
FLASH_PX = max(24, int(SH * 0.28))
FLASH = [pygame.transform.scale(_fa.subsurface((i * _fs, 0, _fs, _fs)).copy(), (FLASH_PX, FLASH_PX)) for i in range(3)]

# ---- armas: M16, Imbel IA2 e AK-47 (embutidas no codigo, com bastante detalhe) ----
M16_B64 = (
    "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"
)
IA2_B64 = (
    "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"
)
AK_B64 = (
    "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"
    "Xv4Pt4NdPosVpeoAAAAASUVORK5CYII="
)
IA2FP_B64 = (
    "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"
    "rY/9xP8BEe7QkHun5pgAAAAASUVORK5CYII="
)
AKFP_B64 = (
    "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"
)
ICON_M16 = _img(M16_B64, "m16.png")
ICON_IA2 = _img(IA2_B64, "ia2.png")
ICON_AK = _img(AK_B64, "ak47.png")
GUN_IA2 = _fit(_img(IA2FP_B64, "ia2_tela.png"), SH * 0.6, SW * 0.55)
GUN_AK = _fit(_img(AKFP_B64, "ak_tela.png"), SH * 0.6, SW * 0.55)
WEAPONS = [("m16", "M16", ICON_M16), ("ia2", "IMBEL IA2", ICON_IA2), ("ak47", "AK-47", ICON_AK)]
# como cada arma aparece na tela: imagem, ponta do cano, posicao
WEAPON_VIEW = {
    "m16": dict(img=GUN, muz=GUN_MUZ, rx=0.74, ty=0.04),
    "ia2": dict(img=GUN_IA2, muz=(0.03, 0.15), rx=1.03, ty=0.04),
    "ak47": dict(img=GUN_AK, muz=(0.02, 0.15), rx=1.03, ty=0.04),
}
VG = pygame.Surface((64, 36), pygame.SRCALPHA)
for vy in range(36):
    for vx in range(64):
        d = math.hypot((vx - 32) / 32, (vy - 18) / 18)
        VG.set_at((vx, vy), (0, 0, 0, int(max(0, min(190, (d - 0.55) * 330)))))
VG = pygame.transform.smoothscale(VG, (SW, SH))
RED = pygame.Surface((SW, SH))
RED.fill((190, 0, 0))


def label(text, font, color, pos, anchor="topleft"):
    im, sh = font.render(text, True, color), font.render(text, True, (0, 0, 0))
    r = im.get_rect(**{anchor: pos})
    screen.blit(sh, r.move(2, 2))
    screen.blit(im, r)


MS = max(3, int(4 * U))
MM_BASE = pygame.Surface((N * MS, N * MS), pygame.SRCALPHA)
MM_BASE.fill((0, 0, 0, 130))
for _y in range(N):
    for _x in range(N):
        if MAP[_y][_x]:
            pygame.draw.rect(MM_BASE, (150, 150, 160, 200), (_x * MS, _y * MS, MS, MS))
BTN_FIRE = (SW - 120 * U, SH - 130 * U, 72 * U)
BTN_RELOAD = (SW - 260 * U, SH - 70 * U, 44 * U)
BTN_PAUSE = (SW - 40 * U, 40 * U, 28 * U)
BTN_PLAY = pygame.Rect(SW - int(250 * U), SH - int(80 * U), int(230 * U), int(60 * U))      # ZONA PROIBIDA
BTN_ZOMBIE = pygame.Rect(SW - int(250 * U), SH - int(150 * U), int(230 * U), int(60 * U))   # MODO ZUMBI
BTN_FAV = pygame.Rect(SW - int(250 * U), SH - int(220 * U), int(230 * U), int(60 * U))      # MODO FAVELA
BTN_ACT = pygame.Rect(int(BTN_FIRE[0] - 85 * U), int(BTN_FIRE[1] - BTN_FIRE[2] - 62 * U), int(170 * U), int(50 * U))  # INVADIR / SAIR
FMS = max(2, int(3 * U))  # tamanho de cada celula no minimapa da favela
BTN_INV = pygame.Rect(int(20 * U), SH - int(80 * U), int(230 * U), int(60 * U))             # INVENTARIO
BTN_SHOP = pygame.Rect(int(20 * U), SH - int(150 * U), int(230 * U), int(60 * U))        # LOJA
BTN_BACK = pygame.Rect(int(14 * U), int(14 * U), int(130 * U), int(46 * U))
BTN_MENU = pygame.Rect(SW // 2 - int(100 * U), SH // 2 + int(95 * U), int(200 * U), int(52 * U))
JOY_R = 70 * U
UI = pygame.Surface((SW, SH), pygame.SRCALPHA)


class Touch:
    def __init__(s):
        s.f, s.seen_finger, s.lx, s.ly = {}, False, 0.0, 0.0

    def down(s, i, x, y, game):
        if game.state == "menu":
            if BTN_PLAY.collidepoint(x, y):
                game.start("normal")
            elif BTN_ZOMBIE.collidepoint(x, y):
                game.start("zombie")
            elif BTN_FAV.collidepoint(x, y):
                game.start("favela")
            elif BTN_INV.collidepoint(x, y):
                game.state = "inv"
            elif BTN_SHOP.collidepoint(x, y):
                game.state = "shop"
            return
        if game.state == "inv":
            game.inv_tap(x, y)
            return
        if game.state == "shop":
            game.shop_tap(x, y)
            return
        if game.state != "play":
            if BTN_MENU.collidepoint(x, y):
                game.go_menu()
            else:
                game.tap()
            return
        if game.action_btn and BTN_ACT.collidepoint(x, y):
            game.do_action()
            return
        for name, b in (("pause", BTN_PAUSE), ("reload", BTN_RELOAD), ("fire", BTN_FIRE)):
            if math.hypot(x - b[0], y - b[1]) < b[2] * 1.3:
                s.f[i] = dict(role=name, x=x, y=y)
                if name == "pause":
                    game.state = "pause"
                elif name == "reload":
                    game.start_reload()
                return
        s.f[i] = dict(role="move" if x < SW * 0.45 else "look", x=x, y=y, ox=x, oy=y)

    def move(s, i, x, y, dx, dy):
        f = s.f.get(i)
        if f:
            f["x"], f["y"] = x, y
            if f["role"] in ("look", "fire"):
                s.lx += dx
                s.ly += dy

    def up(s, i):
        s.f.pop(i, None)

    def clear(s):
        s.f.clear()

    def firing(s):
        return any(f["role"] == "fire" for f in s.f.values())

    def vector(s):
        for f in s.f.values():
            if f["role"] == "move":
                vx, vy = (f["x"] - f["ox"]) / JOY_R, (f["y"] - f["oy"]) / JOY_R
                m = math.hypot(vx, vy)
                if m < 0.12:
                    return 0.0, 0.0
                return (vx / m, vy / m) if m > 1 else (vx, vy)
        return 0.0, 0.0

    def take_look(s):
        r = (s.lx, s.ly)
        s.lx = s.ly = 0.0
        return r


touch = Touch()


class Ent:
    def __init__(s, x, y, kind, img, hp=0):
        s.x, s.y, s.kind, s.img, s.hp = x, y, kind, img, hp
        s.cd, s.dead, s.dt, s.alert, s.ph = random.uniform(0.6, 1.6), False, 0.0, False, random.random() * 6
        s.moving, s.ac, s.shoot_t, s.hurt_t, s.run = False, 0.0, 0.0, 0.0, False
        s.et = "sold"
        s.cref = None
        s.var = 0
        s.psz, s.aspect = 0.4, 1.0
        s.face, s.scared, s.wt, s.wd = True, False, 0.0, None

    def pic(s, flip):
        et = s.et
        if et == "civ":
            C = CIV2[s.var % 2]
            flip = not s.face
            if s.dead:
                fr = C["dead"]
            elif s.scared:
                fr = C["up"]
            elif s.moving:
                fr = C["walk"][int(s.ac * 6) % len(C["walk"])]
            else:
                fr = C["idle"]
        elif et in ("zomb", "skel"):
            flip = False
            if s.dead:
                fr = ZDEAD[et][min(5, int(s.dt / 0.09))]
            elif s.shoot_t > 0:
                fr = ZSEQ[et][int(s.shoot_t * 14) % 2 * 2]
            elif s.moving:
                fr = ZSEQ[et][(0, 1, 2, 1)[int(s.ac * 6) % 4]]
            else:
                fr = ZSEQ[et][1]
        else:
            L = BANDS[s.var % 2] if et == "band" else SOLDL
            if s.dead:
                fr = L["dead"][min(len(L["dead"]) - 1, int(s.dt / 0.09))]
            elif s.shoot_t > 0:
                seq = L["s1"] if s.ph > 3 else L["s2"]
                fr = seq[1 + min(2, int((0.4 - s.shoot_t) / 0.4 * 3))]
            elif s.moving:
                seq = L["run"] if s.run else L["move"]
                fr = seq[int(s.ac * 10) % len(seq)]
            else:
                fr = L["idle"][int(pygame.time.get_ticks() / 140 + s.ph * 3) % len(L["idle"])]
        img = fr[1 if flip else 0]
        if s.hurt_t > 0 and not s.dead:
            t = TINT.get(id(img))
            if t is None:
                t = TINT[id(img)] = img.copy()
                t.fill((130, 130, 130), special_flags=pygame.BLEND_RGB_ADD)
            img = t
        return img


class Game:
    def __init__(s):
        s.state, s.hi = "menu", 0
        s.mode = "normal"
        s.sv = load_save()
        s.skin = s.sv["skin"]
        s.toast, s.toast_until = "", 0
        s.new()

    def new(s):
        s.p = Ent(12.5, 8.5, "player", None)
        s.ang, s.pitch, s.kick, s.bobt = math.pi / 2, 0.0, 0.0, 0.0
        s.hp, s.mag, s.reserve, s.reload = 100.0, 30, 120, 0.0
        s.fire_cd, s.recoil, s.flash, s.heat = 0.0, 0.0, 0.0, 0.0
        s.hurt, s.hitm, s.killm = 0.0, 0.0, 0.0
        s.ents, s.wave, s.wave_t, s.banner = [], 0, 1.5, 0.0
        s.score = s.kills = 0
        s.run_coins = 0
        s.in_house, s.action_btn, s.near_h, s.prepared = None, None, None, None
        s.active, s.stream_t, s.outer, s.fv, s.bdead, s.mm_cache = set(), 0.0, None, None, 0, None

    def start(s, mode):
        s.mode = mode
        s.new()
        set_map(DEFAULT_MAP)
        BLOCK.clear()
        if mode == "favela":
            s.fv = gen_favela()
            set_map(s.fv["grid"])
            s.p.x, s.p.y = s.fv["start"]
            s.p.px, s.p.py = s.p.x, s.p.y
            s.ang = math.pi / 2
            s.stream()
        s.state = "play"

    def tap(s):
        if s.state == "dead" and pygame.time.get_ticks() - getattr(s, "dead_at", 0) < 1200:
            return
        if s.state == "dead":
            s.start(s.mode)
        elif s.state == "pause":
            s.state = "play"

    def save(s):
        s.sv["skin"] = s.skin
        save_game(s.sv)

    def go_menu(s):
        s.save()
        set_map(DEFAULT_MAP)
        BLOCK.clear()
        s.state = "menu"

    def say(s, text):
        s.toast, s.toast_until = text, pygame.time.get_ticks() + 2200

    def inv_tap(s, x, y):
        if BTN_BACK.collidepoint(x, y):
            s.state = "menu"
            return
        for (c, b), (key, _, _) in zip(card_rects(), SKINS):
            if b.collidepoint(x, y):
                if key in s.sv["owned"]:
                    s.skin = key
                    s.save()
                else:
                    s.state = "shop"
        for (c, b), (key, _, _) in zip(wcard_rects(), WEAPONS):
            if b.collidepoint(x, y):
                s.sv["weapon"] = key
                s.save()

    def shop_tap(s, x, y):
        if BTN_BACK.collidepoint(x, y):
            s.state = "menu"
            return
        pk, sk, sb = shop_rects()
        for r, n in zip(pk, PACOTES):
            if r.collidepoint(x, y):
                if MODO_TESTE:
                    s.sv["coins"] += n
                    s.save()
                    s.say("COMPRA DE TESTE: +%d moedas" % n)
                else:
                    s.say("Compras reais ainda nao disponiveis")
                return
        if sb.collidepoint(x, y):
            if "hazmat" in s.sv["owned"]:
                s.say("Voce ja tem essa skin")
            elif s.sv["coins"] >= SKIN_PRECO["hazmat"]:
                s.sv["coins"] -= SKIN_PRECO["hazmat"]
                s.sv["owned"].append("hazmat")
                s.save()
                s.say("Skin HAZMAT desbloqueada!")
            else:
                s.say("Moedas insuficientes")

    # ---------- favela ----------
    def stream(s):
        """So o que esta a menos de 600 px (30 celulas) fica 'vivo'; o resto volta a ser so a imagem do mapa."""
        fv, px, py = s.fv, s.p.x, s.p.y
        want = set()
        for cy in range(fv["nc"]):
            for cx in range(fv["nc"]):
                x0, y0 = cx * CHUNK, cy * CHUNK
                dx, dy = max(x0 - px, 0, px - (x0 + CHUNK)), max(y0 - py, 0, py - (y0 + CHUNK))
                if math.hypot(dx, dy) < ACTIVE_RADIUS:
                    want.add((cx, cy))
        for ck in want - s.active:  # entrou no raio: a imagem vira partida de verdade
            for d in fv["spawns"].get(ck, []):
                if d["alive"]:
                    e = Ent(d["x"], d["y"], "enemy", None, d["hp"])
                    e.et, e.cref = "band", d
                    e.var = int(d["x"] * 7 + d["y"] * 13) % 2
                    s.ents.append(e)
        for ck in s.active - want:  # saiu do raio: guarda o estado e volta a ser so imagem
            for e in [e for e in s.ents if e.cref is not None and e.cref["ck"] == ck]:
                e.cref["x"], e.cref["y"], e.cref["hp"] = e.x, e.y, e.hp
                s.ents.remove(e)
        s.active = want

    def get_interior(s, hid):
        h = s.fv["houses"][hid]
        if s.prepared is not None and s.prepared not in (hid, s.in_house):  # trocou de porta: some o cenario da outra casa
            s.fv["houses"][s.prepared]["interior"] = None
        if h["interior"] is None:  # o cenario so e criado quando o botao INVADIR aparece
            h["interior"] = gen_interior(h["seed"], h["bandit"] and not h["cleared"])
        s.prepared = hid
        return h["interior"]

    def world_tick(s, dt):
        s.action_btn = None
        if s.in_house is not None:
            if math.hypot(s.p.x - 6.5, s.p.y - 10.5) < 1.7:
                s.action_btn = "SAIR"
            return
        s.stream_t -= dt
        if s.stream_t <= 0:
            s.stream()
            s.stream_t = 0.25
        s.near_h = None
        cx, cy = int(s.p.x), int(s.p.y)
        for ddy in (-1, 0, 1):
            for ddx in (-1, 0, 1):
                hid = s.fv["doors"].get((cx + ddx, cy + ddy))
                if hid is not None and math.hypot(s.p.x - (cx + ddx + 0.5), s.p.y - (cy + ddy + 0.5)) < 1.5:
                    s.near_h = hid
        if s.near_h is not None:
            s.get_interior(s.near_h)
            s.action_btn = "INVADIR"
        elif s.prepared is not None:  # afastou da porta: o cenario some da memoria
            s.fv["houses"][s.prepared]["interior"] = None
            s.prepared = None

    def do_action(s):
        if s.in_house is not None:
            s.exit_house()
        elif s.near_h is not None:
            s.enter_house(s.near_h)

    def enter_house(s, hid):
        it = s.get_interior(hid)
        s.outer = dict(grid=MAP, ents=s.ents)
        set_map(it["grid"])
        BLOCK.clear()
        BLOCK.update(it["block"])
        s.ents = it["ents"]
        s.p.x, s.p.y = it["start"]
        s.p.px, s.p.py = s.p.x, s.p.y
        s.ang = -math.pi / 2
        s.in_house, s.action_btn, s.mm_cache = hid, None, None
        s.touch_reset = True

    def exit_house(s):
        hid = s.in_house
        h = s.fv["houses"][hid]
        if not any(e.et == "band" and not e.dead for e in s.ents):
            h["cleared"] = True
        set_map(s.outer["grid"])
        BLOCK.clear()
        s.ents = s.outer["ents"]
        dx, dy = h["out"]
        s.p.x, s.p.y = h["door"][0] + 0.5 + dx, h["door"][1] + 0.5 + dy
        s.p.px, s.p.py = s.p.x, s.p.y
        s.ang = math.atan2(dy, dx)
        h["interior"] = None
        s.in_house, s.prepared, s.action_btn = None, None, None
        s.stream()

    def on_kill(s, e):
        if e.et == "civ":
            s.sv["coins"] = max(0, s.sv["coins"] - 6)
            s.run_coins -= 6
            s.score -= 250
            s.say("Civil atingido! -6 moedas")
        elif e.et == "band":
            s.sv["coins"] += 4
            s.run_coins += 4
            if e.cref is not None:
                e.cref["alive"] = False
                s.bdead += 1
                if s.bdead == s.fv["total"]:
                    s.sv["coins"] += 200
                    s.run_coins += 200
                    s.say("MISSAO CUMPRIDA! +200 moedas")

    def mm_base(s):
        if s.mode == "favela" and s.in_house is None:
            half = 20
            x0 = max(0, min(s.fv["W"] - 2 * half, int(s.p.x) - half))
            y0 = max(0, min(s.fv["H"] - 2 * half, int(s.p.y) - half))
            sub = s.fv["mm"].subsurface((x0 * FMS, y0 * FMS, 2 * half * FMS, 2 * half * FMS)).copy()
            return FMS, sub, x0, y0
        if s.in_house is not None:
            if s.mm_cache is None:
                ms = max(3, int(7 * U))
                base = pygame.Surface((len(MAP[0]) * ms, len(MAP) * ms), pygame.SRCALPHA)
                base.fill((0, 0, 0, 130))
                for yy, row in enumerate(MAP):
                    for xx, v in enumerate(row):
                        if v:
                            pygame.draw.rect(base, (150, 150, 160, 220), (xx * ms, yy * ms, ms, ms))
                s.mm_cache = (ms, base)
            ms, base = s.mm_cache
            return ms, base.copy(), 0, 0
        return MS, MM_BASE.copy(), 0, 0

    def grab(s, on):
        pass

    def spawn(s):
        if s.mode == "zombie":
            for _ in range(min(24, 4 + s.wave * 3)):
                pts = [q for q in SPAWNS if math.hypot(q[0] - s.p.x, q[1] - s.p.y) > 8] or SPAWNS
                x, y = random.choice(pts)
                e = Ent(x + random.uniform(-.4, .4), y + random.uniform(-.4, .4), "enemy", None, 40 + s.wave * 8)
                e.et = random.choice(("zomb", "zomb", "skel"))
                s.ents.append(e)
            return
        n = min(16, 3 + s.wave * 2)
        for _ in range(n):
            pts = [q for q in SPAWNS if math.hypot(q[0] - s.p.x, q[1] - s.p.y) > 8] or SPAWNS
            x, y = random.choice(pts)
            e = Ent(x + random.uniform(-.4, .4), y + random.uniform(-.4, .4), "enemy",
                    random.choice(SOLDIERS), 50 + s.wave * 8)
            s.ents.append(e)

    # ---------- tiro ----------
    def shoot(s):
        p = s.p
        s.mag -= 1
        s.fire_cd, s.recoil, s.flash = 0.095, 1.0, 0.09
        s.kick += 1.5
        a = s.ang + random.gauss(0, 0.008 + s.heat * 0.03)
        s.heat = min(1, s.heat + 0.1)
        rx, ry = math.cos(a), math.sin(a)
        wd = raydist(p.x, p.y, rx, ry)[0]
        best, bl = None, 0
        for e in s.ents:
            if e.kind != "enemy" or e.dead:
                continue
            vx, vy = e.x - p.x, e.y - p.y
            proj, lat = vx * rx + vy * ry, abs(vx * ry - vy * rx)
            if 0.1 < proj < wd and lat < 0.3 and (best is None or proj < best[1]):
                best, bl = (e, proj), lat
        play(S_SHOT, 0.7)
        if best:
            e = best[0]
            crit = bl < 0.08
            e.hp -= random.randint(16, 28) * (2 if crit else 1)
            e.alert = True
            e.hurt_t = 0.12
            s.hitm = 0.15
            play(S_HIT, 0.6)
            if e.hp <= 0:
                e.dead, s.kills, s.killm = True, s.kills + 1, 0.3
                s.run_coins += 1
                s.sv["coins"] += 1
                s.score += 150 if crit else 100
                s.on_kill(e)
                if random.random() < 0.4:
                    k = random.choice(["health", "ammo"])
                    s.ents.append(Ent(e.x, e.y, k, PICK[k]))

    def start_reload(s):
        if s.reload <= 0 and s.mag < 30 and s.reserve > 0:
            s.reload = 1.7
            play(S_CLICK)

    # ---------- atualizacao ----------
    def update(s, dt):
        p, k = s.p, pygame.key.get_pressed()
        lx, ly = touch.take_look()
        s.ang += lx / SW * 3.4 + (k[pygame.K_RIGHT] - k[pygame.K_LEFT]) * 1.9 * dt
        lim = RH * 0.33
        s.pitch = max(-lim, min(lim, s.pitch - ly / SH * RH * 1.1))
        dx, dy = math.cos(s.ang), math.sin(s.ang)
        jx, jy = touch.vector()
        fw = k[pygame.K_w] - k[pygame.K_s] - jy
        st = k[pygame.K_d] - k[pygame.K_a] + jx
        vx, vy = dx * fw - dy * st, dy * fw + dx * st
        ln = math.hypot(vx, vy)
        if ln:
            run = (k[pygame.K_LSHIFT] and fw > 0) or (-jy > 0.6 and math.hypot(jx, jy) > 0.92)
            sp = (5.0 if run else 3.1) * min(1.0, ln) * dt
            walk(p, vx / ln * sp, vy / ln * sp)
            s.bobt += sp * 3.2
        s.kick *= max(0, 1 - 9 * dt)
        s.recoil = max(0, s.recoil - dt * 9)
        s.flash = max(0, s.flash - dt)
        s.heat = max(0, s.heat - dt * 1.5)
        s.fire_cd -= dt
        s.hurt, s.hitm, s.killm = max(0, s.hurt - dt), max(0, s.hitm - dt), max(0, s.killm - dt)
        s.banner = max(0, s.banner - dt)
        if s.reload > 0:
            s.reload -= dt
            if s.reload <= 0:
                take = min(30 - s.mag, s.reserve)
                s.mag += take
                s.reserve -= take
        elif (touch.firing() or k[pygame.K_SPACE]) and s.fire_cd <= 0:
            if s.mag > 0:
                s.shoot()
            else:
                s.start_reload()
        if k[pygame.K_r]:
            s.start_reload()
        if s.mode == "favela":
            s.world_tick(dt)
        # inimigos e itens
        for e in list(s.ents):
            if e.kind != "enemy":
                if e.kind in ("health", "ammo") and math.hypot(e.x - p.x, e.y - p.y) < 0.6:
                    if e.kind == "health":
                        s.hp = min(100, s.hp + 25)
                    else:
                        s.reserve += 30
                    s.ents.remove(e)
                    play(S_CLICK)
                continue
            if e.dead:
                e.dt += dt
                if e.dt > 14:
                    s.ents.remove(e)
                continue
            e.shoot_t, e.hurt_t = max(0, e.shoot_t - dt), max(0, e.hurt_t - dt)
            e.moving = False
            ex, ey = p.x - e.x, p.y - e.y
            d = math.hypot(ex, ey) or 0.01
            los = raydist(e.x, e.y, ex / d, ey / d)[0] >= d - 0.1
            if e.et == "civ":
                e.scared = d < 4
                if e.scared:
                    e.moving = False
                else:
                    e.wt -= dt
                    if e.wt <= 0:
                        e.wt = random.uniform(1.0, 3.0)
                        e.wd = random.choice((None, None, 0, 1, 2, 3))
                    if e.wd is not None:
                        v = 0.45 * dt
                        walk(e, DIRS4[e.wd][0] * v, DIRS4[e.wd][1] * v)
                        if DIRS4[e.wd][0]:
                            e.face = DIRS4[e.wd][0] > 0
                        e.moving = True
                        e.ac += dt
                    else:
                        e.moving = False
                continue
            if e.et in ("zomb", "skel"):
                e.alert = True
                if d > 0.85:
                    a = math.atan2(ey, ex) + (0 if los else math.sin(e.ph + pygame.time.get_ticks() / 500) * 0.9)
                    v = (1.0 + s.wave * 0.07) * dt
                    walk(e, math.cos(a) * v, math.sin(a) * v)
                    e.moving = True
                    e.ac += dt
                for o in s.ents:
                    if o is not e and o.kind == "enemy" and not o.dead:
                        ox, oy = e.x - o.x, e.y - o.y
                        od = math.hypot(ox, oy)
                        if 0 < od < 0.5:
                            walk(e, ox / od * dt, oy / od * dt)
                e.cd -= dt
                if d < 1.1 and e.cd <= 0:
                    e.cd = 1.0
                    e.shoot_t = 0.3
                    s.hp -= random.randint(7, 13)
                    s.hurt = 0.4
                    play(S_HURT, 0.9)
                continue
            e.alert = e.alert or los or d < 6
            if not e.alert:
                continue
            if d > (4.5 if los else 0.9):
                a = math.atan2(ey, ex) + (0 if los else math.sin(e.ph + pygame.time.get_ticks() / 500) * 0.9)
                v = (1.3 + s.wave * 0.06) * dt
                walk(e, math.cos(a) * v, math.sin(a) * v)
                e.moving = True
                e.run = not los
                e.ac += dt
            for o in s.ents:
                if o is not e and o.kind == "enemy" and not o.dead:
                    ox, oy = e.x - o.x, e.y - o.y
                    od = math.hypot(ox, oy)
                    if 0 < od < 0.5:
                        walk(e, ox / od * dt, oy / od * dt)
            e.cd -= dt
            if los and d < 14 and e.cd <= 0:
                e.cd = random.uniform(0.8, 1.6)
                e.shoot_t = 0.4
                play(S_ENEMY, max(0.1, 1 - d / 14))
                if random.random() < max(0.15, 0.6 - d * 0.035):
                    s.hp -= random.randint(5, 10)
                    s.hurt = 0.4
                    play(S_HURT, 0.8)
        if s.hp <= 0:
            s.state = "dead"
            s.dead_at = pygame.time.get_ticks()
            s.save()
            s.hi = max(s.hi, s.score)
        if s.mode != "favela" and not any(e.kind == "enemy" and not e.dead for e in s.ents):
            s.wave_t -= dt
            if s.wave_t <= 0:
                if s.wave > 0:  # bonus por limpar a onda
                    s.run_coins += 10
                    s.sv["coins"] += 10
                    s.save()
                s.wave += 1
                s.spawn()
                s.wave_t, s.banner = 4.0, 2.5

    # ---------- render ----------
    def render(s):
        p = s.p
        dx, dy = math.cos(s.ang), math.sin(s.ang)
        plx, ply = -dy * FOV, dx * FOV
        hz = RH // 2 + int(s.pitch + s.kick * 1.2 + math.sin(s.bobt * 2) * 1.5)
        fav_out = s.mode == "favela" and s.in_house is None
        view.blit(FV_BG if fav_out else BG, (0, hz - RH))
        if fav_out:  # o morro distante e uma imagem unica que gira com a camera
            ox = int(s.ang / (2 * math.pi) * PW) % PW
            view.blit(PANO, (-ox, hz - PH))
            view.blit(PANO, (PW - ox, hz - PH))
        zb = [0.0] * RW
        for x in range(RW):
            cam = 2 * x / RW - 1
            rx, ry = dx + plx * cam, dy + ply * cam
            dist, side, t = raydist(p.x, p.y, rx, ry, RENDER_DIST)
            if t == 0:
                zb[x] = 1e9
                continue
            dist = max(dist, 0.1)
            zb[x] = dist
            wx = (p.y + dist * ry) if side == 0 else (p.x + dist * rx)
            tx = int((wx - math.floor(wx)) * 64)
            if (side == 0 and rx > 0) or (side == 1 and ry < 0):
                tx = 63 - tx
            lh = min(int(RH / dist), RH * 4)
            lv = min(7, int(dist / 2.6) + side)
            base, fl = t % 100, t // 100 + 1  # t >= 100 = predio de varios andares
            bottom = hz + lh // 2
            for k in range(fl):
                top_k = bottom - lh * (k + 1)
                if top_k + lh <= 0:
                    break
                which = "cap" if fl == 1 else ("body" if k == 0 else ("capup" if k == fl - 1 else "mid"))
                key = (base, which, lv, tx, lh)
                col = CACHE.get(key)
                if col is None:
                    if len(CACHE) > 12000:
                        CACHE.clear()
                    col = CACHE[key] = pygame.transform.scale(TX[base][which][lv].subsurface((tx, 0, 1, 64)), (1, lh))
                view.blit(col, (x, top_k))
        inv = 1 / (plx * dy - dx * ply)
        lst = []
        for e in s.ents:
            sx, sy = e.x - p.x, e.y - p.y
            tx, ty = inv * (dy * sx - dx * sy), inv * (-ply * sx + plx * sy)
            if 0.2 < ty < RENDER_DIST:
                lst.append((ty, tx, e))
        pygame.transform.scale(view, (SW, SH), screen)
        # sprites desenhados na resolucao final da tela (muito mais pixels que antes)
        kx, ky = SW / RW, SH / RH
        for ty, tx, e in sorted(lst, key=lambda a: -a[0]):
            full = RH / ty * ky
            if e.kind == "enemy":
                if e.et == "sold":
                    h = full * 0.93
                    w = h * FW / FH
                elif e.et == "band":
                    h = full * 1.0
                    w = h * BCW / BCH
                elif e.et == "civ":
                    h = full * 1.1
                    w = h * CVW / CVH
                else:
                    h = full * 0.85
                    w = h * ZW / ZH
            elif e.kind == "prop":
                h = full * e.psz
                w = h * e.aspect
            else:
                h = w = full * 0.3
            if h < 2 or h > SH * 3 or w > SH * 3:
                continue
            top, h, w = int(hz * ky + full / 2 - h), int(h), int(w)
            base = e.pic(tx > 0) if e.kind == "enemy" else e.img
            key = (id(base), w, h)
            img = SPR_CACHE.get(key)
            if img is None:
                if len(SPR_CACHE) > 400:
                    SPR_CACHE.clear()
                size = (max(1, w), max(1, h))
                scaler = pygame.transform.scale if w > base.get_width() else pygame.transform.smoothscale
                img = SPR_CACHE[key] = scaler(base, size)
            img = img.copy()
            f = 1 - min(7, int(ty / 2.6)) / 8 * 0.93
            img.fill((int(255 * f),) * 3, special_flags=pygame.BLEND_RGB_MULT)
            x0 = int(SW / 2 * (1 + tx / ty)) - w // 2
            c, c1 = max(0, x0), min(SW, x0 + w)
            while c < c1:  # desenha so os trechos sem parede na frente
                if ty < zb[int(c / kx)]:
                    st = c
                    while c < c1 and ty < zb[int(c / kx)]:
                        c += 1
                    screen.blit(img, (st, top), (st - x0, 0, c - st, h))
                else:
                    c += 1
        # arma
        wv = WEAPON_VIEW[s.sv.get("weapon", "m16")]
        gun = wv["img"]
        gw, gh = gun.get_size()
        bx = int(SW * wv["rx"] - gw + math.sin(s.bobt) * 8 * U + s.recoil * 14 * U)
        by = SH - gh + int(gh * wv["ty"] + (abs(math.cos(s.bobt)) * 7 + s.recoil * 22) * U
                           + (s.reload > 0) * gh * 0.45 * math.sin(min(1, (1.7 - s.reload) / 1.7) * math.pi))
        screen.blit(gun, (bx, by))
        if s.flash > 0:
            fr = FLASH[0 if s.flash > 0.065 else 1 if s.flash > 0.035 else 2]
            screen.blit(fr, fr.get_rect(center=(bx + int(gw * wv["muz"][0]), by + int(gh * wv["muz"][1]))))
        if s.flash > 0:
            fl = pygame.Surface((SW, SH))
            fl.fill((255, 200, 120))
            fl.set_alpha(28)
            screen.blit(fl, (0, 0))
        screen.blit(VG, (0, 0))
        if s.hurt > 0 or s.hp < 30:
            RED.set_alpha(int(150 * min(1, s.hurt / 0.4)) + (int(40 + 30 * math.sin(pygame.time.get_ticks() / 150)) if s.hp < 30 else 0))
            screen.blit(RED, (0, 0))
        s.hud()

    def hud(s):
        cx, cy = SW // 2, SH // 2
        col = (255, 60, 60) if s.killm > 0 else (255, 255, 255)
        for a, b in [(int(-14 * U), int(-5 * U)), (int(5 * U), int(14 * U))]:
            pygame.draw.line(screen, (255, 255, 255), (cx + a, cy), (cx + b, cy), 2)
            pygame.draw.line(screen, (255, 255, 255), (cx, cy + a), (cx, cy + b), 2)
        if s.hitm > 0:
            for ax, ay in [(-1, -1), (1, -1), (-1, 1), (1, 1)]:
                pygame.draw.line(screen, col, (cx + ax * 8, cy + ay * 8), (cx + ax * 16, cy + ay * 16), 3)
        hw, hx, hy, hh = int(240 * U), SW // 2 - int(120 * U), SH - int(34 * U), int(24 * U)
        pygame.draw.rect(screen, (0, 0, 0), (hx - 2, hy - 2, hw + 4, hh + 4))
        pygame.draw.rect(screen, (200, 40, 40) if s.hp < 30 else (60, 200, 90), (hx, hy, int(hw * max(0, s.hp) / 100), hh))
        label("VIDA %d" % max(0, s.hp), FS, (255, 255, 255), (hx + 6, hy + 2))
        pi = HUDP[s.skin]
        screen.blit(pi, (hx - pi.get_width() - int(8 * U), hy + hh - pi.get_height()))
        label("%d / %d" % (s.mag, s.reserve), F, (255, 255, 255), (int(SW - 90 * U), int(18 * U)), "topright")
        label("MOEDAS %d" % s.sv["coins"], FS, (255, 220, 90), (int(SW - 90 * U), int(48 * U)), "topright")
        if s.action_btn:
            button(BTN_ACT, s.action_btn, (190, 60, 40))
        if pygame.time.get_ticks() < s.toast_until:
            label(s.toast, F, (255, 255, 120), (SW // 2, int(SH * 0.12)), "midtop")
        if s.reload > 0:
            label("RECARREGANDO", F, (255, 210, 80), (SW // 2, SH - 90), "center")
        elif s.mag == 0:
            label("SEM MUNICAO - R", F, (255, 90, 90), (SW // 2, SH - 90), "center")
        if s.mode == "favela":
            label("BANDIDOS %d/%d   PONTOS %d" % (s.bdead, s.fv["total"], s.score), F, (255, 255, 255), (SW // 2, 16), "midtop")
        else:
            label("ONDA %d   ABATES %d   PONTOS %d" % (s.wave, s.kills, s.score), F, (255, 255, 255), (SW // 2, 16), "midtop")
        if s.banner > 0:
            label("ONDA %d" % s.wave, FB, (255, 220, 120), (SW // 2, 120), "center")
        # minimapa
        ms, mm, mx0, my0 = s.mm_base()
        for e in s.ents:
            if e.kind == "enemy" and not e.dead and e.et != "civ":
                pygame.draw.circle(mm, (255, 60, 60), (int((e.x - mx0) * ms), int((e.y - my0) * ms)), 2)
        px, py = (s.p.x - mx0) * ms, (s.p.y - my0) * ms
        pygame.draw.line(mm, (255, 230, 80), (px, py), (px + math.cos(s.ang) * 9, py + math.sin(s.ang) * 9), 2)
        pygame.draw.circle(mm, (255, 230, 80), (int(px), int(py)), 2)
        screen.blit(mm, (14, 14))
        UI.fill((0, 0, 0, 0))
        jx, jy, kx, ky = SW * 0.14, SH * 0.72, SW * 0.14, SH * 0.72
        for f in touch.f.values():
            if f["role"] == "move":
                jx, jy = f["ox"], f["oy"]
                vx, vy = touch.vector()
                kx, ky = jx + vx * JOY_R, jy + vy * JOY_R
        pygame.draw.circle(UI, (255, 255, 255, 50), (int(jx), int(jy)), int(JOY_R), max(2, int(3 * U)))
        pygame.draw.circle(UI, (255, 255, 255, 110), (int(kx), int(ky)), int(JOY_R * 0.42))
        for b, col in ((BTN_FIRE, (255, 70, 60)), (BTN_RELOAD, (255, 210, 80)), (BTN_PAUSE, (230, 230, 230))):
            c = (int(b[0]), int(b[1]))
            pygame.draw.circle(UI, col + (130 if (b is BTN_FIRE and touch.firing()) else 80,), c, int(b[2]))
            pygame.draw.circle(UI, col + (200,), c, int(b[2]), max(2, int(3 * U)))
        screen.blit(UI, (0, 0))
        for txt, b in (("FOGO", BTN_FIRE), ("R", BTN_RELOAD), ("II", BTN_PAUSE)):
            label(txt, F, (255, 255, 255), (int(b[0]), int(b[1])), "center")

    def overlay(s, title, sub):
        veil = pygame.Surface((SW, SH))
        veil.set_alpha(170)
        screen.blit(veil, (0, 0))
        label(title, FB, (255, 255, 255), (SW // 2, SH // 2 - 50), "center")
        for i, t in enumerate(sub):
            label(t, F, (220, 220, 220), (SW // 2, SH // 2 + 20 + i * 32), "center")


SKIN_ANIMS = {
    "classic": [("PARADO", R_IDLE, 140), ("ANDANDO", R_MOVE, 110), ("CORRENDO", R_RUN, 85), ("ATIRANDO", R_SHOT1, 150)],
    "hazmat": [("PARADO", H_IDLE, 260), ("ANDANDO", H_MOVE, 120), ("CORRENDO", H_RUN, 90), ("ATIRANDO", H_SHOT, 170)],
}
SKINS = [("classic", "CLÁSSICO", CLASSIC_PORT), ("hazmat", "HAZMAT", HAZ_PORT)]
SKIN_ANCHOR = {"classic": 0.38, "hazmat": 0.33}
HUDP = {}
for _k2, _n2, _pimg in SKINS:
    _hh = int(46 * U)
    HUDP[_k2] = (pygame.transform.smoothscale if _hh < _pimg.get_height() else pygame.transform.scale)(
        _pimg, (max(1, int(_pimg.get_width() * _hh / _pimg.get_height())), _hh))


def title(text, y):
    ti = FB.render(text, True, (255, 255, 255))
    if ti.get_width() > SW * 0.94:
        ti = pygame.transform.smoothscale(ti, (int(SW * 0.94), int(ti.get_height() * SW * 0.94 / ti.get_width())))
    screen.blit(ti, ti.get_rect(midtop=(SW // 2, y)))


def button(rect, text, color, font=None):
    pygame.draw.rect(screen, color, rect, border_radius=int(12 * U))
    pygame.draw.rect(screen, (255, 255, 255), rect, max(2, int(3 * U)), border_radius=int(12 * U))
    label(text, font or F, (255, 255, 255), rect.center, "center")


def menu_btn():
    button(BTN_MENU, "MENU", (70, 70, 80), FS)


def _cards(y0):
    w, h, gap = int(SW * 0.38), int(SH * 0.34), int(SW * 0.06)
    x0 = (SW - 2 * w - gap) // 2
    out = []
    for i in range(2):
        c = pygame.Rect(x0 + i * (w + gap), y0, w, h)
        out.append((c, pygame.Rect(c.x + int(c.w * 0.12), c.bottom - int(32 * U), int(c.w * 0.76), int(26 * U))))
    return out


def card_rects():
    return _cards(int(SH * 0.19))


def wcard_rects():
    w, h, gap = int(SW * 0.28), int(SH * 0.34), int(SW * 0.03)
    x0, y0 = (SW - 3 * w - 2 * gap) // 2, int(SH * 0.63)
    out = []
    for i in range(3):
        c = pygame.Rect(x0 + i * (w + gap), y0, w, h)
        out.append((c, pygame.Rect(c.x + int(c.w * 0.1), c.bottom - int(32 * U), int(c.w * 0.8), int(26 * U))))
    return out


def _card(c, b, name, img, text, color, on, name_below):
    pygame.draw.rect(screen, (28, 36, 32), c, border_radius=int(10 * U))
    pygame.draw.rect(screen, (255, 210, 80) if on else (90, 100, 95), c, max(2, int(3 * U)), border_radius=int(10 * U))
    top = c.y + int(4 * U) + (0 if name_below else int(20 * U))
    bottom = b.y - int(4 * U) - (int(18 * U) if name_below else 0)
    area_h = max(4, bottom - top)
    sc = min(area_h / img.get_height(), c.w * 0.84 / img.get_width())
    scaler = pygame.transform.smoothscale if sc < 1 else pygame.transform.scale
    big = scaler(img, (max(1, int(img.get_width() * sc)), max(1, int(img.get_height() * sc))))
    screen.blit(big, big.get_rect(midtop=(c.centerx, top + (area_h - big.get_height()) // 2)))
    if name_below:
        label(name, FS, (255, 255, 255), (c.centerx, b.y - int(4 * U)), "midbottom")
    else:
        label(name, FS, (255, 255, 255), (c.centerx, c.y + int(4 * U)), "midtop")
    button(b, text, color, FS)


def inv_screen(g):
    screen.fill((14, 18, 16))
    title("INVENTÁRIO", int(SH * 0.03))
    coin_bar(g)
    button(BTN_BACK, "VOLTAR", (70, 70, 80), FS)
    for (c, b), (key, name, img) in zip(card_rects(), SKINS):
        on = g.skin == key
        owned = key in g.sv["owned"]
        _card(c, b, name, img, "EQUIPADO" if on else ("MUDAR" if owned else "NA LOJA"),
              (60, 120, 70) if on else ((40, 110, 180) if owned else (170, 120, 20)), on, False)
    label("ARMAS", F, (255, 210, 80), (SW // 2, int(SH * 0.565)), "midtop")
    for (c, b), (key, name, img) in zip(wcard_rects(), WEAPONS):
        on = g.sv.get("weapon", "m16") == key
        _card(c, b, name, img, "EQUIPADA" if on else "EQUIPAR", (60, 120, 70) if on else (40, 110, 180), on, True)


def char_screen(t, g):
    screen.fill((14, 18, 16))
    pygame.draw.rect(screen, (24, 30, 27), (0, int(SH * 0.82), SW, SH))
    title("MISSÃO PROIBIDA", int(SH * 0.03))
    names = dict((k, n) for k, n, _ in SKINS)
    label("SEU PERSONAGEM: " + names[g.skin], F, (255, 210, 80), (SW // 2, int(SH * 0.03 + 64 * U)), "midtop")
    anims = SKIN_ANIMS[g.skin]
    idx = (t // 2400) % len(anims)
    name, seq, ms = anims[idx]
    img = seq[(t // ms) % len(seq)][0]
    iw, ih = img.get_size()
    f = min(SH * 0.44 / ih, SW * 0.5 / iw)
    big = (pygame.transform.smoothscale if f < 1 else pygame.transform.scale)(img, (max(1, int(iw * f)), max(1, int(ih * f))))
    cx, base = SW // 2, int(SH * 0.82)
    pygame.draw.ellipse(screen, (0, 0, 0), (cx - int(28 * f), base - int(6 * U), int(56 * f), int(12 * U)))
    screen.blit(big, (cx - int(big.get_width() * SKIN_ANCHOR.get(g.skin, 0.38)), base - big.get_height()))
    label(name, FS, (255, 210, 80), (cx, base + int(4 * U)), "midtop")
    for i, ln in enumerate(["Joystick: andar", "Arraste: mirar", "FOGO: atirar", "R: recarregar"]):
        label(ln, FS, (200, 200, 200), (int(14 * U), int(SH * 0.4 + i * 22 * U)))
    button(BTN_PLAY, "ZONA PROIBIDA", (40, 150, 70))
    button(BTN_ZOMBIE, "MODO ZUMBI", (90, 130, 30))
    button(BTN_FAV, "MODO FAVELA", (160, 80, 30))
    button(BTN_INV, "INVENTÁRIO", (50, 90, 160))
    button(BTN_SHOP, "LOJA", (170, 120, 20))
    coin_bar(g)


def brl(v):
    return "R$ " + ("%.2f" % v).replace(".", ",")


def coin_icon(cx, cy, r):
    cx, cy = int(cx), int(cy)
    pygame.draw.circle(screen, (150, 100, 0), (cx, cy), r)
    pygame.draw.circle(screen, (255, 205, 50), (cx, cy), max(1, r - max(1, int(2 * U))))
    pygame.draw.circle(screen, (255, 240, 150), (cx - r // 3, cy - r // 3), max(1, r // 4))


def coin_bar(g):
    txt = F.render("%d" % g.sv["coins"], True, (255, 255, 255))
    x = SW - int(14 * U) - txt.get_width()
    coin_icon(x - int(16 * U), int(14 * U) + txt.get_height() // 2, int(11 * U))
    screen.blit(txt, (x, int(14 * U)))


def shop_rects():
    w, h, g2 = int(SW * 0.27), int(SH * 0.27), int(SW * 0.02)
    pk = [pygame.Rect(int(SW * 0.04) + (i % 2) * (w + g2), int(SH * 0.3) + (i // 2) * (h + int(SH * 0.04)), w, h)
          for i in range(4)]
    sk = pygame.Rect(int(SW * 0.66), int(SH * 0.3), int(SW * 0.3), int(SH * 0.58))
    sb = pygame.Rect(sk.x + int(sk.w * 0.1), sk.bottom - int(46 * U), int(sk.w * 0.8), int(38 * U))
    return pk, sk, sb


def shop_screen(g):
    screen.fill((14, 18, 16))
    title("LOJA", int(SH * 0.03))
    button(BTN_BACK, "VOLTAR", (70, 70, 80), FS)
    coin_bar(g)
    pk, sk, sb = shop_rects()
    for r, n in zip(pk, PACOTES):
        pygame.draw.rect(screen, (28, 36, 32), r, border_radius=int(10 * U))
        pygame.draw.rect(screen, (255, 210, 80), r, max(2, int(2 * U)), border_radius=int(10 * U))
        coin_icon(r.x + int(24 * U), r.y + int(r.h * 0.34), int(14 * U))
        label("%d" % n, F, (255, 255, 255), (r.x + int(46 * U), r.y + int(r.h * 0.1)))
        label("moedas", FS, (200, 200, 200), (r.x + int(46 * U), r.y + int(r.h * 0.1) + int(24 * U)))
        label(brl(n * PRECO_MOEDA), F, (120, 230, 130), (r.centerx, r.bottom - int(6 * U)), "midbottom")
    pygame.draw.rect(screen, (28, 36, 32), sk, border_radius=int(10 * U))
    pygame.draw.rect(screen, (255, 210, 80), sk, max(2, int(2 * U)), border_radius=int(10 * U))
    label("SKIN HAZMAT", FS, (255, 255, 255), (sk.centerx, sk.y + int(6 * U)), "midtop")
    sc = min((sk.h - int(110 * U)) / HAZ_PORT.get_height(), sk.w * 0.7 / HAZ_PORT.get_width())
    big = pygame.transform.scale(HAZ_PORT, (max(1, int(HAZ_PORT.get_width() * sc)), max(1, int(HAZ_PORT.get_height() * sc))))
    screen.blit(big, big.get_rect(midtop=(sk.centerx, sk.y + int(26 * U))))
    coin_icon(sk.centerx - int(24 * U), sb.y - int(14 * U), int(10 * U))
    label("%d" % SKIN_PRECO["hazmat"], FS, (255, 255, 255), (sk.centerx - int(10 * U), sb.y - int(22 * U)))
    own = "hazmat" in g.sv["owned"]
    button(sb, "COMPRADO" if own else "COMPRAR", (60, 120, 70) if own else (40, 110, 180), FS)
    if pygame.time.get_ticks() < g.toast_until:
        label(g.toast, F, (255, 255, 120), (SW // 2, int(SH * 0.19)), "midtop")
    if MODO_TESTE:
        label("MODO TESTE: compras simuladas, sem cobranca", FS, (255, 120, 120), (SW // 2, int(SH * 0.95)), "midtop")


def main():
    g = Game()
    while True:
        dt = min(0.05, clock.tick(60) / 1000)
        for e in pygame.event.get():
            t = e.type
            if t == pygame.QUIT:
                pygame.quit()
                sys.exit()
            elif t == pygame.FINGERDOWN:
                touch.seen_finger = True
                touch.f.pop(-1, None)
                touch.down(e.finger_id, e.x * SW, e.y * SH, g)
            elif t == pygame.FINGERMOTION:
                touch.move(e.finger_id, e.x * SW, e.y * SH, e.dx * SW, e.dy * SH)
            elif t == pygame.FINGERUP:
                touch.up(e.finger_id)
            elif t == pygame.MOUSEBUTTONDOWN and not touch.seen_finger:
                touch.down(-1, e.pos[0] * SW / DW, e.pos[1] * SH / DH, g)
            elif t == pygame.MOUSEMOTION and not touch.seen_finger and e.buttons[0]:
                touch.move(-1, e.pos[0] * SW / DW, e.pos[1] * SH / DH, e.rel[0] * SW / DW, e.rel[1] * SH / DH)
            elif t == pygame.MOUSEBUTTONUP and not touch.seen_finger:
                touch.up(-1)
            elif t == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    g.state = {"play": "pause", "pause": "play"}.get(g.state, g.state)
                elif e.key == pygame.K_RETURN:
                    g.start("normal") if g.state == "menu" else g.tap()
        if g.state != "play":
            touch.clear()
        else:
            g.update(dt)
        if g.state == "menu":
            char_screen(pygame.time.get_ticks(), g)
        elif g.state == "inv":
            inv_screen(g)
        elif g.state == "shop":
            shop_screen(g)
        else:
            g.render()
            if g.state == "pause":
                g.overlay("PAUSADO", ["Toque na tela para voltar"])
            elif g.state == "dead":
                g.overlay("VOCE MORREU", ["Onda %d  Abates %d  Pontos %d  Moedas +%d" % (g.wave, g.kills, g.score, g.run_coins),
                                          "Toque para jogar de novo"])
            if g.state in ("pause", "dead"):
                menu_btn()
        pygame.transform.scale(screen, (DW, DH), display)
        pygame.display.flip()


if __name__ == "__main__":
    main()
