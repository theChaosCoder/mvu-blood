"""Compares the port with the original plugin, frame by frame and property by property.

Integer formats must match bit for bit; float results may differ by --tol (relative). Float SATD adds its coefficients
in another order than the original, so there a few blocks may even settle on another vector.
Usage: compare.py --plugin build/mvub.so [--only super,analyse] [--fmt YUV420P8,...]
"""
import argparse, itertools, sys, time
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


def source(fmt, w, h, n, seed=3):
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
        return img + rng.standard_normal(img.shape, np.float32) * 2 + 128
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


class Report:
    def __init__(self, tol):
        self.tol, self.cases, self.bad, self.worst = tol, 0, 0, 0.0
        self.loose = False

    def values(self, what, a, b):
        """Differences between two arrays, as text, or None."""
        a, b = np.asarray(a), np.asarray(b)
        if a.shape != b.shape or a.dtype != b.dtype:
            return f"{what}: {a.shape} {a.dtype} against {b.shape} {b.dtype}"
        if self.loose:
            wrong = np.abs(a.astype(np.float64) - b) > 1e-5 * np.abs(a)
            if wrong.mean() <= 0.02: return None
        elif a.dtype != np.float32 and a.dtype != np.float64:
            wrong = a != b
        else:
            with np.errstate(invalid="ignore"): err = np.abs(a.astype(np.float64) - b) / np.maximum(1e-3, np.abs(a))
            err[(a == b) | (np.isnan(a) & np.isnan(b))] = 0
            self.worst = max(self.worst, float(np.nanmax(err, initial=0)))
            wrong = ~(err <= self.tol)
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
            va, vb = a.props[k], b.props[k]
            if isinstance(va, vs.VideoFrame): va, vb = [va], [vb]
            if isinstance(va, (list, tuple)) and va and isinstance(va[0], vs.VideoFrame):
                if len(va) != len(vb): return f"{what} {k}: {len(va)} against {len(vb)} frames"
                for i, (x, y) in enumerate(zip(va, vb)):
                    # The spare line below level 0 is never written.
                    h = x.height - (1 if k.endswith("SuperLevel0") else 0)
                    if x.height != y.height: return f"{what} {k}[{i}]: heights differ"
                    r = self.values(f"{what} {k}[{i}]", np.asarray(x[0])[:h], np.asarray(y[0])[:h])
                    if r: return r
            else:
                r = self.values(f"{what} {k}", va, vb)
                if r: return r
        return None

    def case(self, name, make_a, make_b, frames=None, loose=False):
        """Both plugins must give the same frames, or the same error."""
        self.cases += 1
        self.loose = loose
        def run(make):
            try:
                c = make()
                clips = c if isinstance(c, list) else [c]
                return [c.get_frame(i) for c in clips for i in (frames if frames is not None else range(c.num_frames))]
            except vs.Error as e:
                return str(e)
        a, b = run(make_a), run(make_b)
        if isinstance(a, str) or isinstance(b, str):
            r = None if a == b else f"{a if isinstance(a, str) else 'works'} | {b if isinstance(b, str) else 'works'}"
        else:
            r = f"{len(a)} against {len(b)} frames" if len(a) != len(b) else None
            for i, (x, y) in enumerate(zip(a, b)):
                r = r or self.frames(f"frame {i}", x, y)
        if r:
            self.bad += 1
            if self.bad <= 25: print(f"DIFF {name}: {r}", flush=True)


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
    for pel, sharp in itertools.product((2, 4), (1, 2)):
        # So little that the filters' special cases at the border show.
        both("narrow", blksize=8, overlap=4, pad=2, pel=pel, sharp=sharp)
    both("onelevel", blksize=8, overlap=0, onelevel=True)
    for pel in (2, 4):
        both("pelclip", blksize=8, overlap=4, pel=pel, pelclip=src.resize.Bicubic(size[0] * pel, size[1] * pel))
    both("prefix", blksize=8, overlap=4, prefix="Other")
    for kw in (dict(pad=0), dict(pad=[1, 2, 3]), dict(pel=3), dict(sharp=3), dict(rfilter=-1), dict(blksize=5), dict(overlap=5), dict(overlap=-2),
               dict(overlap=1), dict(pad=3), dict(pelclip=src), dict(pelclip=src, pel=1)):
        both("errors", **{"blksize": 8, "overlap": 4, **kw})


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
               loose=fmt.endswith("S") and "satd" in kw)
    for kw in SEARCHES:
        both("search", **kw)
    for pel, kw in itertools.product((1, 2, 4), (dict(), dict(chroma=False), dict(satd=True), dict(trymany=1), dict(trymany=2), dict(delta=-1), dict(delta=2))):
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
    both("many", many=True, radius=2)
    both("many", many=True, radius=1, delta=2, levels=1)
    for kw in (dict(pelsearch=0), dict(mvlambda=-1), dict(search=6), dict(trymany=3), dict(plevel=3), dict(pnew=257), dict(pzero=-1), dict(pglobal=300),
               dict(delta=0), dict(levels=9), dict(levels=-9), dict(blksize=128, overlap=0), dict(blksize=7), dict(blksize=[8, 8, 8]), dict(prefix="Other"),
               dict(blksize=[16, 2], satd=True)):
        both("errors", **kw)
    both("errors", dict(onelevel=True), levels=2)
    for kw in (dict(radius=0), dict(delta=-1), dict(radius=2, search=7)):
        both("errors", many=True, **kw)


