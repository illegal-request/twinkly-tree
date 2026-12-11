"""Custom light patterns for the Twinkly tree.

Treats every Twinkly controller listed in layouts.json as one 3D canvas
(their camera maps share a coordinate space: y is height 0..1, x/z around
the trunk -1..1) and streams frames live.

Usage:
    python tree.py list
    python tree.py <effect> [--seconds 60] [--fps 25] [--brightness 100]
    python tree.py show [--seconds 30]      # cycle through every effect
    python tree.py restore                  # hand control back to the app's effect
"""
import argparse
import bisect
import colorsys
import json
import math
import os
import random
import sys
import time
import uuid

from twinkly import Twinkly

HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- helpers
class Pixel:
    __slots__ = ("x", "y", "z", "angle", "radius", "i")

    def __init__(self, i, x, y, z):
        self.i, self.x, self.y, self.z = i, x, y, z
        self.angle = math.atan2(z, x)            # -pi..pi around the trunk
        self.radius = math.hypot(x, z)


def hsv(h, s=1.0, v=1.0):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, max(0.0, min(1.0, v)))
    return (r * 255, g * 255, b * 255)


def mix(a, b, t):
    return tuple(a[k] + (b[k] - a[k]) * t for k in range(3))


def scale(c, v):
    return (c[0] * v, c[1] * v, c[2] * v)


WARM = (255, 140, 40)
RED = (255, 0, 0)
GREEN = (0, 255, 20)
GOLD = (255, 150, 0)
WHITE = (255, 255, 255)
ICE = (120, 180, 255)


# ---------------------------------------------------------------- effects
# Each effect is a class with frame(pixels, t, dt) -> list of RGB tuples.
EFFECTS = {}


def effect(cls):
    EFFECTS[cls.__name__.lower()] = cls
    return cls


# A colour wheel spaced by how colours look on these LEDs, not by hue maths.
# On the standard wheel red is a thin slice (any green turns it orange) and
# green/cyan/blue take most of it. Stops are evenly spaced and
# brightness-balanced; values from tuning the classic pattern by eye.
TREE_WHEEL = [
    (255, 0, 0),      # red
    (220, 22, 0),     # orange
    (170, 60, 0),     # yellow
    (12, 110, 0),     # green
    (0, 110, 70),     # teal
    (0, 20, 255),     # blue
    (90, 0, 255),     # violet
    (200, 0, 170),    # magenta
    (255, 0, 60),     # pink
]


class Wobble:
    """Smooth random signal in about -1..1 that changes `speed` times a second."""

    def __init__(self, rng, speed):
        self.rng, self.speed = rng, speed
        self.a, self.b, self.f = 0.0, rng.uniform(-1, 1), 0.0

    def step(self, dt):
        self.f += dt * self.speed
        while self.f >= 1:
            self.f -= 1
            self.a, self.b = self.b, self.rng.uniform(-1, 1)
        s = self.f * self.f * (3 - 2 * self.f)    # smoothstep between targets
        return self.a + (self.b - self.a) * s



