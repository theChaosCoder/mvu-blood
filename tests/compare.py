"""Compares the port with the original plugin, frame by frame and property by property.

Integer formats must match bit for bit; float results may differ by --tol (relative). Float SATD adds its coefficients
in another order than the original, so there a few blocks may even settle on another vector.
Usage: compare.py --plugin build/mvub.so [--only super,analyse] [--fmt YUV420P8,...]

With --digest DIR it runs the port alone, also on the super and vector clips that the others get, and writes a checksum
for each case, one file per format. The files must be the same on every system; the original's results depend on processor
and compiler.
"""
import argparse, gc, hashlib, itertools, os, platform, sys, time
import numpy as np
import vapoursynth as vs

core = vs.core
FORMATS = ["GRAY8", "YUV420P8", "YUV422P8", "YUV440P8", "YUV444P8", "YUV420P10", "YUV444P16", "GRAY16", "YUV420PS", "YUV444PS"]


def drawn(fmt, w, h, n, draw):
    """Frames whose planes `draw(frame, plane, height, width)` makes, for 8-bit samples."""
    f = core.get_video_format(getattr(vs, fmt))
    blank = core.std.BlankClip(width=w, height=h, format=f.id, length=1, keep=True)
    peak = (1 << f.bits_per_sample) - 1
    dtype = {1: np.uint8, 2: np.uint16, 4: np.float32}[f.bytes_per_sample]
    clips = []
    for i in range(n):
        frame = blank.get_frame(0).copy()
        for p in range(f.num_planes):
            a = np.asarray(frame[p])
            img = np.clip(draw(i, p, *a.shape), 0, 255)
            if f.sample_type == vs.FLOAT:
                img = img / 255 - (0.5 if p else 0)
            else:
                img = np.rint(img * (peak / 255))
            np.copyto(a, img.astype(dtype))
        clips.append(core.std.ModifyFrame(blank, blank, lambda n, f, fr=frame: fr))
    return keep(core.std.Splice(clips))