def test_recalculate(t, A, B, fmt):
    src = source(fmt, *even(fmt), 3)
    def both(name, sup={}, new={}, first={}, clips=1, clip=src, **kw):
        s = keep(A.Super(clip, **{"blksize": 8, "overlap": 4, "pad": 16, **sup}))
        v = keep(A.Analyse(s, **first))
        r = keep(A.Super(clip, **{"blksize": 8, "overlap": 4, "pad": 16, **sup, **new})) if new else s
        t.case(f"{fmt} Recalculate {name} {sup} {new} {first} {kw}", *(lambda X=X: X.Recalculate(r, [v] * clips, **kw) for X in (A, B)),
               loose=fmt.endswith("S") and bool(kw.get("satd")))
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
    for kw in (dict(thsad=0), dict(thsad=100000), dict(chroma=False), dict(mvlambda=0), dict(mvlambda=9000), dict(pnew=0), dict(pnew=200), dict(meander=False)):
        both("option", **kw)
    both("delta", first=dict(delta=-2))
    both("luma", first=dict(chroma=False))
    both("several", clips=3, thsad=10)
    for kw in (dict(mvlambda=-1), dict(search=-1), dict(pnew=-1), dict(blksize=9), dict(overlap=7), dict(blksize=[16, 2], satd=1), dict(blksize=128, overlap=0), dict(prefix="Other")):
        both("errors", **kw)
    both("errors", clips=2, search=9)
    s = keep(A.Super(src, blksize=8, overlap=4, pad=32))
    v = keep(A.Analyse(s))
    for what, vec in (("no vectors", s), ("short", v[:2]), ("no first", v[1:] + v[:1]), ("spliced", v[:2] + s[2]), ("mixed", v[:1] + keep(A.Analyse(s, overlap=0))[1:])):
        t.case(f"{fmt} Recalculate {what}", *(lambda X=X, z=z: X.Recalculate(s, vec) for X, z in ((A, 0), (B, 0))))