# Flame is kept only as a helper: blaze borrows its colour ramp.
class Flame:
    """The whole tree as one giant candle flame, seen from the front: a
    swaying teardrop with a hot yellow-white core, orange and red edges."""
    FRONT = math.radians(125)   # side facing the room (same as the storm)
    TOP = 0.93                  # flame tip height (it stretches/shrinks around this)
    WIDTH = 0.62                # half-width of the flame at its widest
    # colour by heat 0 (edge) .. 1 (core); little green, or yellows go green/orange
    RAMP = [
        (0.00, (40, 2, 0)),     # dull ember red at the very edge
        (0.25, (190, 18, 0)),   # red-orange
        (0.50, (255, 50, 0)),   # orange
        (0.75, (255, 95, 5)),   # yellow
        (1.00, (255, 150, 45)), # warm yellow-white core
    ]
    BASE_BLUE = (10, 20, 120)   # hint of blue at the very bottom of the flame

    def __init__(self):
        rng = random.Random()
        self.sway = Wobble(rng, 0.7)        # slow side-to-side lean
        self.tip = Wobble(rng, 2.5)         # tip stretching and shrinking
        self.flick = Wobble(rng, 9.0)       # fast brightness flicker
        self.t = 0.0

    def heat_colour(self, h):
        h = max(0.0, min(1.0, h))
        for (h0, c0), (h1, c1) in zip(self.RAMP, self.RAMP[1:]):
            if h <= h1:
                return mix(c0, c1, (h - h0) / (h1 - h0))
        return self.RAMP[-1][1]

    def frame(self, px, t, dt):
        sway = self.sway.step(dt) * 0.22
        top = self.TOP + self.tip.step(dt) * 0.07
        bright = 0.88 + 0.12 * self.flick.step(dt)
        fx, fz = math.cos(self.FRONT), math.sin(self.FRONT)
        out = []
        for p in px:
            u = -p.x * fz + p.z * fx            # left-right as seen from the room
            s = p.y / top                       # 0 at flame base, 1 at tip
            if s >= 1.0 or s <= 0.0:
                out.append((0, 0, 0))
                continue
            # teardrop: rounded base, widest low down, pointed tip; ripples lick upward
            w = self.WIDTH * 3.28 * s ** 0.6 * (1 - s) ** 1.3   # peaks ~1/3 up
            w *= 1 + 0.12 * math.sin(s * 14 - t * 7) + 0.06 * math.sin(s * 23 - t * 11)
            centre = sway * s ** 1.6            # bends more toward the tip
            q = abs(u - centre) / max(w, 1e-6)  # 0 on the axis, 1 at the edge
            if q >= 1.0:
                out.append((0, 0, 0))
                continue
            core = math.exp(-((s - 0.30) / 0.25) ** 2)   # hottest low in the middle
            heat = (1 - q ** 3) * (0.35 + 0.75 * core) * (1.1 - 0.45 * s)
            c = self.heat_colour(heat)
            edge = min(1.0, (1 - q) / 0.25)     # soft edge
            if s < 0.16:                        # blue at the base
                c = mix(c, self.BASE_BLUE, (1 - s / 0.16) * 0.85)
            out.append(scale(c, edge * bright))
        return out

@effect
class Aurora:
    """Northern lights: folding curtains wrap round the tree, with a bright green lower
    edge, teal above it and violet at the top. Rays shimmer along them and the curtains
    slowly breathe. A few faint stars show in the dark sky between them."""
    GREEN = (10, 120, 15)       # lower edge (LED green is strong: kept modest)
    TEAL = (0, 110, 95)
    VIOLET = (90, 0, 255)
    STAR = (40, 40, 60)
    STARS = 0.05                # fraction of bulbs that are stars
    # (base height, fold count, speed, phase, strength)
    CURTAINS = [(0.18, 2, 0.20, 0.0, 1.0), (0.50, 3, -0.14, 2.1, 0.85)]

    def __init__(self):
        rng = random.Random()
        self.breath = [Wobble(rng, 0.12) for _ in self.CURTAINS]
        self.stars = None
        self.rng = rng

    def colour(self, d):
        """Colour by distance above the curtain's lower edge."""
        if d < 0.08:
            return self.GREEN
        if d < 0.22:
            return mix(self.GREEN, self.TEAL, (d - 0.08) / 0.14)
        return mix(self.TEAL, self.VIOLET, min(1.0, (d - 0.22) / 0.2))

    def frame(self, px, t, dt):
        if self.stars is None:
            self.stars = {p.i: self.rng.uniform(0, 6.28) for p in px
                          if self.rng.random() < self.STARS}
        breath = [0.65 + 0.35 * b.step(dt) for b in self.breath]
        out = []
        for p in px:
            a, y = p.angle, p.y
            col, best = [0.0, 0.0, 0.0], 0.0
            for (base, folds, speed, ph, k), br in zip(self.CURTAINS, breath):
                edge = (base + 0.10 * math.sin(folds * a + speed * t + ph)
                        + 0.05 * math.sin((folds + 3) * a - 1.7 * speed * t + ph))
                d = y - edge
                if d < 0:
                    v = math.exp(-(d / 0.035) ** 2)          # crisp lower edge
                else:
                    v = math.exp(-d / 0.22)                  # rays fading upward
                # vertical rays that drift and flicker along the curtain
                ray = 0.55 + 0.45 * math.sin(11 * a + 2.5 * math.sin(0.35 * t + 3 * a + ph) - 0.8 * t)
                # brightness pulses travelling sideways along the curtain
                wave = 0.7 + 0.3 * math.sin(2 * a - 0.9 * t + ph)
                v *= ray * wave * br * k
                if v > 0.01:
                    c = self.colour(max(0.0, d))
                    col = [col[j] + c[j] * v for j in range(3)]
                    best = max(best, v)
            if best < 0.15 and p.i in self.stars:            # stars in the dark gaps
                tw = 0.6 + 0.4 * math.sin(t * 0.8 + self.stars[p.i])
                s = scale(self.STAR, tw * (1 - best / 0.15))
                col = [col[j] + s[j] for j in range(3)]
            out.append(tuple(min(255, int(v)) for v in col))
        return out


