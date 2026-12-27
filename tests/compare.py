"""Compares the port with the original plugin, frame by frame and property by property.

Integer formats must match bit for bit; float results may differ by --tol (relative).
Usage: compare.py --plugin build/mvub.so [--only super,analyse] [--fmt YUV420P8,...]
"""
import argparse, itertools, sys, time
import numpy as np
import vapoursynth as vs

core = vs.core
FORMATS = ["GRAY8", "YUV420P8", "YUV422P8", "YUV440P8", "YUV444P8", "YUV420P10", "YUV444P16", "GRAY16", "YUV420PS", "YUV444PS"]


def source(fmt, w, h, n, seed=3):
    """A textured background and a foreground object, moving differently, with some noise."""
    f = core.get_video_format(getattr(vs, fmt))
    rng = np.random.default_rng(seed)
    blank = core.std.BlankClip(width=w, height=h, format=f.id, length=1, keep=True)
    peak = (1 << f.bits_per_sample) - 1
    dtype = {1: np.uint8, 2: np.uint16, 4: np.float32}[f.bytes_per_sample]
    tex = []
    for p in range(f.num_planes):
        img = np.zeros((h + 8 * n + 64, w + 12 * n + 64), np.float32)
        for step, amp in ((32, 45), (8, 30), (2, 14)):
            g = rng.standard_normal((img.shape[0] // step + 2, img.shape[1] // step + 2)).astype(np.float32)
            img += amp * np.kron(g, np.ones((step, step), np.float32))[:img.shape[0], :img.shape[1]]
        tex.append(img)
    clips = []
    for i in range(n):
        frame = blank.get_frame(0).copy()
        for p in range(f.num_planes):
            a = np.asarray(frame[p])
            sx, sy = (f.subsampling_w, f.subsampling_h) if p else (0, 0)
            ph, pw = a.shape
            img = tex[p][(4 * i) >> sy:, (7 * i) >> sx:][:ph, :pw].copy()
            y, x = (20 + 3 * i) >> sy, (30 + 11 * i) >> sx
            img[y:y + ph // 3, x:x + pw // 4] = tex[p][-(ph // 3):, -(pw // 4):][:max(0, ph - y), :max(0, pw - x)][:ph // 3, :pw // 4]
            img = np.clip(img + rng.standard_normal(img.shape, np.float32) * 2 + 128, 0, 255)
            if f.sample_type == vs.FLOAT:
                img = img / 255 - (0.5 if p else 0)
            else:
                img = np.rint(img * (peak / 255))
            np.copyto(a, img.astype(dtype))
        clips.append(core.std.ModifyFrame(blank, blank, lambda n, f, fr=frame: fr))
    return keep(core.std.Splice(clips))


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

    def values(self, what, a, b):
        """Differences between two arrays, as text, or None."""
        a, b = np.asarray(a), np.asarray(b)
        if a.shape != b.shape or a.dtype != b.dtype:
            return f"{what}: {a.shape} {a.dtype} against {b.shape} {b.dtype}"
        if a.dtype != np.float32 and a.dtype != np.float64:
            wrong = a != b
        else:
            err = np.abs(a.astype(np.float64) - b) / np.maximum(1e-3, np.abs(a))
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

    def case(self, name, make_a, make_b, frames=None):
        """Both plugins must give the same frames, or the same error."""
        self.cases += 1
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
    size = (118, 86) if "420" in fmt or "422" in fmt or "440" in fmt else (117, 85)
    src = source(fmt, *size, 2)
    both = lambda name, **kw: t.case(f"{fmt} Super {name} {kw if 'pelclip' not in kw else ''}", lambda: A.Super(src, **kw), lambda: B.Super(src, **kw))
    for pel, sharp in itertools.product((1, 2, 4), (0, 1, 2)):
        both("sharp", blksize=8, overlap=4, pel=pel, sharp=sharp)
    for rf in (0, 1, 2):
        both("rfilter", blksize=16, overlap=[8, 4], pad=[12, 6], pel=1, rfilter=rf)
    for blk, ov in (([8, 4], [2, 2]), (4, 0), ([16, 2], 0), (32, 8), ([64, 32], 16), (128, 64)):
        both("grid", blksize=blk, overlap=ov, pel=2)
    both("onelevel", blksize=8, overlap=0, onelevel=True)
    for pel in (2, 4):
        both("pelclip", blksize=8, overlap=4, pel=pel, pelclip=src.resize.Bicubic(size[0] * pel, size[1] * pel))
    both("prefix", blksize=8, overlap=4, prefix="Other")
    for kw in (dict(pad=0), dict(pad=[1, 2, 3]), dict(pel=3), dict(sharp=3), dict(rfilter=-1), dict(blksize=5), dict(overlap=5), dict(overlap=-2),
               dict(overlap=1), dict(pad=3), dict(pelclip=src), dict(pelclip=src, pel=1)):
        both("errors", **{"blksize": 8, "overlap": 4, **kw})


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
