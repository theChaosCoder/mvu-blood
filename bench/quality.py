"""Picture quality of the port against the original on real clips (y4m, 4:2:0, 8 bits).

The first frames of every clip get noise, the same in every run. Both plugins denoise them, and both results are held against
the clean frames. "gain" is the port minus the original in dB: 0 means no loss. "alike" is the PSNR between the two results.
"others" is how many vectors are not the original's, and "far" how many of all are off by more than a pixel.
Usage: quality.py --plugin build/mvub.so --clips DIR [--noise 3] [--radius 2] [--frames 7] [--args blksize=8,overlap=4]
With --again blksize=8,overlap=4 both plugins search again with Recalculate, from the original's vectors.

https://media.xiph.org/video/derf/y4m has clips. Their first 72 MB are enough: curl -r 0-74700000 -O URL
"""
import argparse, glob, os
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import vapoursynth as vs

core = vs.core


def read(path, n):
    """The first `n` frames of a y4m file as lists of planes."""
    with open(path, "rb") as f:
        head = {t[:1]: t[1:] for t in f.readline().decode().split()[1:]}
        w, h = int(head["W"]), int(head["H"])
        y, c = w * h, (w // 2) * (h // 2)
        frames = []
        while len(frames) < n and f.readline().startswith(b"FRAME"):
            d = np.frombuffer(f.read(y + 2 * c), np.uint8)
            frames.append([d[:y].reshape(h, w), d[y:y + c].reshape(h // 2, w // 2), d[y + c:].reshape(h // 2, w // 2)])
    return frames


def clip(frames, fmt):
    h, w = frames[0][0].shape
    blank = core.std.BlankClip(width=w, height=h, format=fmt, length=1, keep=True)
    f = blank.format
    out = []
    for planes in frames:
        g = blank.get_frame(0).copy()
        for p, a in enumerate(planes):
            a = np.clip(a.astype(np.float32), 0, 255)
            if f.sample_type == vs.FLOAT: a = (a / 255 - (0.5 if p else 0)).astype(np.float32)
            else: a = np.rint(a * (1 << f.bits_per_sample - 8)).astype(np.uint8 if f.bits_per_sample == 8 else np.uint16)
            np.copyto(np.asarray(g[p]), a)
        out.append(core.std.ModifyFrame(blank, blank, lambda n, f, g=g: g))
    c = core.std.Splice(out)
    c.std.SetVideoCache(mode=1, fixedsize=1, maxsize=len(out) + 4, maxhistory=len(out) + 4)
    return c


def back(plane, f, p):
    """A result plane in the scale of 8 bits."""
    a = np.asarray(plane).astype(np.float32)
    return (a + (0.5 if p else 0)) * 255 if f.sample_type == vs.FLOAT else a / (1 << f.bits_per_sample - 8)


def db(error):
    return 99.0 if error <= 0 else 10 * np.log10(255 ** 2 / error)


def one(job):
    path, a = job
    core.num_threads = 1
    if not hasattr(core, "mvub"): core.std.LoadPlugin(os.path.abspath(a.plugin))
    clean = read(path, a.frames)
    rng = np.random.default_rng(7)
    noisy = clip([[p + rng.standard_normal(p.shape, np.float32) * a.noise for p in f] for f in clean], getattr(vs, a.fmt))
    numbers = lambda text: {k: int(v) for k, v in (x.split("=") for x in text.split(",") if x)}
    opt = numbers(a.args)
    grid = {"blksize": 16, "overlap": 8, **{k: opt.pop(k) for k in ("blksize", "overlap", "pel") if k in opt}}
    middle = range(a.radius, len(clean) - a.radius)
    out, sad, vec = {}, {}, {}
    for ns in ("mvu", "mvub"):
        m = getattr(core, ns)
        s = m.Super(noisy, **grid)
        v = (core.mvu if a.again else m).AnalyseMany(s, radius=a.radius, **opt)
        if a.again: v = m.Recalculate(s, v, **numbers(a.again))
        d = m.Degrain(noisy, s, v, thsad=a.thsad, thscd1=a.thscd1)
        out[ns] = [[back(f[p], noisy.format, p) for p in range(3)] for f in (d.get_frame(i) for i in middle)]
        vec[ns] = np.array([x.get_frame(i).props["MVUtensilsAnalysisVectors"] for x in v for i in middle], np.int64).ravel()
        sad[ns] = np.mean([np.mean(np.asarray(x.get_frame(i).props["MVUtensilsAnalysisSAD"], np.float64)) for x in v for i in middle])
    def error(a, b, p): return np.mean([np.mean((x[p] - y[p].astype(np.float32)) ** 2, dtype=np.float64) for x, y in zip(a, b)])
    truth = clean[a.radius:]
    psnr = {ns: [db(error(out[ns], truth, p)) for p in range(3)] for ns in out}
    alike = db(error(out["mvu"], out["mvub"], 0))
    most = max(np.abs(x[p] - y[p]).max() for x, y in zip(out["mvu"], out["mvub"]) for p in range(3))
    x, y = (np.array([v << 32 >> 32, v >> 32]) for v in vec.values())
    off = np.abs(x - y).max(0)
    return os.path.basename(path)[:22], psnr["mvu"], psnr["mvub"], alike, most, sad["mvu"], sad["mvub"], 100 * (off > 0).mean(), 100 * (off > grid.get("pel", 2)).mean()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin", required=True); ap.add_argument("--clips", required=True)
    ap.add_argument("--noise", type=float, default=3); ap.add_argument("--radius", type=int, default=2); ap.add_argument("--frames", type=int, default=7)
    ap.add_argument("--thsad", type=int, default=600); ap.add_argument("--thscd1", type=int, default=1200); ap.add_argument("--fmt", default="YUV420P8"); ap.add_argument("--args", default=""); ap.add_argument("--again", default="")
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    print(f"{a.fmt}, noise {a.noise}, radius {a.radius}, thsad {a.thsad} {a.args}{' again ' * bool(a.again)}{a.again}")
    print(f"{'clip':24s}{'original Y':>11s}{'gain Y':>9s}{'gain U':>9s}{'gain V':>9s}{'alike Y':>9s}{'max diff':>9s}{'mean SAD':>10s}{'port':>9s}{'others':>9s}{'far':>8s}")
    rows = []
    with ProcessPoolExecutor(a.jobs) as pool:
        for name, x, y, alike, most, sa, sb, others, far in pool.map(one, [(p, a) for p in sorted(glob.glob(a.clips + "/*.y4m"))]):
            rows.append([y[p] - x[p] for p in range(3)] + [100 * (sb / sa - 1), others, far])
            r = rows[-1]
            print(f"{name:24s}{x[0]:11.3f}{r[0]:+9.4f}{r[1]:+9.4f}{r[2]:+9.4f}{alike:9.1f}{most:9.2f}{sa:10.1f}{r[3]:+8.2f}%{others:8.1f}%{far:7.1f}%", flush=True)
    m = np.mean(rows, 0)
    print(f"{'mean':24s}{'':11s}{m[0]:+9.4f}{m[1]:+9.4f}{m[2]:+9.4f}{'':28s}{m[3]:+8.2f}%{m[4]:8.1f}%{m[5]:7.1f}%")


if __name__ == "__main__":
    main()