@effect
class GoldSnow:
    """Raining white, black and gold snow: the tree is split into thin columns around
    the trunk, and each column carries a stream of flakes falling at its own speed.
    Every bulb shows whichever flake is passing it: white, gold, or black (off)."""
    WHITE = (210, 190, 150)     # soft white (pure white shows the pinkish bulbs)
    GOLD = (180, 55, 0)         # same gold as the river painting
    BLACK = (0, 0, 0)
    MIX = [(WHITE, 0.4), (GOLD, 0.35), (BLACK, 0.25)]
    COLUMNS = 28                # streams around the tree
    FLAKE = 0.07                # flake height (fraction of the tree)
    SPEED = (0.10, 0.22)        # fall speed range, tree heights per second

    def __init__(self):
        rng = random.Random()
        self.seed = rng.randrange(1 << 30)
        self.speed = [rng.uniform(*self.SPEED) for _ in range(self.COLUMNS)]
        self.offset = [rng.uniform(0, 1) for _ in range(self.COLUMNS)]

    def flake(self, col, n):
        r = random.Random(self.seed * 7919 + col * 104729 + n).random()
        for c, w in self.MIX:
            if r < w:
                return c
            r -= w
        return self.BLACK

    def frame(self, px, t, dt):
        out = []
        for p in px:
            col = int((p.angle % (2 * math.pi)) / (2 * math.pi) * self.COLUMNS) % self.COLUMNS
            pos = (p.y + self.speed[col] * t + self.offset[col]) / self.FLAKE
            n = int(math.floor(pos))
            f = pos - n
            c = self.flake(col, n)
            # soft leading/trailing edge so flakes glide rather than jump
            if f < 0.2:
                c = mix(self.flake(col, n - 1), c, f / 0.2)
            out.append(c)
        return out


@effect
class Blaze:
    """The whole tree on fire: flames all the way round, hottest at the bottom,
    tongues licking upward and flickering, with sparks shooting out of the top."""
    RAMP = Flame.RAMP           # ember red -> orange -> yellow-white
    SPARK = (255, 130, 30)
    SPARKS_PER_SEC = 6

    def __init__(self):
        self.rng = random.Random()
        self.phase = None
        self.sparks = []        # [angle, y, speed, life]

    def heat_colour(self, h):
        return Flame.heat_colour(self, h)

    def frame(self, px, t, dt):
        rng = self.rng
        if self.phase is None:
            self.phase = [(rng.uniform(0, 6.3), rng.uniform(9, 15)) for _ in px]
        # new sparks rise from the flames, mostly from the upper half
        n = self.SPARKS_PER_SEC * dt
        while rng.random() < n:
            n -= 1
            self.sparks.append([rng.uniform(0, 2 * math.pi), rng.uniform(0.35, 0.8),
                                rng.uniform(0.35, 0.7), 0.0])
        for s in self.sparks:
            s[1] += s[2] * dt
            s[3] += dt
            s[0] += 0.4 * dt * math.sin(s[3] * 5)        # little zigzag
        self.sparks = [s for s in self.sparks if s[1] < 1.05 and s[3] < 1.6]
        out = []
        for p, (ph, fq) in zip(px, self.phase):
            a, y = p.angle, p.y
            u = y - 0.55 * t                             # turbulence rising up the tree
            tongue = (math.sin(3 * a + 6 * u + 1.5 * math.sin(2 * a - 4 * u))
                      + 0.6 * math.sin(5 * a - 9 * u + 2.0)
                      + 0.4 * math.sin(8 * a + 13 * u)) / 2.0
            heat = 1.15 - 0.95 * y + 0.40 * tongue + 0.07 * math.sin(fq * t + ph)
            if heat < 0.25:
                c = scale(self.RAMP[0][1], max(0.0, heat / 0.25) * 0.6)   # dying embers
            else:
                c = self.heat_colour((heat - 0.25) / 0.95)
            for sa, sy, _, life in self.sparks:
                da = (a - sa + math.pi) % (2 * math.pi) - math.pi
                if abs(sy - y) < 0.05 and abs(da) * max(p.radius, 0.2) < 0.10:
                    c = mix(c, self.SPARK, max(0.0, 1 - life / 1.6))
                    break
            out.append(c)
        return out