GRIDS = ((4, 0), (4, 2), ([8, 4], [2, 2]), (8, 0), (8, 4), ([16, 2], [4, 0]), ([16, 8], [0, 4]), (16, 0), (16, 8), ([32, 16], 8), (32, 16), ([64, 32], [16, 0]), (64, 32),
         ([128, 64], 0), (128, 64))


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
    for kw in (dict(), dict(thsad=0), dict(thsad=-5), dict(thsad=[800, 300]), dict(thsad=900, limit=3), dict(thsad=5000, limit=[2, 0.4]), dict(thsad=5000, limit=0.01),
               dict(thsad=900, limit=300), dict(thsad=900, limit=float("nan")), dict(planes=0), dict(thscd1=0), dict(thscd1=50, thscd2=100), dict(thscd1=300, thscd2=20.5),
               dict(thscd2=0), dict(weights=[1, 2, 3, 4, 5]), dict(weights=[0, 0, 0, 0, 0]), dict(weights=[1, 0, 0, 3, 1]), dict(weights=[0, 7, 1, 0, 0])) \
            + (() if gray else (dict(planes=[1, 2]), dict(planes=[2, 0], thsad=[500, 501]), dict(thsad=[500, 2000], limit=[5, 1]))):
        both("option", 2, **{"thscd1": 1500, **kw})
    for limit in (0.02, 1, 7):
        both("wild limit", 2, dict(pel=1), clip=wild(src), over=lambda s, v: dict(super=keep(A.Super(wild(src), pad=16, blksize=8, overlap=4, pel=1))), thsad=900, thscd1=2000, limit=limit)
    both("luma", first=dict(chroma=False), thsad=900)
    both("delta", first=dict(delta=2), thsad=900, thscd1=2000)
    both("satd", first=dict(satd=True), thsad=900)
    both("other clip", clip=src.std.FlipVertical(), thsad=900, planes=0)
    for one in (False, True):
        both("centersuper", thsad=2000, over=lambda s, v: dict(centersuper=keep(A.Super(src.std.FlipHorizontal(), blksize=8, overlap=4, pad=16, onelevel=one))))
    for kw in (dict(planes=3), dict(planes=[0, 0]), dict(planes=-1), dict(limit=0), dict(limit=-1), dict(limit=[1, 2, 3]), dict(thsad=[1, 2, 3]), dict(thsad=2**31 - 1),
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
    both("far", first=dict(delta=9))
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
            t.case(f"{fmt} {f} {name} {sup} {first} {kw}", *(lambda X=X: getattr(X, f)(v, **{"thscd1": 9000, **kw}) for X in (A, B)))
    for blk, ov in GRIDS:
        both("grid", dict(blksize=blk, overlap=ov), ml=20)
    for pel, delta, time in itertools.product((1, 2, 4), (-1, 1, 2), (0, 40, 100)):
        both("time", dict(pel=pel), dict(delta=delta), time=time, ml=30)
    for ml, gamma in itertools.product((0.5, 7, 100, 3000), (0, 0.5, 1, 1.7, 2, 5)):
        both("gamma", ml=ml, gamma=gamma)
    for kw in (dict(), dict(scval=3.5), dict(scval=0.4), dict(scval=-0.6), dict(scval=-0.4), dict(scval=255), dict(scval=256), dict(scval=65536), dict(scval=float("nan")), dict(scval=float("inf"))):
        both("blank", thscd1=0, **kw)
    for kw in (dict(ml=0), dict(ml=-1), dict(ml=float("nan")), dict(ml=1e-30), dict(gamma=-1), dict(gamma=float("inf")), dict(gamma=200), dict(time=-1), dict(time=101), dict(thscd1=-1),
               dict(thscd1=300, thscd2=30), dict(thscd2=101), dict(prefix="Other")):
        both("option", **kw)
    both("satd", first=dict(satd=True))
    both("luma", first=dict(chroma=False))
    both("far", first=dict(delta=9))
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


def test_harsh(t, A, B, fmt):
    """Every filter on the largest contrasts there are, for every block size."""
    src = harsh(fmt, 160, 128, 4)
    for (blk, ov), pel in itertools.product(GRIDS + ((128, 0), ([128, 64], [64, 32])), (1, 2)):
        for satd in ((False, True) if blk != [16, 2] else (False,)):
            sup = dict(blksize=blk, overlap=ov, pel=pel, pad=16)
            s = [keep(X.Super(src, **sup)) for X in (A, B)]
            v = [[keep(X.Analyse(s[0], delta=d, satd=satd)) for d in (1, -1)] for X in (A, B)]
            name = f"{fmt} harsh {sup} satd={satd}"
            loose = satd and fmt.endswith("S")
            t.case(name + " Super", lambda: s[0], lambda: s[1])
            t.case(name + " Analyse", lambda: v[0], lambda: v[1], loose=loose)
            wide = dict(thsad=10**6, thscd1=16320)
            for f, args in (("Degrain1", (src, s[0], v[0])), ("Compensate", (src, s[0], v[0][0])), ("Recalculate", (s[0], v[0][0])), ("SADMask", (v[0][0],)), ("SCDetection", (src, v[0][0]))):
                kw = {k: x for k, x in wide.items() if f in ("Degrain1", "Compensate") or (k == "thscd1" and f == "SADMask")}
                t.case(f"{name} {f}", *(lambda X=X: getattr(X, f)(*args, **kw) for X in (A, B)))


TESTS = {k[5:]: v for k, v in list(globals().items()) if k.startswith("test_")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin", required=True)
    ap.add_argument("--only", default=",".join(TESTS)); ap.add_argument("--fmt", default=",".join(FORMATS))
    ap.add_argument("--tol", type=float, default=0.0); ap.add_argument("--threads", type=int, default=1)
    a = ap.parse_args()
    core.num_threads = a.threads
    core.std.LoadPlugin(a.plugin)
    failed = False
    for name in a.only.split(","):
        for fmt in a.fmt.split(","):
            t = Report(a.tol if fmt.endswith("S") else 0.0)
            start = time.time()
            TESTS[name](t, core.mvu, core.mvub, fmt)
            note = f", largest relative error {t.worst:.2e}" if fmt.endswith("S") else ""
            print(f"{name:<12}{fmt:<11}{t.cases - t.bad:>5} of {t.cases} cases equal{note} ({time.time() - start:.1f} s)", flush=True)
            failed |= t.bad > 0
    sys.exit(failed)


if __name__ == "__main__":
    main()