def source(fmt, w, h, n, seed=3, noise=2):
    """A textured background and a foreground object, moving differently, with some noise."""
    f = core.get_video_format(getattr(vs, fmt))
    rng = np.random.default_rng(seed)
    tex = []
    for p in range(f.num_planes):
        img = np.zeros((h + 8 * n + 64, w + 12 * n + 64), np.float32)
        for step, amp in ((32, 45), (8, 30), (2, 14)):
            g = rng.standard_normal((img.shape[0] // step + 2, img.shape[1] // step + 2)).astype(np.float32)
            img += amp * np.kron(g, np.ones((step, step), np.float32))[:img.shape[0], :img.shape[1]]
        tex.append(img)
    def draw(i, p, ph, pw):
        sx, sy = (f.subsampling_w, f.subsampling_h) if p else (0, 0)
        img = tex[p][(4 * i) >> sy:, (7 * i) >> sx:][:ph, :pw].copy()
        y, x = (20 + 3 * i) >> sy, (30 + 11 * i) >> sx
        img[y:y + ph // 3, x:x + pw // 4] = tex[p][-(ph // 3):, -(pw // 4):][:max(0, ph - y), :max(0, pw - x)][:ph // 3, :pw // 4]
        return img + rng.standard_normal(img.shape, np.float32) * noise + 128
    return drawn(fmt, w, h, n, draw)


def drifting(fmt, w, h, n, dx, dy):
    """Waves that move by `dx` and `dy` pixels from frame to frame. Parts of a pixel make whole ones match badly."""
    f = core.get_video_format(getattr(vs, fmt))
    rng = np.random.default_rng(6)
    waves = [[(rng.uniform(-0.7, 0.7), rng.uniform(-0.7, 0.7), rng.uniform(0, 6)) for _ in range(12)] for _ in range(f.num_planes)]
    def draw(i, p, ph, pw):
        sx, sy = (1 << f.subsampling_w, 1 << f.subsampling_h) if p else (1, 1)
        y, x = np.mgrid[:ph, :pw]
        return sum(12 * np.cos(a * (x + dx * i / sx) + b * (y + dy * i / sy) + c) for a, b, c in waves[p]).astype(np.float32) + 128
    return drawn(fmt, w, h, n, draw)


def tiled(fmt, w, h, n):
    """Small tiles of a few values, others in each plane, that move: many vectors cost the same in luma, and some in all planes."""
    rng = np.random.default_rng(5)
    tiles = [rng.integers(0, 3, size).astype(np.float32) * 60 + 60 for size in ((4, 6), (3, 4), (2, 3))]
    return drawn(fmt, w, h, n, lambda i, p, ph, pw: np.tile(np.roll(tiles[p], (-i, -2 * i), (0, 1)), (ph // 2 + 1, pw // 2 + 1))[:ph, :pw])


def harsh(fmt, w, h, n):
    """Frames of the darkest and the brightest value in turn, some with a few blocks the other way round: the largest sums."""
    f = core.get_video_format(getattr(vs, fmt))
    peak = 1.0 if f.sample_type == vs.FLOAT else (1 << f.bits_per_sample) - 1
    low = [0.0 if p == 0 or f.sample_type != vs.FLOAT else -0.5 for p in range(f.num_planes)]
    ends = [low, [v + peak for v in low]]
    def frame(i):
        base = core.std.BlankClip(width=w, height=h, format=f.id, length=1, color=ends[i % 2], keep=True)
        spot = core.std.BlankClip(width=w // 32 * 16, height=h // 32 * 16, format=f.id, length=1, color=ends[1 - i % 2], keep=True)
        spot = spot.std.AddBorders(left=16, right=w - 16 - spot.width, top=16, bottom=h - 16 - spot.height, color=ends[i % 2])
        return spot if i % 3 == 2 else base
    return keep(core.std.Splice([frame(i) for i in range(n)]))


def wild(src):
    """A few samples no picture has among the others: infinities, NaNs, huge and tiny ones, or integers above their range."""
    bits = src.format.bits_per_sample
    if bits in (8, 16): return src
    values = np.array([np.inf, -np.inf, np.nan, 3e38, -2e36, 1e-44, -0.0], np.float32) if bits == 32 else np.array([65535, 1 << bits, 40000], np.uint16)
    def strew(n, f):
        g = f.copy()
        for p in range(f.format.num_planes):
            a = np.asarray(g[p])
            for i, v in enumerate(np.resize(values, 28)): a[(7 * i + 13 * n) % a.shape[0], (29 * i + 5 * n + p) % a.shape[1]] = v
        return g
    return keep(src.std.ModifyFrame(src, strew))


def uneven(fmt):
    """Grids whose overlaps are no powers of two, and odd ones where no plane is subsampled."""
    return ((8, 2), (16, 6), ([16, 8], [2, 4]), (32, [10, 14])) + (((8, 3), ([16, 8], [5, 3]), (32, [7, 1]), (4, 1)) if "444" in fmt or "GRAY" in fmt else ())


def keep(node):
    node.std.SetVideoCache(mode=1, fixedsize=1, maxsize=node.num_frames + 8, maxhistory=node.num_frames + 8)
    return node


def rename(node, a, b):
    """The same clip with the property prefix `a` replaced by `b`."""
    def move(n, f):
        g = f.copy()
        for k in list(g.props.keys()):
            if k.startswith(a):
                g.props[b + k[len(a):]] = g.props[k]
                del g.props[k]
        return g
    return node.std.ModifyFrame(node, move)


def emptied(vectors):
    """The same clip without its vectors. Not by std.RemoveFrameProps: that of VapourSynth R83 reads memory it has just freed."""
    def drop(n, f):
        g = f.copy()
        for k in ("MVUtensilsAnalysisVectors", "MVUtensilsAnalysisSAD", "MVUtensilsAnalysisField"):
            if k in g.props: del g.props[k]
        return g
    return vectors.std.ModifyFrame(vectors, drop)


def altered(clip, prefix="MVUtensilsAnalysis", **props):
    """The same clip with other analysis properties, or those of a super clip. A function gets the frame's properties, without their prefix;
    None takes one away."""
    def change(n, f):
        g = f.copy()
        old = {k[len(prefix):]: x for k, x in f.props.items() if k.startswith(prefix)}
        for k, x in props.items():
            if callable(x):
                if k not in old: continue
                x = x(old)
            if x is not None: g.props[prefix + k] = x
            elif k in old: del g.props[prefix + k]
        return g
    return keep(clip.std.ModifyFrame(clip, change))


def regridded(vectors, bx, by):
    """The same clip with vectors of length 0 for blocks of a size that divides the picture, whether `Analyse` has such blocks or not."""
    n = lambda p: (p["Width"] // bx) * (p["Height"] // by)
    return altered(vectors, BlkSizeX=bx, BlkSizeY=by, OverlapX=0, OverlapY=0, NBlkX=lambda p: p["Width"] // bx, NBlkY=lambda p: p["Height"] // by,
                   Vectors=lambda p: [0] * n(p), SAD=lambda p: [0] * n(p))


def fewer(vectors):
    """The same clip without the last three rows of blocks."""
    rows = {k: lambda p, k=k: p[k][:p["NBlkX"] * (p["NBlkY"] - 3)] for k in ("Vectors", "SAD")}
    return altered(vectors, **rows, NBlkY=lambda p: p["NBlkY"] - 3)


def strewn(vectors, seed=5):
    """The same clip with vectors anywhere between the farthest that lead a block to the edges of the padded plane."""
    rng = np.random.default_rng(seed)
    def move(n, f):
        p = {k[len("MVUtensilsAnalysis"):]: x for k, x in f.props.items() if k.startswith("MVUtensilsAnalysis")}
        if "Vectors" not in p: return f
        def axis(size, pad, blk, overlap, count):
            at = pad + (blk - overlap) * np.arange(count)
            return -at * p["Pel"], (size + 2 * pad - at - blk) * p["Pel"]
        x0, x1 = (np.tile(a, p["NBlkY"]) for a in axis(p["Width"], p["HPad"], p["BlkSizeX"], p["OverlapX"], p["NBlkX"]))
        y0, y1 = (np.repeat(a, p["NBlkX"]) for a in axis(p["Height"], p["VPad"], p["BlkSizeY"], p["OverlapY"], p["NBlkY"]))
        # Many right at an edge, some short, the others anywhere
        def pick(low, high):
            kind = rng.integers(0, 5, len(low))
            return np.select([kind == 0, kind == 1, kind == 2], [low, high - 1, np.clip(rng.integers(-9, 10, len(low)), low, high - 1)], rng.integers(low, high))
        g = f.copy()
        g.props["MVUtensilsAnalysisVectors"] = [int(x & 0xFFFFFFFF | y << 32) for x, y in zip(pick(x0, x1), pick(y0, y1))]
        return g
    return keep(vectors.std.ModifyFrame(vectors, move))


def any_bits(node, seed=6):
    """The same float clip with samples of any bit pattern."""
    rng = np.random.default_rng(seed)
    def fill(n, f):
        g = f.copy()
        for p in range(g.format.num_planes):
            a = np.asarray(g[p])
            np.copyto(a, np.frombuffer(rng.bytes(a.size * 4), np.float32).reshape(a.shape))
        return g
    return keep(node.std.ModifyFrame(node, fill))


def spoilt(node, y, x):
    """The same clip of 9 to 16 bits with the largest number there is at one place of each plane."""
    def fill(n, f):
        g = f.copy()
        for p in range(g.format.num_planes): np.asarray(g[p])[y, x] = 65535
        return g
    return keep(node.std.ModifyFrame(node, fill))


ARM = platform.machine().lower() in ("arm64", "aarch64")
# With AVX-512 the original adds up the SADs of floats in another order than without, finding 28, and on ARM it runs other code.
OTHER = ARM or np._core._multiarray_umath.__cpu_features__["AVX512F"]
# With libstdc++ the original raises to the power of `gamma` in doubles, elsewhere in floats: finding 34.
SINGLE = sys.platform != "linux"
# GCC, which builds the original on PyPI for Linux, makes one operation of a multiplication and an addition also where the source
# has them in two statements, Clang does not. It shows in the filters named here: finding 35.
FUSED = ("super", "degrain")


def fuses():
    """Whether the original comes from GCC. Clang leaves its name in the file."""
    if sys.platform != "linux": return False
    with open(core.mvu.plugin_path, "rb") as f: return b"clang version" not in f.read()


def rounded(fmt, satd):
    """Whether the last digits of the SADs may differ."""
    return fmt.endswith("S") and (OTHER or bool(satd))


def fused(fmt):
    """How far floats that a flow filter has mixed may lie apart: with AVX-512 and on ARM the original rounds at other places, finding 29."""
    return 1e-5 if OTHER and fmt.endswith("S") else 0.0


def checksum(x):
    """Of a frame with its properties, or of a value of these."""
    if isinstance(x, vs.VideoFrame):
        x = [x.format.name, *(np.asarray(p) for p in x), *(y for k in sorted(x.props.keys()) for y in (k, spared(x.props, k)))]
    if isinstance(x, (list, tuple)):
        data = "".join(checksum(y) for y in x).encode()
    elif isinstance(x, np.ndarray):
        # Whether something is a number is the same everywhere, but not the bits of what is none.
        data = repr((x.shape, x.dtype.str)).encode() + (np.where(np.isnan(x), x.dtype.type("nan"), x) if x.dtype.kind == "f" else x).tobytes()
    else:
        data = x if isinstance(x, bytes) else repr(x).encode()
    return hashlib.sha256(data).hexdigest()[:16]


def spared(props, name):
    """The value of a property. Frames become arrays without what is never written: the line below level 0, and the ends of the rows of
    a fast super clip."""
    value, (start, _, kind) = props[name], name.rpartition("Super")
    frames = value if isinstance(value, list) else [value]
    if not isinstance(frames[0], vs.VideoFrame): return value
    width = props.get(start + "SuperWidth") if kind in ("Whole", "Eight", "Means") else None
    ends = [None if not isinstance(width, int) else (width >> i & ~1) // 2 + 80 if kind == "Means" else width + 128 for i in range(len(frames))]
    return [np.asarray(x[0])[:-1 if kind == "Level0" else None, :end] for x, end in zip(frames, ends)]


class Report:
    def __init__(self, tol, digest=None):
        self.tol, self.cases, self.bad, self.worst = tol, 0, 0, 0.0
        self.loose, self.apart, self.steps, self.digest = False, 0.0, 0, digest
        # How many values differed and were let through.
        self.passed = 0
        # How much further than the old way the fast one was from a picture without noise.
        self.farthest = 0.0
        # How far floats may lie apart in all cases.
        self.least = 0.0

    def values(self, what, a, b):
        """Differences between two arrays, as text, or None."""
        a, b = np.asarray(a), np.asarray(b)
        if a.shape != b.shape or a.dtype != b.dtype:
            return f"{what}: {a.shape} {a.dtype} against {b.shape} {b.dtype}"
        if self.loose:
            # A vector is two numbers in one, so there is no "nearly" for it.
            wrong = a != b if "AnalysisVectors" in what else np.abs(a.astype(np.float64) - b) > 1e-5 * np.abs(a)
            if wrong.mean() <= 0.02:
                self.passed += int((a != b).sum())
                return None
        elif a.dtype != np.float32 and a.dtype != np.float64:
            wrong = a != b
            if self.steps and wrong.mean() <= 0.02:
                self.passed += int(wrong.sum())
                wrong = np.abs(a.astype(np.int64) - b.astype(np.int64)) > self.steps
        else:
            with np.errstate(invalid="ignore"): err = np.abs(a.astype(np.float64) - b) / np.maximum(1e-2 if self.apart else 1e-3, np.abs(a))
            # What overflows is infinite in one order of the operations and no number in the other.
            err[(a == b) | (np.isnan(a) & np.isnan(b)) | (~np.isfinite(a) & ~np.isfinite(b) if self.apart else False)] = 0
            self.worst = max(self.worst, float(np.nanmax(err, initial=0)))
            wrong = ~(err <= max(self.tol, self.apart))
        if not wrong.any():
            return None
        at = tuple(int(i) for i in np.argwhere(wrong)[0])
        return f"{what}: {int(wrong.sum())} of {wrong.size} differ, first at {at}: {a[at]!r} against {b[at]!r}"

    def frames(self, what, a, b, float_props=False):
        if (a.width, a.height, a.format.id) != (b.width, b.height, b.format.id):
            return f"{what}: formats differ"
        for p in range(a.format.num_planes):
            r = self.values(f"{what} plane {p}", a[p], b[p])
            if r: return r
        ka, kb = set(a.props.keys()), set(b.props.keys())
        if ka != kb:
            return f"{what}: properties {sorted(ka ^ kb)}"
        for k in sorted(ka):
            va, vb = spared(a.props, k), spared(b.props, k)
            if isinstance(va, list) and va and isinstance(va[0], np.ndarray):
                if len(va) != len(vb): return f"{what} {k}: {len(va)} against {len(vb)} frames"
                for i, (x, y) in enumerate(zip(va, vb)):
                    r = self.values(f"{what} {k}[{i}]", x, y)
                    if r: return r
            else:
                r = self.values(f"{what} {k}", va, vb)
                if r: return r
        return None

    def closer(self, a, b, truth):
        """Whether frames `b` lie as close to the clip `truth` as frames `a`, or about a tenth further away, as text if not. The search
        for them looks at luma alone and one block may be a large part of a small picture, so chroma may be further off there."""
        off = lambda frames, p: np.mean([((np.asarray(x[p]).astype(np.float64) - truth.get_frame(i)[p]) ** 2).mean() for i, x in enumerate(frames)]) ** 0.5 / (1 << truth.format.bits_per_sample - 8)
        for p in range(truth.format.num_planes):
            old, new = off(a, p), off(b, p)
            self.farthest = max(self.farthest, new - old)
            if new > 1.1 * old + 0.3 + (p > 0) * 64 / (truth.width * truth.height) ** 0.5: return f"plane {p}: {new:.2f} away from the picture without noise, not {old:.2f}"
        return None

    def case(self, name, make_a, make_b, frames=None, loose=False, apart=0.0, steps=0, truth=None):
        """Both plugins must give the same frames, or the same error. A few integers may lie `steps` apart. With a clip `truth` the
        second frames may be others, but as close to it."""
        self.cases += 1
        self.loose, self.apart, self.steps = loose, max(apart, self.least), steps
        def run(make):
            try:
                c = make()
                clips = c if isinstance(c, list) else [c]
                infos = [f"{c.num_frames} frames of {c.width}x{c.height} {c.format.name} at {c.fps}" for c in clips]
                return infos + [c.get_frame(i) for c in clips for i in (frames if frames is not None else range(c.num_frames)) if i < c.num_frames]
            except vs.Error as e:
                return str(e)
        if self.digest:
            print(checksum(run(make_b)), name, file=self.digest)
            return
        a, b = run(make_a), run(make_b)
        if isinstance(a, str) or isinstance(b, str):
            r = None if a == b else f"{a if isinstance(a, str) else 'works'} | {b if isinstance(b, str) else 'works'}"
        else:
            r = f"{len(a)} against {len(b)} frames" if len(a) != len(b) else None
            infos = sum(isinstance(x, str) for x in a)
            if truth: r = r or self.closer(a[infos:], b[infos:], truth)
            for i, (x, y) in enumerate(zip(a, b), -infos) if not truth else ():
                r = r or (self.frames(f"frame {i}", x, y) if i >= 0 else None if x == y else f"{x} against {y}")
        if r:
            self.bad += 1
            if self.bad <= 25: print(f"DIFF {name}: {r}", flush=True)


    def refused(self, name, make, why):
        """The port alone must refuse this. What the original does is undefined."""
        self.cases += 1
        if self.digest: return
        try:
            make().get_frame(0)
            got = "works"
        except vs.Error as e:
            got = str(e)
        if why not in got:
            self.bad += 1
            print(f"DIFF {name}: {got}", flush=True)


def test_super(t, A, B, fmt):
    size = even(fmt)
    src = source(fmt, *size, 2)
    both = lambda name, **kw: t.case(f"{fmt} Super {name} {kw if 'pelclip' not in kw else ''}", lambda: A.Super(src, **kw), lambda: B.Super(src, **kw))
    for pel, sharp in itertools.product((1, 2, 4), (0, 1, 2)):
        both("sharp", blksize=8, overlap=4, pel=pel, sharp=sharp)
    for rf in (0, 1, 2):
        both("rfilter", blksize=16, overlap=[8, 4], pad=[12, 6], pel=1, rfilter=rf)
    for blk, ov in (([8, 4], [2, 2]), (4, 0), ([16, 2], 0), (32, 8), ([64, 32], 16), (128, 64)):
        both("grid", blksize=blk, overlap=ov, pel=2)
    # With so little padding the planes of coarse levels are rounded another way.
    for pad, (w, h) in itertools.product((2, 4, [2, 6]), ((118, 86), (34, 130), (4, 4))):
        t.case(f"{fmt} Super levels {pad} {w}x{h}", *(lambda X=X: X.Super(source(fmt, w, h, 1), blksize=4, overlap=2, pad=pad) for X in (A, B)))
    for pel, sharp in itertools.product((2, 4), (1, 2)):
        # So little that the filters' special cases at the border show.
        both("narrow", blksize=8, overlap=4, pad=2, pel=pel, sharp=sharp)
    both("onelevel", blksize=8, overlap=0, onelevel=True)
    for pel in (2, 4):
        both("pelclip", blksize=8, overlap=4, pel=pel, pelclip=src.resize.Bicubic(size[0] * pel, size[1] * pel))
    both("prefix", blksize=8, overlap=4, prefix="Other")
    # No property can have such a name, so VapourSynth keeps nothing of what the filter hands over.
    both("prefix", blksize=8, overlap=4, prefix="a-b")
    if fmt.endswith("P10"):
        # One sample above the range is enough for other sums, wherever it is.
        for y, x in itertools.product((0, 7, -1), repeat=2):
            t.case(f"{fmt} Super of a wrong sample at {y}, {x}", *(lambda X=X: X.Super(spoilt(src, y, x), blksize=8, overlap=4, pel=2, sharp=2) for X in (A, B)))
    # What it finds of an earlier one must not stay behind.
    old = keep(A.Super(src, blksize=8, overlap=4))
    for kw in (dict(blksize=8, overlap=0, onelevel=True), dict(blksize=16, overlap=8), dict(blksize=8, overlap=4, prefix="Other")):
        t.case(f"{fmt} Super of a super clip {kw}", *(lambda X=X: X.Super(old, **kw) for X in (A, B)))
    # Planes of so few rows and columns that hardly a pixel is far enough from the border.
    for w, h in itertools.product((2, 6, 18), (2, 4, 6, 10)):
        tiny = source(fmt, w, h, 1)
        for pel, sharp in itertools.product((2, 4), (0, 1, 2)):
            t.case(f"{fmt} Super {w}x{h} {pel} {sharp}", *(lambda X=X: X.Super(tiny, blksize=4, overlap=2, pad=2, pel=pel, sharp=sharp, onelevel=True) for X in (A, B)))
    for kw in (dict(pad=0), dict(pad=[1, 2, 3]), dict(pel=3), dict(sharp=3), dict(rfilter=-1), dict(blksize=5), dict(overlap=5), dict(overlap=-2),
               dict(overlap=1), dict(pad=3), dict(pad=[3, 4]), dict(pad=[4, 3]), dict(pelclip=src), dict(pelclip=src, pel=1)):
        both("errors", **{"blksize": 8, "overlap": 4, **kw})
    for pad, pel in ((2**30, 2), (2**31 - 2, 2), ([2**27, 2], 1), ([2, 2**30], 1), ([2, 2**28], 2), ([2, 2**26], 4)):
        t.refused(f"{fmt} Super with pad={pad}, pel={pel}", lambda: B.Super(src, blksize=8, overlap=4, pad=pad, pel=pel), "pad is too large")
    # All that is wrong with a pelclip comes first.
    for kw in (dict(pel=1), dict(pel=2), dict(pel=2, pelclip=src.resize.Point(format=vs.GRAY12))): both("errors", **{"blksize": 8, "overlap": 4, "pad": 2**30, "pelclip": src, **kw})


def even(fmt):
    """A frame size no block grid divides, as small as the subsampling allows."""
    return (118, 86) if "420" in fmt or "422" in fmt or "440" in fmt else (117, 85)


SEARCHES = [dict(search=s, searchparam=p, pelsearch=q) for s in range(6) for p, q in ((1, 1), (2, 2), (5, 7), (16, 24))]


def test_analyse(t, A, B, fmt):
    src = source(fmt, *even(fmt), 3)
    def both(name, sup={}, many=False, clip=src, **kw):
        s = keep(A.Super(clip, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        f = "AnalyseMany" if many else "Analyse"
        t.case(f"{fmt} {f} {name} {sup} {kw}", lambda: getattr(A, f)(s, **kw), lambda: getattr(B, f)(s, **kw),
               loose=rounded(fmt, kw.get("satd")))
    for kw in SEARCHES:
        both("search", **kw)
    for pel, kw in itertools.product((1, 2, 4), (dict(), dict(chroma=False), dict(satd=True), dict(trymany=1), dict(trymany=2), dict(delta=-1), dict(delta=2), dict(delta=2**31 - 1))):
        both("pel", dict(pel=pel), **kw)
    for blk, ov, pad in ((4, 0, 8), (4, 2, 8), ([8, 4], [2, 2], 16), (8, 0, 8), ([16, 2], [4, 0], 16), ([16, 8], [8, 4], 16), (16, 0, 16), (16, 8, 4),
                         ([32, 16], 8, 16), (32, 16, 32), ([64, 32], 16, 32), (64, 32, 16), ([128, 64], 0, 32), (128, 64, 16)):
        for satd in ((False, True) if blk != [16, 2] else (False,)):
            both("grid", dict(blksize=blk, overlap=ov, pad=pad), satd=satd)
    for kw in (dict(mvlambda=0), dict(mvlambda=20000), dict(lsad=0), dict(lsad=5000), dict(plevel=0), dict(plevel=2), dict(globalmv=False), dict(pnew=0),
               dict(pnew=256, pzero=0), dict(pglobal=100), dict(globalmv=False, pzero=9, pglobal=100), dict(badsad=0), dict(badsad=100, badrange=-6),
               dict(badsad=100, badrange=6), dict(badsad=50, badrange=0), dict(meander=False), dict(levels=1), dict(levels=2), dict(levels=-1),
               dict(blksize=16, overlap=[4, 8]), dict(blksize=[8, 4])):
        both("option", **kw)
    for pel, dx, dy in ((2, 1.5, 0.5), (4, 1.25, 0.75)):
        drift = drifting(fmt, *even(fmt), 3, dx, dy)
        for blk in (8, 16):
            both("between pixels", dict(pel=pel, blksize=blk, overlap=blk // 2), clip=drift)
    # What is tried first wins a tie.
    ties = tiled(fmt, *even(fmt), 3)
    for search, mvlambda, more in itertools.product(range(6), (0, 300), (dict(), dict(trymany=2), dict(pnew=0, pzero=0, badsad=0, badrange=-4), dict(satd=True, pelsearch=3))):
        both("ties", dict(pel=1 + (search + mvlambda) % 2), clip=ties, search=search, mvlambda=mvlambda, searchparam=3, **more)
    # In noise the best match may lie anywhere, right at the border of what is allowed too.
    rng = np.random.default_rng(7)
    noise = drawn(fmt, *even(fmt), 3, lambda i, p, ph, pw: rng.integers(0, 256, (ph, pw)).astype(np.float32))
    for search, delta in itertools.product(range(6), (1, -1)):
        both("noise", dict(blksize=4, overlap=2, pad=4, pel=1), clip=noise, search=search, delta=delta, searchparam=3, pelsearch=3, trymany=2, mvlambda=0, pnew=0)
    # The distance alone is worth more than any difference.
    for kw in (dict(), dict(search=1, trymany=1), dict(search=3, badsad=0), dict(plevel=0, lsad=10**6)):
        both("far", mvlambda=2**31 - 1, **kw)
    both("option", dict(onelevel=True))
    both("prefix", dict(prefix="Other"), prefix="Other")
    # Chroma that is only left in the super data takes no part, but still has to suit the grid.
    gray = keep(A.Super(src, blksize=8, overlap=4, pad=16).std.ShufflePlanes(0, vs.GRAY))
    for kw in (dict(), dict(overlap=1), dict(satd=True)):
        t.case(f"{fmt} Analyse gray {kw}", *(lambda X=X: X.Analyse(gray, **kw) for X in (A, B)), loose=rounded(fmt, "satd" in kw))
    # Without padding there would be no vector for a block that fills the plane, not even that of length 0.
    s = keep(A.Super(core.std.BlankClip(src, width=8, height=8), blksize=4, overlap=0, pad=4))
    bare = s.std.SetFrameProps(**{"MVUtensilsSuper" + k: v for k, v in dict(Width=16, Height=16, RealWidth=16, RealHeight=16, HPad=0, VPad=0, Levels=1).items()})
    t.case(f"{fmt} Analyse unpadded", *(lambda X=X: X.Analyse(bare, blksize=16, overlap=0) for X in (A, B)))
    other = keep(A.Super(src, blksize=8, overlap=4).resize.Point(format=core.query_video_format(src.format.color_family, vs.INTEGER, 16 if src.format.bytes_per_sample == 1 else 8, src.format.subsampling_w, src.format.subsampling_h).id))
    t.refused(f"{fmt} Analyse of a converted super clip", lambda: B.Analyse(other), "converted to another bit depth")
    # What the properties say of the depth may be right, and the frames still have one that there are no planes for.
    deep = core.std.BlankClip(src, format=core.query_video_format(vs.GRAY, vs.INTEGER, 17, 0, 0).id).std.CopyFrameProps(A.Super(src, blksize=8, overlap=4, pad=16))
    t.refused(f"{fmt} Analyse of frames with 17 bits", lambda: B.Analyse(deep), "Invalid super frame metadata")
    # The vectors that a clip brings along are replaced, also in frames that get none.
    s = keep(A.Analyse(A.Super(src, blksize=8, overlap=4, pad=16)))
    for delta in (1, 2): t.case(f"{fmt} Analyse of a vector clip {delta}", *(lambda X=X: X.Analyse(s, delta=-delta) for X in (A, B)), loose=rounded(fmt, False))
    # With so little padding there are levels where a block has no vector but that of length 0, or none at all.
    for pad, pel in itertools.product((2, [2, 4], 6), (1, 2)):
        both("little padding", dict(blksize=4, overlap=2, pad=pad, pel=pel), clip=noise, mvlambda=0, pnew=0, trymany=pel, searchparam=4, pelsearch=4)
    both("many", many=True, radius=2)
    both("many", many=True, radius=1, delta=2, levels=1)
    both("many", many=True, radius=2, delta=2**30)
    for kw in (dict(pelsearch=0), dict(mvlambda=-1), dict(mvlambda=-1, lsad=-1), dict(lsad=-1), dict(lsad=-1, trymany=3), dict(search=6), dict(trymany=3), dict(plevel=3), dict(pnew=257),
               dict(pzero=-1), dict(pglobal=300), dict(delta=0), dict(delta=-2**31), dict(delta=-2**31 + 1), dict(levels=9), dict(levels=-9), dict(blksize=128, overlap=0), dict(blksize=7), dict(blksize=[8, 8, 8]), dict(prefix="Other"),
               dict(blksize=[16, 2], satd=True)):
        both("errors", **kw)
    both("errors", dict(onelevel=True), levels=2)
    for kw in (dict(radius=0), dict(delta=-1), dict(radius=2, search=7), dict(radius=3, delta=2**30), dict(radius=2**31 - 1, delta=2)):
        both("errors", many=True, **kw)


def test_recalculate(t, A, B, fmt):
    src = source(fmt, *even(fmt), 3)
    def both(name, sup={}, new={}, first={}, clips=1, clip=src, **kw):
        s = keep(A.Super(clip, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        v = keep(A.Analyse(s, **first))
        r = keep(A.Super(clip, **{"blksize": 8, "overlap": 4, "pad": 16, **sup, **new})) if new else s
        t.case(f"{fmt} Recalculate {name} {sup} {new} {first} {kw}", *(lambda X=X: X.Recalculate(r, [v] * clips, **kw) for X in (A, B)),
               loose=rounded(fmt, kw.get("satd")))
    for kw in SEARCHES:
        both("search", thsad=30, search=kw["search"], searchparam=kw["searchparam"])
    ties = tiled(fmt, *even(fmt), 3)
    for search, mvlambda in itertools.product(range(6), (0, 300)):
        both("ties", clip=ties, search=search, mvlambda=mvlambda, searchparam=3, thsad=0)
    both("far", mvlambda=2**31 - 1, thsad=0)
    for a, b, smooth in itertools.product((1, 2, 4), (1, 2, 4), (0, 1)):
        both("pel", dict(pel=a), dict(pel=b), smooth=smooth, thsad=100)
    for blk, ov in ((4, 0), (4, 2), ([8, 4], 2), (16, 8), (16, 0), ([16, 2], 0), (32, 16)):
        for smooth, satd in ((0, 0), (1, 0)) + (((1, 1),) if blk != [16, 2] else ()):
            both("grid", blksize=blk, overlap=ov, smooth=smooth, satd=satd, thsad=50)
    both("grid", dict(blksize=16, overlap=0), blksize=4, overlap=2, thsad=0)
    both("grid", dict(blksize=[32, 16], overlap=[8, 4]), blksize=8, overlap=0)
    for kw in (dict(thsad=0), dict(thsad=100000), dict(chroma=False), dict(mvlambda=0), dict(mvlambda=9000), dict(pnew=0), dict(pnew=200)):
        both("option", **kw)
    for delta in (-2, 2**31 - 1): both("delta", first=dict(delta=delta))
    both("luma", first=dict(chroma=False))
    both("several", clips=3, thsad=10)
    for kw in (dict(mvlambda=-1), dict(search=-1), dict(pnew=-1), dict(blksize=9), dict(overlap=7), dict(blksize=[16, 2], satd=1), dict(blksize=128, overlap=0), dict(prefix="Other")):
        both("errors", **kw)
    both("errors", clips=2, search=9)
    s = keep(A.Super(src, blksize=8, overlap=4, pad=32))
    v = keep(A.Analyse(s))
    other = lambda clip: keep(A.Analyse(A.Super(clip, blksize=8, overlap=4, pad=32)))
    for what, vec in (("no vectors", s), ("short", v[:2]), ("no first", v[1:] + v[:1]), ("spliced", v[:2] + s[2]), ("mixed", v[:1] + keep(A.Analyse(s, overlap=0))[1:]),
                      ("wider", other(src.std.AddBorders(right=2))), ("higher", other(src.std.AddBorders(bottom=2))), ("deeper", other(src.resize.Point(format=vs.GRAY12))),
                      ("cut", altered(v, NBlkY=lambda p: p["NBlkY"] - 3)), ("cut later", v[:1] + altered(v, NBlkY=lambda p: p["NBlkY"] - 3)[1:]), ("lowest delta", altered(v, DeltaFrame=-2**31))):
        t.case(f"{fmt} Recalculate {what}", *(lambda X=X: X.Recalculate(s, vec) for X in (A, B)), loose=rounded(fmt, False))
    # An overlap as large as the picture leaves no room for a block. The second one is larger than the padded picture, the last is so
    # in height only.
    for (w, h), blk, ov in (((8, 8), 16, 8), ((8, 16), [32, 16], [16, 2]), ((64, 4), 8, [0, 4])):
        s = keep(A.Super(source(fmt, w, h, 3), blksize=[8, 8], overlap=0, pad=[2, 16], pel=1))
        t.case(f"{fmt} Recalculate {w}x{h} without blocks", *(lambda X=X: X.Recalculate(s, A.Analyse(s), blksize=blk, overlap=ov) for X in (A, B)))


GRIDS = ((4, 0), (4, 2), ([8, 4], [2, 2]), (8, 0), (8, 4), ([16, 2], [4, 0]), ([16, 8], [0, 4]), (16, 0), (16, 8), ([32, 16], 8), (32, 16), ([64, 32], [16, 0]), (64, 32),
         ([128, 64], 0), (128, 64))


# What only a vector clip made up by hand can have: blocks of a size that no kernel is for, in a plane of 120x88 pixels, and blocks
# that do not cover the picture, or lie outside of the plane.
SIZES_WITHOUT_KERNEL = (12, 8), (6, 8), (40, 8), (15, 8), (8, 22), (8, 11), (120, 88), (2, 2)
ROWS_OF_BLOCKS = -3, -1, 1, 40


def test_degrain(t, A, B, fmt):
    src = source(fmt, *even(fmt), 5)
    gray = fmt.startswith("GRAY")
    def both(name, radius=1, sup={}, first={}, pick=None, clip=src, over=lambda s, v: {}, **kw):
        s = keep(A.Super(src, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        v = [keep(x) for x in A.AnalyseMany(s, radius=radius, **first)]
        args = {"clip": clip, "super": s, "vectors": pick(v) if pick else v, **kw, **over(s, v)}
        for f in ("Degrain", f"Degrain{radius}"):
            t.case(f"{fmt} {f} {name} {sup} {first} {kw}", *(lambda X=X: getattr(X, f)(**args) for X in (A, B)))
    for (blk, ov), th in itertools.product(GRIDS, (400, 3000)):
        both("grid", sup=dict(blksize=blk, overlap=ov), thsad=th, thscd1=2000)
    # The numbers of references have kernels of their own; a low threshold leaves many weights at 0.
    for (blk, ov), radius in itertools.product(GRIDS + uneven(fmt), (2, 3, 4)):
        both("grid", radius, dict(blksize=blk, overlap=ov, pel=1), thsad=250 * radius, thscd1=2000)
    for blk, ov in GRIDS + uneven(fmt):
        both("wild", 2, dict(blksize=blk, overlap=ov, pel=1), over=lambda s, v: dict(super=keep(A.Super(wild(src), pad=16, blksize=blk, overlap=ov, pel=1))), thsad=900, thscd1=2000)
    for pel, radius in itertools.product((1, 2, 4), (1, 2, 3, 4)):
        both("pel", radius, dict(pel=pel), thsad=1000, thsad2=300, thscd1=1000)
    both("radius", 25, thsad=[2000, 900], thsad2=[500, 1500], thscd1=16320)
    for kw in (dict(), dict(thsad=0), dict(thsad=-5), dict(thsad=[800, 300]), dict(thsad=900, limit=0), dict(thsad=900, limit=3), dict(thsad=5000, limit=[2, 0.4]), dict(thsad=5000, limit=0.01),
               dict(thsad=900, limit=300), dict(thsad=900, limit=float("nan")), dict(planes=0), dict(thscd1=0), dict(thscd1=50, thscd2=100), dict(thscd1=300, thscd2=20.5),
               dict(thscd2=0), dict(weights=[1, 2, 3, 4, 5]), dict(weights=[0, 0, 0, 0, 0]), dict(weights=[1, 0, 0, 3, 1]), dict(weights=[0, 7, 1, 0, 0])) \
            + (() if gray else (dict(planes=[1, 2]), dict(planes=[2, 0], thsad=[500, 501]), dict(thsad=[500, 2000], limit=[5, 1]))):
        both("option", 2, **{"thscd1": 1500, **kw})
    # Either of two opposite ones may come first, and the weights go by the place of the frame.
    both("weights", 2, pick=lambda v: [v[1], v[0], v[2], v[3]], thsad=2000, weights=[1, 2, 3, 4, 5])
    both("weights", 3, thsad=2000, thscd1=2000, weights=[1, 200, 3, 40, 5, 0, 70])
    for pel in (1, 2, 4): both("strewn", 2, dict(pel=pel), pick=lambda v: [strewn(x, i) for i, x in enumerate(v)], thsad=20000, thscd1=16320)
    for limit in (0, 0.02, 1, 7):
        both("wild limit", 2, dict(pel=1), clip=wild(src), over=lambda s, v: dict(super=keep(A.Super(wild(src), pad=16, blksize=8, overlap=4, pel=1))), thsad=900, thscd1=2000, limit=limit)
    both("luma", first=dict(chroma=False), thsad=900)
    for delta in (2, 2**31 - 1): both("delta", first=dict(delta=delta), thsad=900, thscd1=2000)
    both("satd", first=dict(satd=True), thsad=900)
    both("other clip", clip=src.std.FlipVertical(), thsad=900, planes=0)
    for one in (False, True):
        both("centersuper", thsad=2000, over=lambda s, v: dict(centersuper=keep(A.Super(src.std.FlipHorizontal(), blksize=8, overlap=4, pad=16, onelevel=one))))
    for kw in (dict(planes=3), dict(planes=[0, 0]), dict(planes=-1), dict(limit=-1), dict(limit=[3, -1]), dict(limit=[1, 2, 3]), dict(thsad=[1, 2, 3]), dict(thsad=2**31 - 1),
               dict(thsad=[400, 2**31 - 1]), dict(thsad2=2**31 - 1), dict(thscd1=-1), dict(thscd1=16321), dict(thscd2=-1), dict(thscd2=101), dict(weights=[1, 1]),
               dict(weights=[1, -1, 1]), dict(weights=[1, 2**31 - 1, 1]), dict(prefix="Other")):
        both("errors", **kw)
    both("errors swapped", 2, pick=lambda v: v[2:] + v[:2])
    both("errors odd", 2, pick=lambda v: v[:3])
    both("errors same side", 2, pick=lambda v: [v[0], v[0], v[2], v[3]])
    both("errors too few", 2, pick=lambda v: v[:2])
    both("errors none", pick=lambda v: [src, src])
    both("errors short", pick=lambda v: [x[:3] for x in v])
    both("errors clip", clip=src.resize.Point(64, 64))
    both("errors mixed", pick=lambda v: [v[0][:2] + v[1][2:], v[1]], thscd1=9000)
    both("far", first=dict(delta=2**31 - 1))
    for size in SIZES_WITHOUT_KERNEL: both(f"errors {size}", sup=dict(overlap=0), pick=lambda v: [regridded(x, *size) for x in v])
    for rows in ROWS_OF_BLOCKS:
        both(f"errors {rows} rows more", pick=lambda v: [altered(x, NBlkY=lambda p: p["NBlkY"] + rows) for x in v])
        both(f"errors {rows} rows more later", pick=lambda v: [v[0], v[1][:2] + altered(v[1], NBlkY=lambda p: p["NBlkY"] + rows)[2:]])
    both("errors centersuper", over=lambda s, v: dict(centersuper=A.Super(src, blksize=8, overlap=4, pad=16, pel=1)))
    small = source(fmt, 16, 16, 3)
    s = keep(A.Super(small, blksize=16, overlap=8, pad=16, pel=1, onelevel=True))
    v = [keep(x) for x in A.AnalyseMany(s, radius=1)]
    t.case(f"{fmt} Degrain one block", *(lambda X=X: X.Degrain(small, s, v, thsad=2000) for X in (A, B)))


def test_compensate(t, A, B, fmt):
    src = source(fmt, *even(fmt), 5)
    def both(name, sup={}, first={}, clip=src, over=lambda s, v: {}, **kw):
        s = keep(A.Super(src, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        v = keep(A.Analyse(s, **first))
        args = {"clip": clip, "super": s, "vectors": v, "thscd1": 3000, **kw, **over(s, v)}
        t.case(f"{fmt} Compensate {name} {sup} {first} {kw}", *(lambda X=X: X.Compensate(**args) for X in (A, B)))
    for (blk, ov), pel in itertools.product(GRIDS, (1, 2)):
        both("grid", dict(blksize=blk, overlap=ov, pel=pel))
    for blk, ov in GRIDS + uneven(fmt):
        both("wild", dict(blksize=blk, overlap=ov, pel=1), over=lambda s, v: dict(super=keep(A.Super(wild(src), pad=16, blksize=blk, overlap=ov, pel=1))))
    for pel, time, delta in itertools.product((1, 2, 4), (0, 33.3, 50, 100), (-1, 2)):
        both("time", dict(pel=pel), dict(delta=delta), time=time)
    for kw in (dict(thsad=0), dict(thsad=-1), dict(thsad=200), dict(thsad=800), dict(thscd1=0), dict(thscd1=300), dict(thscd1=300, thscd2=20.5), dict(thscd2=0),
               dict(time=-1), dict(time=100.1), dict(time=float("nan")), dict(thscd1=16321), dict(thscd2=101), dict(prefix="Other")):
        both("option", **kw)
    both("luma", first=dict(chroma=False))
    both("satd", first=dict(satd=True), thsad=900)
    for delta in (9, 2**31 - 1): both("far", first=dict(delta=delta))
    for size in SIZES_WITHOUT_KERNEL: both(f"errors {size}", dict(overlap=0), over=lambda s, v: dict(vectors=regridded(v, *size)))
    for rows in ROWS_OF_BLOCKS: both(f"errors {rows} rows more", over=lambda s, v: dict(vectors=altered(v, NBlkY=lambda p: p["NBlkY"] + rows)))
    # Vectors of any length and direction, the odd ones of which chroma has to round.
    for pel, time in itertools.product((1, 2, 4), (100, 62.5, 3)):
        both("strewn", dict(pel=pel), over=lambda s, v: dict(vectors=strewn(v)), time=time, thscd1=16320)
    # A single row or column of blocks, which has no neighbour on either side.
    for w, h in ((16, 86), (118, 16), (24, 16), (16, 24)):
        s = keep(A.Super(source(fmt, w, h, 3), blksize=16, overlap=8, pad=16))
        t.case(f"{fmt} Compensate {w}x{h}", *(lambda X=X: X.Compensate(source(fmt, w, h, 3), s, A.Analyse(s), thscd1=9000) for X in (A, B)))
    both("other clip", clip=src.std.FlipVertical(), thsad=500)
    both("errors clip", clip=src.resize.Point(64, 64))
    both("errors super", over=lambda s, v: dict(super=src))
    both("errors other super", over=lambda s, v: dict(super=A.Super(src, blksize=8, overlap=4, pad=16, pel=1)))
    both("errors vectors", over=lambda s, v: dict(vectors=s))
    both("errors short super", over=lambda s, v: dict(super=s[:3]))
    both("errors short", over=lambda s, v: dict(vectors=v[:3]))
    small = source(fmt, 16, 16, 3)
    s = keep(A.Super(small, blksize=16, overlap=8, pad=16, pel=1, onelevel=True))
    v = keep(A.Analyse(s))
    t.case(f"{fmt} Compensate one block", *(lambda X=X: X.Compensate(small, s, v) for X in (A, B)))


def test_masks(t, A, B, fmt):
    src = source(fmt, *even(fmt), 4)
    def both(name, sup={}, first={}, only=("VectorLengthMask", "SADMask", "OcclusionMask"), change=lambda s, v: v, **kw):
        s = keep(A.Super(src, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        v = change(s, keep(A.Analyse(s, **first)))
        for f in only:
            power = SINGLE and kw.get("gamma", 1) != 1 and f != "VectorLengthMask"
            t.case(f"{fmt} {f} {name} {sup} {first} {kw}", *(lambda X=X: getattr(X, f)(v, **{"thscd1": 9000, **kw}) for X in (A, B)), apart=1e-6 * power, steps=int(power))
    for blk, ov in GRIDS:
        both("grid", dict(blksize=blk, overlap=ov), ml=20)
    timed = ("SADMask", "OcclusionMask")
    for pel, delta, time in itertools.product((1, 2, 4), (-1, 1, 2), (0, 40, 100)):
        both("time", dict(pel=pel), dict(delta=delta), timed, time=time, ml=30)
    # Blocks that are not as high as wide, for which a vector is not worth as many blocks across as down
    for blk, ov in ([16, 8], 0), ([16, 8], [8, 0]), ([8, 4], 2):
        both("time", dict(blksize=blk, overlap=ov), only=timed, time=20, ml=30)
    # Long vectors that run into each other cover many blocks.
    for pel, delta, time in itertools.product((1, 2), (-1, 1), (30, 100)):
        both("strewn", dict(pel=pel), dict(delta=delta), change=lambda s, v: strewn(v), only=timed, time=time, ml=300)
    for ml, gamma in itertools.product((0.5, 7, 100, 3000), (0, 0.5, 1, 1.7, 2, 5)):
        both("gamma", ml=ml, gamma=gamma)
    for kw in (dict(), dict(scval=3.5), dict(scval=0.4), dict(scval=-0.6), dict(scval=-0.4), dict(scval=255), dict(scval=256), dict(scval=65536), dict(scval=float("nan")), dict(scval=float("inf"))):
        both("blank", thscd1=0, **kw)
    for kw in (dict(ml=0), dict(ml=-1), dict(ml=float("nan")), dict(ml=1e-30), dict(gamma=-1), dict(gamma=float("inf")), dict(gamma=200), dict(time=-1), dict(time=101), dict(time=50), dict(thscd1=-1),
               dict(ml=1e-44), dict(ml=1e-9, gamma=0.5), dict(thscd1=300, thscd2=30), dict(thscd2=101), dict(prefix="Other")):
        both("option", **kw)
    both("satd", first=dict(satd=True))
    both("luma", first=dict(chroma=False))
    both("far", first=dict(delta=9))
    # Blocks that stand still next to others that move, where any motion at all is as much as can be
    both("still blocks", change=lambda s, v: altered(v, Vectors=lambda p: [x if i % 3 else 0 for i, x in enumerate(p["Vectors"])]), ml=1e-30)
    # Numbers that no picture has: vectors whose distance does not fit in 32 bits, and a block of more than 2^31 pixels
    both("far apart", change=lambda s, v: altered(v, Width=2**31 - 1, HPad=200, NBlkX=2, NBlkY=1, Vectors=[2**32 - 200, 2**31 - 100], SAD=[0, 0]))
    both("huge block", change=lambda s, v: altered(v, Width=65536, Height=65536, BlkSizeX=65536, BlkSizeY=65536, OverlapX=0, OverlapY=0, NBlkX=1, NBlkY=1, Vectors=[0], SAD=[0]))
    both("errors", change=lambda s, v: src)
    both("errors super", change=lambda s, v: s)
    small = source(fmt, 16, 16, 3)
    v = keep(A.Analyse(keep(A.Super(small, blksize=16, overlap=0, pad=16, pel=1, onelevel=True))))
    for f in ("VectorLengthMask", "SADMask", "OcclusionMask"):
        t.case(f"{fmt} {f} one block", *(lambda X=X: getattr(X, f)(v, ml=10, thscd1=9000) for X in (A, B)))


def test_scdetection(t, A, B, fmt):
    src = source(fmt, *even(fmt), 5)
    def both(name, first={}, clip=src, change=lambda s, v: v, **kw):
        s = keep(A.Super(src, blksize=8, overlap=4, pad=16))
        v = change(s, keep(A.Analyse(s, **first)))
        t.case(f"{fmt} SCDetection {name} {first} {kw}", *(lambda X=X: X.SCDetection(clip, v, **kw) for X in (A, B)))
    for delta, kw in itertools.product((-2, -1, 1, 3), (dict(), dict(thscd1=0), dict(thscd1=300, thscd2=30), dict(thscd1=9000), dict(thscd2=100), dict(thscd2=0))):
        both("option", dict(delta=delta), **kw)
    for kw in (dict(thscd1=-1), dict(thscd1=16321), dict(thscd2=-1), dict(thscd2=101), dict(prefix="Other")):
        both("errors", **kw)
    both("other clip", clip=src.std.SetFrameProps(_SceneChangePrev=[1, 1], _SceneChangeNext=7).resize.Point(64, 32))
    both("shorter clip", clip=src[:3])
    both("errors short", change=lambda s, v: v[:3])
    both("errors source", change=lambda s, v: src)
    both("errors super", change=lambda s, v: s)


def test_flow(t, A, B, fmt):
    src = source(fmt, *even(fmt), 5)
    def both(name, sup={}, first={}, clip=None, of=src, over=lambda s, v: {}, **kw):
        s = keep(A.Super(of, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        v = keep(A.Analyse(s, **first))
        args = {"clip": clip or of, "super": s, "vectors": v, "thscd1": 5000, **kw, **over(s, v)}
        t.case(f"{fmt} Flow {name} {sup} {first} {kw}", *(lambda X=X: X.Flow(**args) for X in (A, B)))
    for (blk, ov), pel in itertools.product(GRIDS + ((128, 0),), (1, 2, 4)):
        sup = dict(blksize=blk, overlap=ov, pel=pel)
        both("grid", sup)
        both("strewn", sup, over=lambda s, v: dict(vectors=strewn(v)))
        both("strewn", sup, over=lambda s, v: dict(vectors=strewn(v, 7)), time=62.5)
    for pel, time, delta in itertools.product((1, 2, 4), (0, 0.2, 33.3, 50, 99.7, 100), (-1, 2)):
        both("time", dict(pel=pel), dict(delta=delta), time=time)
    for w, h in ((4, 4), (16, 16), (8, 70), (66, 20), (34, 66), (130, 72), (200, 134)):
        for blk, ov in ((4, 2), (16, 0), (64, 32)):
            if blk <= min(w, h): both("size", dict(blksize=blk, overlap=ov), of=source(fmt, w, h, 3), over=lambda s, v: dict(vectors=strewn(v)))
    for pad in ([4, 8], [32, 2], 2):
        both("pad", dict(pad=pad), over=lambda s, v: dict(vectors=strewn(v)))
    for kw in (dict(), dict(thscd1=0), dict(thscd1=300), dict(thscd1=300, thscd2=20.5), dict(thscd2=0), dict(thscd2=100), dict(time=-1), dict(time=100.1), dict(time=float("nan")),
               dict(time=float("inf")), dict(time=[1, 2]), dict(thscd1=-1), dict(thscd1=16321), dict(thscd2=101), dict(thscd2=-1), dict(prefix="Other")):
        both("option", **kw)
    both("prefix", dict(prefix="Other"), dict(prefix="Other"), prefix="Other")
    both("scene change", of=keep(source(fmt, 64, 48, 3) + source(fmt, 64, 48, 3, seed=9)), thscd1=400)
    both("luma", first=dict(chroma=False))
    both("satd", first=dict(satd=True))
    for delta in (-5, 4, 5, 9): both("far", first=dict(delta=delta))
    both("other clip", clip=src.std.FlipVertical())
    both("longer clips", over=lambda s, v: dict(clip=src[:3]))
    if fmt.endswith("S"):
        for pel in (1, 2): both("wild", over=lambda s, v: dict(super=keep(A.Super(any_bits(src), blksize=8, overlap=4, pad=16, pel=pel)), vectors=strewn(keep(A.Analyse(A.Super(src, blksize=8, overlap=4, pad=16, pel=pel))))))
    both("errors clip", clip=src.resize.Point(64, 64))
    both("errors format", clip=src.std.ShufflePlanes(0, vs.GRAY) if "GRAY" not in fmt else src.resize.Point(format=vs.GRAY12))
    both("errors super", over=lambda s, v: dict(super=src))
    both("errors other super", over=lambda s, v: dict(super=A.Super(src, blksize=8, overlap=4, pad=16, pel=1)))
    both("errors spliced super", over=lambda s, v: dict(super=s[:2] + A.Super(src, blksize=8, overlap=4, pad=16, pel=1)[2:]))
    both("errors spliced vectors", over=lambda s, v: dict(vectors=v[:2] + A.Analyse(s, overlap=0)[2:]))
    both("errors missing vectors", over=lambda s, v: dict(vectors=v[:2] + s[2:]))
    both("errors vectors", over=lambda s, v: dict(vectors=s))
    both("errors short super", over=lambda s, v: dict(super=s[:3]))
    both("errors short", over=lambda s, v: dict(vectors=v[:3]))
    for props in (dict(DeltaFrame=0), dict(DeltaFrame=2**31 - 1), dict(DeltaFrame=-2**31), dict(Levels=9), dict(NBlkX=0), dict(OverlapX=3), dict(Pel=1),
                  dict(BlkSizeX=256, BlkSizeY=256, OverlapX=0, OverlapY=0)):
        both(f"altered {props}", over=lambda s, v: dict(vectors=altered(v, **props)))
    # Blocks of any size will do, as long as chroma can be divided into them, too.
    for size in SIZES_WITHOUT_KERNEL + ((5, 11), (3, 4), (60, 44)): both(f"blocks {size}", dict(overlap=0), over=lambda s, v: dict(vectors=strewn(regridded(v, *size))))
    both("blocks of 7 pixels", over=lambda s, v: dict(vectors=altered(v, BlkSizeX=7, OverlapX=2)))
    for size in ((256, 256), (128, 256), (256, 64)): both(f"blocks {size}", dict(blksize=64, overlap=0), of=source(fmt, 256, 256, 2), over=lambda s, v: dict(vectors=regridded(v, *size)))
    both("too few blocks", over=lambda s, v: dict(vectors=fewer(v)))


def test_flowblur(t, A, B, fmt):
    src = source(fmt, *even(fmt), 5)
    def both(name, sup={}, delta=1, first={}, clip=None, of=src, over=lambda s, v: {}, **kw):
        s = keep(A.Super(of, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        v = [keep(A.Analyse(s, delta=d, **first)) for d in (delta, -delta)]
        args = {"clip": clip or of, "super": s, "vectors": v, "thscd1": 5000, **kw, **over(s, v)}
        t.case(f"{fmt} FlowBlur {name} {sup} {delta} {first} {kw}", *(lambda X=X: X.FlowBlur(**args) for X in (A, B)), apart=fused(fmt))
    far = lambda s, v: dict(vectors=[strewn(v[0]), strewn(v[1], 7)])
    for (blk, ov), pel in itertools.product(GRIDS + ((128, 0),), (1, 2, 4)):
        sup = dict(blksize=blk, overlap=ov, pel=pel)
        both("grid", sup)
        both("strewn", sup, over=far, blur=200)
        both("strewn", sup, over=far, blur=61.7, prec=3)
    for pel, blur, prec in itertools.product((1, 2, 4), (0, 0.78, 0.79, 25, 50, 133.3, 199.9, 200), (1, 2, 5)):
        both("blur", dict(pel=pel), 2 - prec % 2, blur=blur, prec=prec)
    for w, h in ((4, 4), (16, 16), (8, 70), (66, 20), (34, 66), (130, 72), (200, 134)):
        for blk, ov in ((4, 2), (16, 0), (64, 32)):
            if blk <= min(w, h): both("size", dict(blksize=blk, overlap=ov), of=source(fmt, w, h, 3), over=far, blur=100)
    for pad in ([4, 8], [32, 2], 2):
        both("pad", dict(pad=pad), over=far, blur=200)
    for kw in (dict(), dict(prec=100), dict(prec=1000), dict(prec=2**23), dict(prec=2**31 - 1), dict(prec=2**40), dict(prec=0), dict(prec=-1), dict(blur=-1), dict(blur=200.1), dict(blur=1e300),
               dict(blur=-1e-30), dict(blur=float("nan")), dict(blur=float("inf")), dict(blur=[1, 2]), dict(blur=-1, prec=0), dict(thscd1=0), dict(thscd1=300), dict(thscd1=300, thscd2=20.5),
               dict(thscd2=0), dict(thscd2=100), dict(thscd1=-1), dict(thscd1=16321), dict(thscd2=101), dict(thscd2=-1), dict(prefix="Other")):
        both("option", **kw)
    both("prefix", dict(prefix="Other"), first=dict(prefix="Other"), prefix="Other")
    both("scene change", of=keep(source(fmt, 64, 48, 3) + source(fmt, 64, 48, 3, seed=9)), thscd1=400)
    both("scene change", of=keep(source(fmt, 64, 48, 3) + source(fmt, 64, 48, 3, seed=9)), delta=2, thscd1=400)
    both("luma", first=dict(chroma=False))
    both("satd", first=dict(satd=True))
    for delta in (2, 3, 5, 9): both("far", delta=delta)
    both("other clip", clip=src.std.FlipVertical().std.SetFrameProps(Mark=7))
    both("longer clips", over=lambda s, v: dict(clip=src[:3]))
    # Thousands of samples for a pixel, more than are added up side by side
    wide = source(fmt, 640, 64, 3)
    for pel in (1, 4):
        both("long", dict(blksize=16, overlap=8, pel=pel), of=wide, over=far, blur=200)
        both("long", dict(blksize=16, overlap=8, pel=pel), of=wide, over=far, blur=40, prec=2)
    if fmt.endswith("S"):
        rough = lambda pel: keep(A.Super(any_bits(src), blksize=8, overlap=4, pad=16, pel=pel))
        for pel, blur in itertools.product((1, 2), (50, 200)):
            both("wild", dict(pel=pel), over=lambda s, v: dict(super=rough(pel)), blur=blur)
            both("wild", dict(pel=pel), over=lambda s, v: {**far(s, v), "super": rough(pel)}, blur=blur)
    both("errors clip", clip=src.resize.Point(64, 64))
    both("errors format", clip=src.std.ShufflePlanes(0, vs.GRAY) if "GRAY" not in fmt else src.resize.Point(format=vs.GRAY12))
    both("errors super", over=lambda s, v: dict(super=src))
    both("errors other super", over=lambda s, v: dict(super=A.Super(src, blksize=8, overlap=4, pad=16, pel=1)))
    both("errors spliced super", over=lambda s, v: dict(super=s[:2] + A.Super(src, blksize=8, overlap=4, pad=16, pel=1)[2:]))
    for i in (0, 1):
        def one(s, v, x): return dict(vectors=[x if k == i else v[k] for k in (0, 1)])
        both(f"errors spliced vectors {i}", over=lambda s, v: one(s, v, v[i][:2] + A.Analyse(s, delta=1 - 2 * i, overlap=0)[2:]))
        both(f"errors missing vectors {i}", over=lambda s, v: one(s, v, v[i][:2] + s[2:]))
        both(f"errors other vectors {i}", over=lambda s, v: one(s, v, A.Analyse(s, delta=1 - 2 * i, overlap=0)))
        both(f"errors delta {i}", over=lambda s, v: one(s, v, A.Analyse(s, delta=2 - 4 * i)))
        both(f"errors no vectors {i}", over=lambda s, v: one(s, v, s))
        both(f"errors short {i}", over=lambda s, v: one(s, v, v[i][:3]))
        for props in (dict(DeltaFrame=0), dict(DeltaFrame=2**31 - 1), dict(DeltaFrame=-2**31), dict(Levels=9), dict(NBlkX=0), dict(OverlapX=3), dict(Pel=1)):
            both(f"altered {i} {props}", over=lambda s, v: one(s, v, altered(v[i], **props)))
    both("errors swapped", over=lambda s, v: dict(vectors=v[::-1]))
    both("errors few", over=lambda s, v: dict(vectors=v[:1]))
    both("errors many", over=lambda s, v: dict(vectors=v + v[:1]))
    both("errors short super", over=lambda s, v: dict(super=s[:3]))
    both("altered both", over=lambda s, v: dict(vectors=[altered(x, DeltaFrame=0) for x in v]))
    both("too few blocks", over=lambda s, v: dict(vectors=[fewer(x) for x in v]))


def between(t, A, B, fmt, f, src):
    """A function that compares `f`, which draws between two frames, for one set of arguments."""
    def both(name, sup={}, first={}, clip=None, of=src, over=lambda s, v: {}, frames=None, **kw):
        s = keep(A.Super(of, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        d = first.get("delta", 1)
        v = [keep(A.Analyse(s, **{**first, "delta": x})) for x in (d, -d)]
        args = {"clip": clip or of, "super": s, "vectors": v, "thscd1": 5000, **kw, **over(s, v)}
        t.case(f"{fmt} {f} {name} {sup} {first} {kw}", *(lambda X=X: getattr(X, f)(**args) for X in (A, B)), frames=frames, apart=fused(fmt))
    return both


def test_flowinter(t, A, B, fmt):
    src = source(fmt, *even(fmt), 5)
    both = between(t, A, B, fmt, "FlowInter", src)
    far = lambda s, v: dict(vectors=[strewn(v[0], 11), strewn(v[1], 12)])
    for (blk, ov), pel in itertools.product(GRIDS + ((128, 0),), (1, 2, 4)):
        sup = dict(blksize=blk, overlap=ov, pel=pel)
        both("grid", sup)
        both("strewn", sup, over=far)
        both("strewn", sup, over=far, time=71.3, ml=8)
    for pel, time, delta in itertools.product((1, 2, 4), (0, 0.2, 0.4, 33.3, 50, 99.7, 100), (1, 2)):
        both("time", dict(pel=pel), dict(delta=delta), time=time, ml=30)
    # The original works in tiles of 64 pixels. Some of these leave a narrow one at the end.
    for w, h in ((4, 4), (16, 16), (8, 70), (66, 20), (70, 66), (130, 72), (200, 134), (260, 34)):
        for blk, ov in ((4, 2), (16, 0), (64, 32)):
            if blk <= min(w, h): both("size", dict(blksize=blk, overlap=ov), of=source(fmt, w, h, 4), over=far, ml=10)
    for pad in ([4, 8], [32, 2], 2):
        both("pad", dict(pad=pad), over=far)
    for ml, time in itertools.product((1e-44, 1e-30, 0.5, 4, 20, 3000, 1e38), (25, 80)):
        both("ml", ml=ml, time=time)
        both("ml", over=far, ml=ml, time=time)
    for kw in (dict(), dict(thscd1=0), dict(thscd1=300), dict(thscd1=300, thscd2=20.5), dict(thscd1=0, thscd2=100), dict(thscd1=16320)):
        for blend in (False, True, 7): both("cut", blend=blend, time=40, **kw)
    for kw in (dict(time=-1), dict(time=100.1), dict(time=100.000001), dict(time=100.00001), dict(time=-1e-50), dict(time=float("nan")), dict(time=float("inf")), dict(time=[1, 2]),
               dict(ml=0), dict(ml=-1), dict(ml=float("nan")), dict(ml=float("inf")), dict(ml=1e39), dict(ml=1e-50), dict(ml=-1, time=101),
               dict(thscd1=-1), dict(thscd1=16321), dict(thscd2=101), dict(thscd2=-1), dict(prefix="Other")):
        both("errors", **kw)
    between_more(t, A, B, fmt, "FlowInter", src, dict(ml=10))


def test_flowfps(t, A, B, fmt):
    src = source(fmt, *even(fmt), 6)
    both = between(t, A, B, fmt, "FlowFPS", src)
    far = lambda s, v: dict(vectors=[strewn(v[0], 11), strewn(v[1], 12)])
    # The source has 24 frames per second.
    rates = [dict(num=n, den=d) for n, d in ((24, 1), (48, 1), (60, 1), (60000, 1001), (24000, 1001), (1, 1), (100, 7), (12, 1), (36, 1), (0, 1), (25, 0), (0, 0), (250, 10), (24 * 256, 1), (24 * 512, 2))]
    for kw in [dict(), dict(num=50), dict(den=2)] + rates:
        both("rate", frames=None if kw.get("num", 0) < 1000 or "den" in kw and kw["den"] > 1000 else [*range(40), *range(1230, 1290)], **kw)
    for rate, kw in itertools.product(((25, 1), (30000, 1001), (1001, 1000), (10**9 + 7, 10**9 + 9)), (dict(num=50), dict(num=0), dict(num=24000, den=1001), dict(num=77, den=2))):
        both(f"from {rate}", of=src.std.AssumeFPS(fpsnum=rate[0], fpsden=rate[1]), frames=[*range(12), 1000], **kw)
    for delta, extramask, blend, num in itertools.product((1, 2, 3), (0, 1, 2**40), (0, 1), (60, 96)):
        both("options", first=dict(delta=delta), extramask=extramask, blend=blend, num=num, ml=30)
    for pel, extramask in itertools.product((1, 2, 4), (0, 1)):
        for blk, ov in ((4, 2), (8, 0), ([16, 8], [8, 4]), (32, 16)):
            sup = dict(pel=pel, blksize=blk, overlap=ov)
            both("grid", sup, extramask=extramask, num=60)
            both("strewn", sup, over=far, extramask=extramask, num=60, ml=10)
    for kw in (dict(thscd1=0), dict(thscd1=300), dict(thscd1=300, thscd2=20.5), dict(thscd1=0, thscd2=100)):
        for blend in (False, True): both("cut", blend=blend, num=40, **kw)
    for kw in (dict(ml=0), dict(ml=float("nan")), dict(ml=1e39), dict(num=-1), dict(den=-1), dict(num=0, den=-1), dict(num=1, den=1000), dict(num=[1, 2]), dict(time=1),
               dict(thscd1=-1), dict(thscd2=101), dict(prefix="Other")):
        both("errors", **kw)
    # New frames so close to the next old one that it is taken instead of them, but for vectors that lead two frames ahead
    for delta in (1, 2): both("close", first=dict(delta=delta), num=24 * 1024, frames=[1, 2, 1021, 1022, 1023, 1024, 4095, 5119, 6143], ml=10)
    # As many frames as 32 bits can count, and more
    for num in (2**31, 2**33 - 1, 2**33, 2**36 + 48): both("many", num=num, frames=[0, 1, 2**20 + 1, 2**28 + 2**19 + 7, 2**31 - 2])
    # As few as there can be, and fewer
    for num in (4, 3): both("few", num=num, den=1)
    for kw in (dict(), dict(num=-1)): both("errors rate", of=keep(src.std.BlankClip(fpsnum=0, fpsden=1)), **kw)
    between_more(t, A, B, fmt, "FlowFPS", src, dict(num=60, ml=10))
    # Where 64 bits are too few
    for of, kw in ((2**32, dict(num=1, den=2**32)), (2**62 - 1, dict(num=0)), (2**40, dict(num=2**40, den=2**24 + 1)), (24, dict(num=2**62 + 1)), (1, dict(num=2**62 + 1))):
        both(f"from {of}", clip=src.std.AssumeFPS(fpsnum=of, fpsden=1), frames=[0], **kw)
    # The original does not notice it where it doubles the old rate.
    s = keep(A.Super(src, blksize=8, overlap=4, pad=16))
    t.refused(f"{fmt} FlowFPS from a rate that cannot be doubled", lambda: B.FlowFPS(src.std.AssumeFPS(fpsnum=2**62 + 1, fpsden=1), s, [A.Analyse(s, delta=d) for d in (1, -1)], num=0),
              "num or den is too large in combination with the input clip's framerate")


def between_more(t, A, B, fmt, f, src, kw):
    """What concerns the clips, and is the same for `FlowInter` and `FlowFPS`."""
    both = between(t, A, B, fmt, f, src)
    far = lambda s, v: dict(vectors=[strewn(v[0], 11), strewn(v[1], 12)])
    both("prefix", dict(prefix="Other"), dict(prefix="Other"), prefix="Other", **kw)
    both("scene change", of=keep(source(fmt, 64, 48, 3) + source(fmt, 64, 48, 3, seed=9)), **{**kw, "thscd1": 400})
    both("luma", first=dict(chroma=False), **kw)
    for delta in (4, 5, 9, 2**31 - 6, 2**31 - 5, 2**31 - 1): both("far", first=dict(delta=delta), **kw)
    both("other clip", clip=src.std.FlipVertical().std.SetFrameProps(mark=5), **kw)
    both("longer clips", over=lambda s, v: dict(clip=src[:3]), **kw)
    # Vectors that some frames lack: both ways have to be there, for the pixels as for what helps where they are covered
    for lack in itertools.product((0, 1), range(5)):
        def without(s, v):
            v = list(v)
            i, n = lack
            bare = emptied(v[i])
            v[i] = core.std.Splice([bare[k] if k == n else v[i][k] for k in range(v[i].num_frames)])
            return dict(vectors=v)
        both(f"without vectors {lack}", over=without, **kw)
    if fmt.endswith("S"):
        rough = lambda pel: lambda s, v: dict(clip=any_bits(src, 7), super=keep(A.Super(any_bits(src), blksize=8, overlap=4, pad=16, pel=pel)))
        # Where numbers of any size cancel out, the rounding decides what is left. With AVX-512 the original rounds in its own way.
        for pel in () if OTHER and not t.digest else (1, 2): both("wild", dict(pel=pel), over=lambda s, v: {**rough(pel)(s, v), **far(s, v)}, **kw)
        both("wild blend", over=rough(2), **{**kw, "thscd1": 0})
    both("errors clip", clip=src.resize.Point(64, 64), **kw)
    both("errors format", clip=src.std.ShufflePlanes(0, vs.GRAY) if "GRAY" not in fmt else src.resize.Point(format=vs.GRAY12), **kw)
    both("errors super", over=lambda s, v: dict(super=src), **kw)
    other = lambda: A.Super(src, blksize=8, overlap=4, pad=16, pel=1)
    both("errors other super", over=lambda s, v: dict(super=other()), **kw)
    n = src.num_frames
    # Each clip in turn is another from some frame on. Which error comes first is part of the behaviour.
    for cut in range(1, n):
        both(f"errors spliced super {cut}", over=lambda s, v: dict(super=s[:cut] + other()[cut:]), **kw)
        for i in (0, 1):
            def spliced(s, v, w):
                v = list(v)
                v[i] = v[i][:cut] + w(s)[cut:]
                return v
            both(f"errors spliced vectors {i} {cut}", over=lambda s, v: dict(vectors=spliced(s, v, lambda s: A.Analyse(s, overlap=0, delta=1 - 2 * i))), **kw)
            both(f"errors spliced all {i} {cut}", over=lambda s, v: dict(super=s[:cut] + other()[cut:], vectors=spliced(s, v, lambda s: A.Analyse(s, overlap=0, delta=1 - 2 * i))), **kw)
            both(f"errors wrong vectors {i} {cut}", over=lambda s, v: dict(vectors=spliced(s, v, lambda s: altered(A.Analyse(s, delta=1 - 2 * i), Vectors=lambda p: [2**30] * len(p["Vectors"])))), **kw)
    for name, pick in dict(swapped=lambda s, v: v[::-1], one=lambda s, v: v[:1], three=lambda s, v: v + v[:1], twice=lambda s, v: [v[0], v[0]], forward=lambda s, v: [v[1], v[1]],
                           plain=lambda s, v: [s, s], source=lambda s, v: [src, src], short=lambda s, v: [v[0], v[1][:3]], shorter=lambda s, v: [v[0][:3], v[1]],
                           apart=lambda s, v: [v[0], A.Analyse(s, delta=-2)], grids=lambda s, v: [v[0], A.Analyse(s, delta=-1, overlap=0)]).items():
        both(f"errors vectors {name}", over=lambda s, v: dict(vectors=pick(s, v)), **kw)
    both("errors short super", over=lambda s, v: dict(super=s[:3]), **kw)
    for props in (dict(DeltaFrame=0), dict(Levels=9), dict(NBlkX=0), dict(OverlapX=3), dict(Pel=1), dict(BlkSizeX=256, BlkSizeY=256, OverlapX=0, OverlapY=0)):
        both(f"altered {props}", over=lambda s, v: dict(vectors=[altered(x, **props) for x in v]), **kw)
        both(f"altered one {props}", over=lambda s, v: dict(vectors=[v[0], altered(v[1], **props)]), **kw)
    both("altered one to the lowest delta", over=lambda s, v: dict(vectors=[v[0], altered(v[1], DeltaFrame=-2**31)]), **kw)
    both("altered both to the lowest delta", over=lambda s, v: dict(vectors=[altered(x, DeltaFrame=-2**31) for x in v]), **kw)
    both("too few blocks", over=lambda s, v: dict(vectors=[fewer(x) for x in v]), **kw)
    both("too few blocks later", over=lambda s, v: dict(vectors=[v[0], v[1][:2] + fewer(v[1])[2:]]), **kw)


def test_crafted(t, A, B, fmt):
    """Super and vector clips that a script has changed in one place: nothing may be read that is not there."""
    src = source(fmt, 64, 48, 3)
    ssw, ssh, planes = src.format.subsampling_w, src.format.subsampling_h, src.format.num_planes
    sup = keep(A.Super(src, blksize=8, overlap=4, pad=16))
    vectors = [keep(A.Analyse(sup, delta=d)) for d in (1, -1)]
    def both(name, only, s=sup, v=vectors):
        for f, args in dict(Analyse=(s,), Recalculate=(s, v[:1]), Compensate=(src, s, v[0]), FlowInter=(src, s, v), SADMask=(v[0],), SCDetection=(src, v[0])).items():
            if f in only: t.case(f"{fmt} crafted {name} {f}", *(lambda X=X: getattr(X, f)(*args) for X in (A, B)), loose=f in ("Analyse", "Recalculate") and rounded(fmt, False), apart=fused(fmt))
    takes_super, takes_vectors = ("Analyse", "Recalculate", "FlowInter"), ("Recalculate", "Compensate", "FlowInter", "SADMask", "SCDetection")
    for prefix, clip in (("MVUtensilsSuper", sup), ("MVUtensilsAnalysis", vectors[0])):
        for k, x in clip.get_frame(0).props.items():
            if not k.startswith(prefix) or not isinstance(x, int): continue
            k = k[len(prefix):]
            for y in (x + 1, x - 1, 0, -1, None):
                # Told that it has no chroma, such a super clip crashes the original. And it wants all levels, the port those it needs.
                if clip is sup and (k == "Chroma" and not y and planes == 3 or (k, y) == ("Levels", x + 1)): continue
                if clip is sup: both(f"super {k}={y}", takes_super, s=altered(sup, prefix, **{k: y}))
                else: both(f"{k}={y}", takes_vectors, v=[altered(c, **{k: y}) for c in vectors])
    for k in ("Vectors", "SAD"):
        for name, change in dict(fewer=lambda x: x[:-1], more=lambda x: x + [0], no=lambda x: None).items():
            both(f"{name} {k}", takes_vectors, v=[altered(c, **{k: lambda p: change(list(p[k]))}) for c in vectors])
    # A picture of another size or format than the super clip was made from
    for name, clip in dict(wider=src.std.AddBorders(right=2), higher=src.std.AddBorders(bottom=2), narrower=src.std.Crop(right=2), lower=src.std.Crop(bottom=2),
                           deeper=src.resize.Point(format=src.format.replace(bits_per_sample=12, sample_type=vs.INTEGER).id)).items():
        for f, args in dict(Degrain1=vectors, Compensate=vectors[0], Flow=vectors[0], FlowInter=vectors).items():
            t.case(f"{fmt} crafted {name} source {f}", *(lambda X=X: getattr(X, f)(clip, sup, args) for X in (A, B)))
    blank = lambda w, h, f: core.std.BlankClip(width=w, height=h, format=f, length=1).get_frame(0)
    for level in ("Level0", "Level1"):
        old = sup.get_frame(0).props["MVUtensilsSuper" + level]
        old = [old] if planes == 1 else list(old)
        for i, f in enumerate(old):
            with_planes = lambda x: altered(sup, "MVUtensilsSuper", **{level: x})
            other = lambda w, h, form: with_planes(old[:i] + [blank(w, h, form)] + old[i + 1:])
            both(f"{level} without plane {i}", ("Analyse",), s=with_planes(old[:i] or None))
            both(f"{level} with a narrow plane {i}", ("Analyse",), s=other(f.width - 1, f.height, f.format.id))
            both(f"{level} with a low plane {i}", ("Analyse",), s=other(f.width, f.height - 1, f.format.id))
            # The original reads it as if it had the format of the others.
            t.refused(f"{fmt} crafted {level} with another format in plane {i}", lambda: B.Analyse(other(f.width, f.height, vs.GRAY16 if fmt.endswith("8") else vs.GRAY8)), "converted to another bit depth")
    # Padding of which chroma would have half a pixel
    for k, w, h in ("HPad", 15, 16), ("VPad", 16, 15):
        if planes == 1 or not (ssw if k == "HPad" else ssh): continue
        sizes = [(64 + 2 * w, 48 + 2 * h + 1)] + [((64 >> ssw) + 2 * (w >> ssw), (48 >> ssh) + 2 * (h >> ssh) + 1)] * 2
        both(f"super odd {k}", takes_super, s=altered(sup, "MVUtensilsSuper", Levels=1, Pel=1, HPad=w, VPad=h, Level0=[blank(*x, f.format.id) for x in sizes]))


def test_harsh(t, A, B, fmt):
    """Every filter on the largest contrasts there are, for every block size."""
    src = harsh(fmt, 160, 128, 4)
    for (blk, ov), pel in itertools.product(GRIDS + ((128, 0), ([128, 64], [64, 32])), (1, 2)):
        for satd in ((False, True) if blk != [16, 2] else (False,)):
            sup = dict(blksize=blk, overlap=ov, pel=pel, pad=16)
            s = [keep(X.Super(src, **sup)) for X in (A, B)]
            v = [[keep(X.Analyse(s[0], delta=d, satd=satd)) for d in (1, -1)] for X in (A, B)]
            name = f"{fmt} harsh {sup} satd={satd}"
            t.case(name + " Super", lambda: s[0], lambda: s[1])
            t.case(name + " Analyse", lambda: v[0], lambda: v[1], loose=rounded(fmt, satd))
            wide = dict(thsad=10**6, thscd1=16320)
            for f, args in (("Degrain1", (src, s[0], v[0])), ("Compensate", (src, s[0], v[0][0])), ("Recalculate", (s[0], v[0][0])), ("SADMask", (v[0][0],)), ("SCDetection", (src, v[0][0]))):
                kw = {k: x for k, x in wide.items() if f in ("Degrain1", "Compensate") or (k == "thscd1" and f == "SADMask")}
                t.case(f"{name} {f}", *(lambda X=X: getattr(X, f)(*args, **kw) for X in (A, B)), loose=f == "Recalculate" and rounded(fmt, False))


def goes_fast(fmt):
    """Whether `Super` takes a clip for the fast way."""
    return fmt.startswith(("GRAY", "YUV420")) and not fmt.endswith("S")


def askew(clip):
    """The same frames, but made by four threads, from the last to the first."""
    threads, core.num_threads = core.num_threads, 4
    frames = [f.result() for f in [clip.get_frame_async(i) for i in reversed(range(clip.num_frames))]][::-1]
    core.num_threads = threads
    return clip.std.BlankClip(keep=True).std.ModifyFrame(clip, lambda n, f: frames[n])


def spelled_out(vectors):
    """The same clip with the vectors of the fast way stored as all others are."""
    def spell(n, f):
        g, key = f.copy(), "MVUtensilsAnalysis"
        if key + "Field" in g.props:
            x, y, sad = np.split(np.asarray(g.props[key + "Field"][0]).astype(np.int64), 3)
            g.props[key + "Vectors"] = [int(v) for v in (np.uint16(x).astype(np.int16).astype(np.int64) & 0xFFFFFFFF | np.uint16(y).astype(np.int16).astype(np.int64) << 32).flat]
            g.props[key + "SAD"] = [int(v) for v in (sad * ((1 << f.format.bits_per_sample) - 1) // 255).flat]
            del g.props[key + "Field"]
        return g
    return keep(vectors.std.ModifyFrame(vectors, spell))


def test_fast(t, _, B, fmt):
    """The port's fast way against its old one: other pictures, but as good ones, and the same whoever asks for them, in any order."""
    # The other tests need no clips with chroma in all 16 bits.
    for f in (fmt, "YUV420P16") if fmt == "YUV420P10" else (fmt,): fast_as_good(t, B, f)


def fast_as_good(t, B, fmt):
    """The same for one format."""
    grid = dict(blksize=16, overlap=8)
    if not goes_fast(fmt):
        t.refused(f"{fmt} fast", lambda: B.Super(source(fmt, 64, 64, 1), **grid, fast=1), "fast needs a clip of 8 to 16 bits")
        return
    planes = 1 if "GRAY" in fmt else 3
    def both(name, size=(322, 242), radius=2, sup={}, first={}, **kw):
        n = 2 * radius + 2
        clip, truth = (source(fmt, *size, n, noise=x) for x in (3, 0))
        def found(fast): return B.Analyse(B.Super(clip, **grid, fast=fast, **sup), **{"delta": radius, **first})
        def made(fast):
            s = B.Super(clip, **grid, fast=fast, **sup)
            return B.Degrain(clip, s, B.AnalyseMany(s, radius=radius, **first), **kw)
        what = f"{fmt} fast {name} {size[0]}x{size[1]} {radius} {sup} {first} {kw}"
        t.case(what, lambda: made(0), lambda: made(1), truth=truth)
        t.case(what + " askew", lambda: made(1), lambda: askew(made(1)))
        # All that is stored, the vectors too.
        t.case(what + " vectors", lambda: found(1), lambda: askew(found(1)))
    for size in ((16, 16), (64, 64), (80, 48), (66, 130), (98, 50), (130, 66), (178, 98), (202, 154), (256, 256), (514, 130), (1022, 578), (2050, 98), (98, 2050)): both("size", size)
    for radius in (1, 2, 3, 4): both("radius", radius=radius)
    for kw in (dict(thsad=100), dict(thsad=2000), dict(thsad=[600, 200]), dict(thsad=[600, 0]), dict(thsad=[0, 600]), dict(thsad=0), dict(thsad=600, thsad2=100), dict(thsad=600, thsad2=0),
               dict(planes=0), dict(thscd1=1, thscd2=1.0), dict(weights=[1, 2, 3, 2, 1]), dict(weights=[1, 2, 0, 2, 1]), dict(weights=[0, 0, 1, 0, 0]), dict(weights=[0, 9, 1, 9, 0])) \
            + (() if planes == 1 else (dict(planes=1), dict(planes=2), dict(planes=[1, 2]), dict(planes=[0, 2], thsad=[600, 200]))):
        both("option", **kw)
    both("weights", radius=4, weights=[7, 7, 7, 7, 1, 7, 7, 7, 7])
    for first in (dict(mvlambda=0), dict(mvlambda=5000), dict(lsad=0), dict(chroma=0), dict(delta=2)): both("search", first=first)
    for pad in (2, [8, 32], 64): both("pad", sup=dict(pad=pad))

    src = source(fmt, 178, 98, 5)
    fast, slow = (keep(B.Super(src, **grid, fast=x)) for x in (1, 0))
    v = [keep(x) for x in B.AnalyseMany(fast, radius=2)]
    told = [spelled_out(x) for x in v]
    same = lambda name, make: t.case(f"{fmt} fast {name}", lambda: make(v), lambda: make(told))
    # These take vectors of any kind.
    for f in ("SADMask", "VectorLengthMask", "OcclusionMask"): same(f, lambda x: getattr(B, f)(x[0]))
    same("SCDetection", lambda x: B.SCDetection(src, x[0]))
    same("Recalculate", lambda x: B.Recalculate(slow, x[:2]))
    same("Degrain with an old super clip", lambda x: B.Degrain(src, slow, x))
    # `Degrain` counts the blocks of a scene change by itself, `SCDetection` as for all vectors: without those that it finds the result is the same.
    def uncut(vectors, **kw):
        found, none = B.SCDetection(src, vectors, **kw), emptied(vectors)
        return keep(vectors.std.FrameEval(lambda n, f: none if f.props.get("_SceneChangePrev", 0) or f.props.get("_SceneChangeNext", 0) else vectors, prop_src=found))
    for sad in (130, 200, 250, 300, 400, 800, 1600):
        for share in (0.0, 10.0, 25.0, 40.0, 50.0, 60.0, 90.0):
            kw = dict(thscd1=sad, thscd2=share)
            t.case(f"{fmt} fast scene change {kw}", lambda: B.Degrain(src, fast, [uncut(x, **kw) for x in v], thscd2=100.0), lambda: B.Degrain(src, fast, v, **kw))
    t.case(f"{fmt} fast with one centersuper", lambda: B.Degrain(src, fast, v), lambda: B.Degrain(src, fast, v, centersuper=fast))
    # A super clip of either kind made of one of the other: nothing of the old planes may stay behind.
    for x, one, other in ((0, slow, fast), (1, fast, slow)):
        t.cases += 1
        extra = set(B.Super(other, **grid, fast=x).get_frame(0).props) ^ set(one.get_frame(0).props)
        if extra:
            t.bad += 1
            print(f"DIFF {fmt} fast props of a Super of a super clip {x}: {sorted(extra)}", flush=True)
    for x in (0, 1): t.case(f"{fmt} fast Super of a super clip {x}", lambda: B.Degrain(src, *(lambda s: (s, B.AnalyseMany(s)))(B.Super(src, **grid, fast=x))), lambda: B.Degrain(src, *(lambda s: (s, B.AnalyseMany(s)))(B.Super(slow if x else fast, **grid, fast=x))))

    refused = lambda name, make, why: t.refused(f"{fmt} fast {name}", make, why)
    for kw in (dict(pel=1), dict(pel=4), dict(overlap=4), dict(blksize=8, overlap=4), dict(blksize=32, overlap=16)): refused(f"Super {kw}", lambda: B.Super(src, **{**grid, **kw}, fast=1), "fast needs")
    refused("Super with a pelclip", lambda: B.Super(src, **grid, fast=1, pelclip=src.resize.Point(2 * 178, 2 * 98)), "no use for pelclip")
    for w, h in ((16386, 32), (32, 16386)): refused(f"Super {w}x{h}", lambda: B.Super(core.std.BlankClip(src, width=w, height=h), **grid, fast=1), "up to 16384 pixels")
    refused("Analyse with satd", lambda: B.Analyse(fast, satd=1), "no satd")
    refused("Analyse of other blocks", lambda: B.Analyse(fast, blksize=16, overlap=4), "fast needs")
    refused("Degrain with a limit", lambda: B.Degrain(src, fast, v, limit=3), "no limit")
    refused("Degrain of radius 5", lambda: B.Degrain(src, fast, B.AnalyseMany(fast, radius=5)), "a radius of 4 at most")
    refused("Degrain with an old centersuper", lambda: B.Degrain(src, fast, v, centersuper=slow), "same Super arguments")
    refused("Degrain with vectors of an old search", lambda: B.Degrain(src, fast, B.AnalyseMany(slow)), "needs vectors that Analyse found in such a one")
    # Said when the filter is made, not only with its first frame.
    for f, args in dict(Recalculate=(v[:2],), Compensate=(v[0],), Flow=(v[0],), FlowInter=(v[:2],), FlowFPS=(v[:2],), FlowBlur=(v[:2],)).items():
        refused(f, lambda: (getattr(B, f)(*(() if f == "Recalculate" else (src,)), fast, *args), src)[1], "works with Analyse, AnalyseMany and Degrain only")
    # What a script has changed may be refused or change the result, but in the same way every time.
    for prefix, clip in (("MVUtensilsSuper", fast), ("MVUtensilsAnalysis", v[0])):
        for k, x in clip.get_frame(0).props.items():
            if not k.startswith(prefix) or not isinstance(x, int): continue
            for y in (x + 1, x - 1, 0, -1, None):
                other = altered(clip, prefix, **{k[len(prefix):]: y})
                make = (lambda: B.Degrain(src, other, B.AnalyseMany(other))) if clip is fast else (lambda: B.Degrain(src, fast, [other, v[1]]))
                t.case(f"{fmt} fast crafted {k}={y}", make, lambda: make() if t.digest else askew(make()))


def test_filters(t, A, B, fmt):
    """The same filters with the same arguments, but for those of Depan and the one that chooses the port's fast way."""
    a, b = ({f.name: (f.signature.removesuffix("fast:int:opt;"), f.return_signature) for f in X.functions() if "Depan" not in f.name} for X in (A, B))
    t.cases += 1
    if a != b:
        t.bad += 1
        print(f"DIFF {fmt} filters: {sorted(set(a.items()) ^ set(b.items()))}", flush=True)


TESTS = {k[5:]: v for k, v in list(globals().items()) if k.startswith("test_")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin", required=True)
    ap.add_argument("--only", default=",".join(TESTS)); ap.add_argument("--fmt", default=",".join(FORMATS))
    ap.add_argument("--tol", type=float, default=0.0); ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--digest", default="")
    a = ap.parse_args()
    core.num_threads = a.threads
    core.std.LoadPlugin(os.path.abspath(a.plugin))
    failed, sums, gcc = False, {}, not a.digest and fuses()
    if a.digest:
        os.makedirs(a.digest, exist_ok=True)
        sums = {fmt: open(os.path.join(a.digest, fmt + ".txt"), "w", encoding="utf-8", newline="\n") for fmt in a.fmt.split(",")}
    else:
        print(f"Tolerance for floats: {OTHER}. For masks with a gamma: {SINGLE}. For {' and '.join(FUSED)}: {gcc}.", flush=True)
    for name in a.only.split(","):
        for fmt in a.fmt.split(","):
            t = Report(a.tol if fmt.endswith("S") else 0.0, sums.get(fmt))
            if gcc and name in FUSED and fmt.endswith("S"): t.least = 1e-5
            start = time.time()
            TESTS[name](t, core.mvub if a.digest else core.mvu, core.mvub, fmt)
            # With all clips of the test gone no frame may be left, whether it was drawn or refused.
            gc.collect()
            # The threads of VapourSynth may be about to let go of the last one.
            late = time.time() + 5
            while core.used_cache_size > 0 and time.time() < late: time.sleep(0.001)
            if core.used_cache_size > 0:
                t.bad += 1
                print(f"DIFF {fmt} {name}: {core.used_cache_size} bytes of frames were never freed", flush=True)
            note = f", largest relative error {t.worst:.2e}" if fmt.endswith("S") else ""
            if t.farthest: note += f", {t.farthest:.2f} further from the truth at most"
            if t.passed: note += f", {t.passed} values within the tolerance"
            if not a.digest: print(f"{name:<12}{fmt:<11}{t.cases - t.bad:>5} of {t.cases} cases equal{note} ({time.time() - start:.1f} s)", flush=True)
            failed |= t.bad > 0
    sys.exit(failed)


if __name__ == "__main__":
    main()