@effect
class Tornado:
    """A purple and green tornado, seen from the room: a funnel thin at the floor and
    wide at the top that sways and snakes, with spiral bands whirling round it and
    debris flung round the outside."""
    FRONT = math.radians(125)   # side facing the room
    PURPLE = (90, 0, 255)
    GREEN = (12, 120, 0)        # LED green is strong: kept down
    SPIN = 3.2                  # radians per second the bands whirl
    DEBRIS = 10

    def __init__(self):
        rng = random.Random()
        self.rng = rng
        self.sway = Wobble(rng, 0.35)
        self.snake = Wobble(rng, 0.6)
        # debris: [angle, height, orbit speed, phase]
        self.debris = [[rng.uniform(0, 6.3), rng.uniform(0.05, 0.9),
                        rng.uniform(2.5, 4.5), rng.uniform(0, 6.3)] for _ in range(self.DEBRIS)]

    def frame(self, px, t, dt):
        sway = self.sway.step(dt) * 0.25           # whole funnel drifting side to side
        snake = self.snake.step(dt) * 0.18         # bend in the middle
        for d in self.debris:
            d[0] += d[2] * dt
            d[1] += 0.12 * dt
            if d[1] > 0.95:
                d[1] = 0.05
        fx, fz = math.cos(self.FRONT), math.sin(self.FRONT)
        out = []
        for p in px:
            a, y = p.angle, p.y
            u = -p.x * fz + p.z * fx               # left-right as seen from the room
            centre = sway * (1 - y) + snake * math.sin(math.pi * y) \
                + 0.04 * math.sin(7 * y - 3 * t)
            w = 0.07 + 0.75 * y ** 1.4             # funnel half-width
            q = abs(u - centre) / w                # 0 at the core, 1 at the wall
            c = (0, 0, 0)
            if q < 1.15:
                band = math.sin(3 * (a - self.SPIN * t) + 14 * y)   # whirling spiral bands
                c = mix(self.PURPLE, self.GREEN, 0.5 + 0.5 * band)
                level = 0.35 + 0.65 * min(1.0, q / 0.9) ** 2       # brightest at the walls
                level *= 0.6 + 0.4 * abs(band)                    # dark seams between bands
                if q > 1.0:
                    level *= (1.15 - q) / 0.15                    # soft outer edge
                c = scale(c, level)
            for da0, dy, _, ph in self.debris:                    # flung debris
                da = (a - da0 + math.pi) % (2 * math.pi) - math.pi
                if abs(dy - y) < 0.04 and abs(da) < 0.25:
                    c = self.GREEN if math.sin(ph) > 0 else self.PURPLE
                    break
            out.append(c)
        return out


@effect
class Rings:
    """Multicolour rings sliding down the tree from top to bottom, each a different
    colour from the tree wheel, with a thin dark gap between them."""
    WIDTH = 0.06                # ring thickness (fraction of tree height)
    GAP = 0.30                  # share of each ring that is dark
    SPEED = 0.12                # tree heights per second
    STARTS = 3                  # rings climbed per turn round the tree (0 = flat rings)
    BACK = math.radians(125 + 180)   # colour seam hidden at the back of the tree

    def frame(self, px, t, dt):
        stops = TREE_WHEEL
        twist = self.STARTS * self.WIDTH
        out = []
        for p in px:
            turn = ((p.angle - self.BACK) % (2 * math.pi)) / (2 * math.pi)   # 0..1 from the back
            pos = (p.y + twist * turn + self.SPEED * t) / self.WIDTH
            n = math.floor(pos)
            f = pos - n
            c = stops[(n * 4) % len(stops)]      # jump 4 stops so neighbours differ a lot
            if f < self.GAP:
                c = (0, 0, 0)
            else:                                # soft edges on the coloured part
                e = min(f - self.GAP, 1 - f) / 0.08
                c = scale(c, min(1.0, e))
            out.append(c)
        return out


@effect
class GoldFlakes:
    """A black tree with single gold lights drifting down it like snowflakes:
    each flake lights the one bulb nearest to it as it falls and sways."""
    BACKGROUND = (0, 0, 0)
    bg_map = None               # optional per-bulb background, overrides BACKGROUND
    DARK_SEPARATE = False       # True: flakes of kinds after the first aren't drawn here
    FADE = 0.12                # seconds for a bulb to ease in/out as a flake passes
    # (colour, how many, fall speed range in tree heights per second); later kinds
    # are drawn under earlier ones when two flakes share a bulb
    KINDS = [
        ((180, 55, 0), 100, (0.12, 0.26)),   # bright gold, fast
        ((24, 2, 0), 60, (0.04, 0.09)),      # very dim orange, slow (no green or it reads yellow)
    ]

    def __init__(self):
        self.rng = random.Random()
        self.flakes = [self.new_flake(kind, self.rng.uniform(0, 1.05))
                       for kind, k in enumerate(self.KINDS) for _ in range(k[1])]

    def new_flake(self, kind, y=1.05):
        r = self.rng
        # angle, height, fall speed, sway size, sway rate, sway phase, kind, own colour
        # (a kind whose colour is None gives each flake a random colour from the wheel)
        own = r.choice(TREE_WHEEL) if self.KINDS[kind][0] is None else None
        return [r.uniform(0, 2 * math.pi), y, r.uniform(*self.KINDS[kind][2]),
                r.uniform(0.05, 0.2), r.uniform(0.5, 1.2), r.uniform(0, 6.3), kind, own]

    def flake_colour(self, f):
        return f[7] or self.KINDS[f[6]][0]

    def floor(self, f, a):
        """Height at which a flake stops falling (just below the tree by default)."""
        return -0.02

    def landed(self, f, a):
        """Called when a flake reaches the floor."""

    def frame(self, px, t, dt):
        lit = {}
        for k, f in enumerate(self.flakes):
            f[1] -= f[2] * dt
            a = f[0] + f[3] * math.sin(f[4] * t + f[5])     # gentle side-to-side sway
            if f[1] < self.floor(f, a):
                self.landed(f, a)
                self.flakes[k] = f = self.new_flake(f[6])
                a = f[0] + f[3] * math.sin(f[4] * t + f[5])
            if not hasattr(self, "bins"):                   # bulbs grouped by height
                self.bins = {}
                for p in px:
                    self.bins.setdefault(int(p.y * 20), []).append(p)
            b = int(f[1] * 20)
            near = self.bins.get(b - 1, []) + self.bins.get(b, []) + self.bins.get(b + 1, [])
            best, bd = None, 1e9
            for p in near:
                da = (p.angle - a + math.pi) % (2 * math.pi) - math.pi
                d = (da * max(p.radius, 0.3)) ** 2 + (p.y - f[1]) ** 2
                if d < bd:
                    best, bd = p.i, d
            if bd < 0.08 ** 2:                              # only when a bulb is close
                if best not in lit or f[6] < lit[best][6]:  # lower kind wins (on top)
                    lit[best] = f
        self.lit = lit
        out = []
        for p in px:
            f = lit.get(p.i)
            if f is not None and f[6] != 0 and self.DARK_SEPARATE:
                f = None                                    # subclass darkens these itself
            if f is None:
                out.append(self.bg_map[p.i] if self.bg_map else self.BACKGROUND)
                continue
            kind = self.KINDS[f[6]]
            c = self.flake_colour(f)
            if len(kind) > 3 and kind[3]:                   # twinkling kind
                c = scale(c, 0.35 + 0.65 * (0.5 + 0.5 * math.sin(kind[3] * t + f[5] * 3)) ** 2)
            out.append(c)
        # quick fades: each bulb eases toward its new colour instead of snapping
        if self.FADE > 0:
            prev = getattr(self, "shown", None) or out
            k = 1 - math.exp(-dt / self.FADE)
            out = [mix(a, b, k) for a, b in zip(prev, out)]
            self.shown = out
        return out


@effect
class MultiColorSnow(GoldFlakes):
    """Multicolour and white taking turns: on a white tree, twinkling multicolour
    flakes fall and pile up from the bottom, each bulb taking the colour of the flake
    that buried it, until the whole tree is multicolour; then white flakes fall and
    pile up until it is white again, and so on."""
    # (falling flake colour, settled pile colour) for each side of the cycle;
    # None = each flake a random wheel colour, and it settles as its own colour
    WHITE = ((210, 190, 150), (190, 175, 135))
    MULTI = (None, None)
    KINDS = [
        (None, 60, (0.18, 0.34), 9.0),              # piling flakes, twinkling (rate rad/s)
        ((0, 0, 0), 0, (0.06, 0.13)),               # black: fall through, never pile (off)
    ]
    COLUMNS = 36               # pile resolution around the tree (10 degree slices)
    DEPOSIT = 0.012             # height one flake adds where it lands (half to neighbours);
                                # a bulb row is ~0.045 apart, so it takes several flakes.
                                # Fills the tree in about 2 minutes.
    FULL = 1.03                 # every slice this high = tree covered: swap colours
    PALE = 0.7                  # how close to white a colour is at its palest
    SATURATE = 1.5              # seconds a buried bulb takes pale -> full (or back);
                                # its slice can't pile higher until it has finished
    WHITEN = 0.4                # seconds from pale to white when the white buries it

    def __init__(self):
        self.KINDS = [list(k) for k in type(self).KINDS]   # own copy: colour changes
        self.KINDS[0][0] = self.MULTI[0]
        super().__init__()
        self.pile = [0.0] * self.COLUMNS
        self.layers = [([], []) for _ in range(self.COLUMNS)]   # per slice: (tops, colours)
        self.BACKGROUND = self.WHITE[1]
        self.base, self.falling = self.WHITE, self.MULTI
        self.covered = {}                   # bulb -> time the pile buried it
        self.busy_until = [0.0] * self.COLUMNS
        self.now = 0.0

    def swap(self, px):
        """The pile now covers the tree: it becomes the background, and the other
        side starts falling. Flakes already in the air change colour with it."""
        self.bg_map = [self.pile_colour(p) for p in px]
        self.base, self.falling = self.falling, self.base
        self.covered, self.busy_until = {}, [0.0] * self.COLUMNS
        self.KINDS[0][0] = self.falling[0]
        for f in self.flakes:
            if f[6] == 0:
                f[7] = self.rng.choice(TREE_WHEEL) if self.falling[0] is None else None
        self.pile = [0.0] * self.COLUMNS
        self.layers = [([], []) for _ in range(self.COLUMNS)]
        self.shown = None                               # no fade from the old colours

    def pile_colour(self, p):
        """Colour of the settled layer at this bulb's height in its slice."""
        tops, cols = self.layers[self.column(p.angle)]
        if not tops:
            return self.falling[1] or (0, 0, 0)
        return cols[min(bisect.bisect_left(tops, p.y), len(tops) - 1)]

    def column(self, a):
        return int((a % (2 * math.pi)) / (2 * math.pi) * self.COLUMNS) % self.COLUMNS

    def pile_at(self, a):
        """Pile height at angle a, smoothly interpolated between slices."""
        x = (a % (2 * math.pi)) / (2 * math.pi) * self.COLUMNS - 0.5
        i = math.floor(x)
        f = x - i
        return self.pile[i % self.COLUMNS] * (1 - f) + self.pile[(i + 1) % self.COLUMNS] * f

    def floor(self, f, a):
        if f[6] != 0:
            return -0.02                                # black flakes fall through
        return self.pile_at(a)

    def landed(self, f, a):
        if f[6] != 0:
            return
        c = self.column(a)
        colour = self.falling[1] or f[7]                # settled white, or the flake's own
        for off, share in ((0, 1.0), (-1, 0.5), (1, 0.5)):
            j = (c + off) % self.COLUMNS
            if self.now < self.busy_until[j]:
                continue            # a bulb in this slice is still changing: it melts in
            top = self.FULL + 0.05
            if self.pile[j] < top:
                self.pile[j] = min(top, self.pile[j] + self.DEPOSIT * share)
                self.layers[j][0].append(self.pile[j])
                self.layers[j][1].append(colour)

    def strength(self, c, s):
        """Colour c from pale (s=0, mostly white) to full strength (s=1)."""
        s = max(0.0, min(1.0, s))
        return mix(mix(c, self.WHITE[1], self.PALE), c, s)

    def window(self):
        """How long a newly buried bulb takes to finish changing."""
        return self.SATURATE + (0 if self.falling is self.MULTI else self.WHITEN)

    def frame(self, px, t, dt):
        self.now = t
        if min(self.pile) >= self.FULL and t >= max(self.busy_until):
            self.swap(px)                               # covered and settled: swap sides
        multi = self.falling is self.MULTI
        out = super().frame(px, t, dt)
        for p in px:
            if p.i not in self.covered:
                if self.pile_at(p.angle) <= p.y:
                    continue
                # newly buried: its slice can't pile higher until it has finished
                self.covered[p.i] = t
                j = self.column(p.angle)
                self.busy_until[j] = max(self.busy_until[j], t + self.window())
            age = t - self.covered[p.i]
            if multi:                                   # pale -> full colour
                c = self.strength(self.pile_colour(p), age / self.SATURATE)
            else:                                       # full -> pale, then white
                base = self.bg_map[p.i]
                if age < self.SATURATE:
                    c = self.strength(base, 1 - age / self.SATURATE)
                else:
                    c = mix(self.strength(base, 0), self.WHITE[1],
                            min(1.0, (age - self.SATURATE) / self.WHITEN))
            out[p.i] = c
        # black flakes darken the white parts of the tree (never the coloured parts),
        # with quick fades
        if self.KINDS[1][1]:
            if not hasattr(self, "dark"):
                self.dark = [0.0] * len(px)
            k = 1 - math.exp(-dt / self.FADE)
            for p in px:
                f = self.lit.get(p.i)
                # coloured: buried while colour falls, or not yet buried while white falls
                coloured = (p.i in self.covered) == multi
                target = 1.0 if f is not None and f[6] != 0 and not coloured else 0.0
                self.dark[p.i] += (target - self.dark[p.i]) * k
                if self.dark[p.i] > 0.01:
                    out[p.i] = scale(out[p.i], 1 - self.dark[p.i])
        return out


@effect
class GoldenSnow(MultiColorSnow):
    """Multi color snow in gold: twinkling gold flakes pile up on a white tree, each
    buried bulb going pale gold -> full gold before the pile climbs past it; then
    white piles back over the gold the same way, and it cycles."""
    MULTI = ((110, 30, 0), (110, 30, 0))      # the coloured side: copper (no blue, or it goes pink)
    DARK_SEPARATE = True
    KINDS = [
        (None, 60, (0.18, 0.34), 9.0),          # piling flakes, twinkling (colour set later)
        ((0, 0, 0), 70, (0.06, 0.13)),          # black flakes raining through everything
    ]


# ---------------------------------------------------------------- runner
def load_tree():
    with open(os.path.join(HERE, "layouts.json")) as f:
        layouts = json.load(f)
    devices, pixels = [], []
    for ip, spec in layouts.items():
        dev = Twinkly(ip)
        start = len(pixels)
        for x, y, z in spec["coords"]:
            pixels.append(Pixel(len(pixels), x, y, z))
        devices.append((dev, start, start + len(spec["coords"])))
    return devices, pixels


def run(devices, pixels, names, seconds, fps):
    for dev, _, _ in devices:
        dev.start_rt()
    period = 1.0 / fps
    next_check = time.perf_counter() + 3
    try:
        for name in names:
            fx = EFFECTS[name]()
            print(f"> {name}: {fx.__doc__}")
            t0 = last = time.perf_counter()
            while True:
                now = time.perf_counter()
                t = now - t0
                if seconds and t >= seconds:
                    break
                colors = fx.frame(pixels, t, now - last)
                last = now
                for dev, a, b in devices:
                    dev.send_frame(colors[a:b])
                if now >= next_check:
                    next_check = now + 3
                    for dev, _, _ in devices:
                        try:
                            dev.keep_rt()
                        except OSError as e:
                            print(f"  ({dev.host} check failed: {e})")
                time.sleep(max(0.0, period - (time.perf_counter() - now)))
    except KeyboardInterrupt:
        pass
    finally:
        restore(devices)


def hold_static(devices, frame, seconds):
    """Stream one fixed frame for `seconds`, surviving Wi-Fi hiccups."""
    for dev, _, _ in devices:
        dev.start_rt()
    end = time.time() + seconds
    next_check = time.time() + 3
    try:
        while time.time() < end:
            for dev, s, e in devices:
                try:
                    dev.send_frame(frame[s:e])
                except OSError:
                    pass
            if time.time() >= next_check:
                next_check = time.time() + 3
                for dev, _, _ in devices:
                    try:
                        dev.keep_rt()
                    except OSError as e:
                        print(f"  ({dev.host} check failed: {e})")
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        restore(devices)


def save(devices, pixels, name, label, seconds, fps):
    """Render an effect and store it on every controller as a saved effect."""
    if len(label) > 15:
        sys.exit(f"'{label}' is {len(label)} characters; the controller allows at most 15.")
    fx = EFFECTS[name]()
    if hasattr(fx, "loop_frames") and seconds:
        frames = fx.loop_frames(pixels, seconds, fps)   # seamless loop
    else:
        count = max(1, int(seconds * fps))
        frames = [fx.frame(pixels, i / fps, 1 / fps) for i in range(count)]
    count = len(frames)
    for dev, _, _ in devices:
        free = dev.get("movies").get("available_frames", 0)
        if count > free:
            sys.exit(f"{dev.host} has room for {free} frames; this needs {count}. "
                     "Use fewer --seconds or a lower --fps.")
    uid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"twinkly-tree/{label}")).upper()
    for dev, a, b in devices:
        for m in dev.movies():
            if m["name"] == label:
                sys.exit(f"{dev.host} already has an effect named '{label}'")
        _, movie_id = dev.upload_movie(label, uid, [f[a:b] for f in frames],
                                       int(fps))
        print(f"{dev.host}: saved '{label}' ({count} frame(s)) as effect #{movie_id}, now playing")


def restore(devices):
    for dev, _, _ in devices:
        try:
            dev.set_mode("movie")
        except Exception as e:  # noqa: BLE001
            print(f"could not restore {dev.host}: {e}")
    print("Handed control back to the tree's saved effect.")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("effect", help="effect name, 'show', 'list', 'save' or 'restore'")
    ap.add_argument("target", nargs="?", help="for 'save': the effect to save")
    ap.add_argument("--name", help="for 'save': name shown for the saved effect")
    ap.add_argument("--seconds", type=float, default=0, help="0 = run until Ctrl+C")
    ap.add_argument("--fps", type=float, default=25)
    ap.add_argument("--brightness", type=int, default=None, help="0-100")
    args = ap.parse_args()

    if args.effect == "list":
        for k, v in EFFECTS.items():
            print(f"  {k:<11} {v.__doc__}")
        return
    devices, pixels = load_tree()
    if args.effect == "restore":
        restore(devices)
        return
    if args.brightness is not None:
        for dev, _, _ in devices:
            dev.set_brightness(args.brightness)
    if args.effect == "save":
        if not args.name or args.target not in EFFECTS:
            sys.exit("usage: python tree.py save <effect> --name \"Label\" [--seconds S]")
        save(devices, pixels, args.target, args.name, args.seconds, args.fps)
        return
    if args.effect == "show":
        names = list(EFFECTS)
        run(devices, pixels, names, args.seconds or 30, args.fps)
    elif args.effect in EFFECTS:
        run(devices, pixels, [args.effect], args.seconds, args.fps)
    else:
        sys.exit(f"unknown effect '{args.effect}'. Try: python tree.py list")


if __name__ == "__main__":
    main()
