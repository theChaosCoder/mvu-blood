"""Isolated per-filter throughput for an MVUtensils-compatible plugin namespace.

Every input of the filter under test is rendered into a forced cache first, so
only the filter itself is timed. Each case is repeated and the best run counts.
"""
import argparse, json, os, time
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # its idle threads would compete with the filter
import numpy as np
import vapoursynth as vs

core = vs.core

def texture(rng, h, w):
    img = np.zeros((h, w), np.float32)
    for step, amp in ((64, 50), (16, 28), (4, 16), (1, 5)):
        g = rng.standard_normal((h // step + 2, w // step + 2)).astype(np.float32)
        img += amp * np.kron(g, np.ones((step, step), np.float32))[:h, :w]
    return img

def make_source(w, h, n, fmt, seed=1):
    f = core.get_video_format(fmt)
    rng = np.random.default_rng(seed)
    planes = []
    for p in range(f.num_planes):
        pw = w >> (f.subsampling_w if p else 0); ph = h >> (f.subsampling_h if p else 0)
        planes.append((texture(rng, ph + 4 * n + 32, pw + 6 * n + 32) * (0.4 if p else 1.0),
                       texture(rng, ph // 4, pw // 4) * (0.4 if p else 1.0)))
    peak = (1 << f.bits_per_sample) - 1
    dtype = {1: np.uint8, 2: np.uint16, 4: np.float32}[f.bytes_per_sample]
    blank = core.std.BlankClip(width=w, height=h, format=fmt, length=1, keep=True)
    clips = []
    for i in range(n):
        frame = blank.get_frame(0).copy()
        for p, (bg, fg) in enumerate(planes):
            sx = f.subsampling_w if p else 0; sy = f.subsampling_h if p else 0
            ph, pw = h >> sy, w >> sx
            ox, oy = (6 * i) >> sx, (2 * i) >> sy
            img = bg[oy:oy + ph, ox:ox + pw].copy()
            fx, fy = (200 + 10 * i) >> sx, (150 + 4 * i) >> sy
            fh = min(fg.shape[0], ph - fy); fw = min(fg.shape[1], pw - fx)
            img[fy:fy + fh, fx:fx + fw] = fg[:fh, :fw]
            img += rng.standard_normal(img.shape, np.float32) * 3 + 128
            img = np.clip(img, 0, 255)
            if f.sample_type == vs.FLOAT:
                img = img / 255 - (0.5 if p else 0)
            else:
                img = np.rint(img * (peak / 255))
            np.copyto(np.asarray(frame[p]), img.astype(dtype))
        clips.append(core.std.ModifyFrame(blank, blank, lambda n, f, fr=frame: fr))
    return pin(core.std.Splice(clips))

def pin(node):
    node.std.SetVideoCache(mode=1, fixedsize=1, maxsize=node.num_frames + 8, maxhistory=node.num_frames + 8)
    for fr in node.frames(close=True): pass
    return node

def timed(make, repeats):
    """The shortest time, and how many frames a single clip had."""
    best = None
    for _ in range(repeats):
        node = make()
        nodes = node if isinstance(node, list) else [node]
        for x in nodes: x.std.SetVideoCache(mode=0)
        t = time.perf_counter()
        for x in nodes:
            for fr in x.frames(close=True): pass
        dt = time.perf_counter() - t
        best = dt if best is None else min(best, dt)
    return best, None if isinstance(node, list) else node.num_frames

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ns", default="mvu"); ap.add_argument("--plugin")
    ap.add_argument("--inputs", default="mvu", help="namespace that renders the inputs of the filter under test")
    ap.add_argument("--threads", type=int, default=1); ap.add_argument("--frames", type=int, default=16)
    ap.add_argument("--fmt", default="YUV420P8"); ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--repeats", type=int, default=2); ap.add_argument("--cases", default=""); ap.add_argument("--json")
    ap.add_argument("--clip", help="y4m file to take the pictures from, 4:2:0 with 8 bits")
    a = ap.parse_args()
    core.num_threads = a.threads
    if a.plugin: core.std.LoadPlugin(a.plugin)
    m = getattr(core, a.ns)
    if a.clip:
        import quality
        src = pin(quality.clip(quality.read(a.clip, a.frames), getattr(vs, a.fmt)))
    else: src = make_source(*map(int, a.size.split("x")), a.frames, getattr(vs, a.fmt))
    kw = dict(blksize=16, overlap=8)
    given = getattr(core, a.inputs)
    sup = pin(given.Super(src, **kw)); one = pin(given.Super(src, onelevel=True, **kw))
    vec = [pin(v) for v in given.AnalyseMany(sup, radius=2)]
    cases = {
        "Super pel2": lambda: m.Super(src, **kw),
        "Super pel1 onelevel": lambda: m.Super(src, pel=1, onelevel=True, **kw),
        "Analyse 16/8": lambda: m.Analyse(sup),
        "Analyse 8/4 satd": lambda: m.Analyse(sup, blksize=8, overlap=4, satd=True),
        "Recalculate 8/4": lambda: m.Recalculate(one, vec[0], blksize=8, overlap=4),
        "Degrain r1": lambda: m.Degrain(src, one, vec[:2]),
        "Degrain r2": lambda: m.Degrain(src, one, vec),
        "Compensate": lambda: m.Compensate(src, one, vec[0]),
        "Flow": lambda: m.Flow(src, one, vec[0]),
        "FlowBlur": lambda: m.FlowBlur(src, one, vec[:2]),
        "FlowInter": lambda: m.FlowInter(src, one, vec[:2]),
        "FlowFPS": lambda: m.FlowFPS(src, one, vec[:2], num=60),
        "SADMask": lambda: m.SADMask(vec[0]),
        "SCDetection": lambda: m.SCDetection(src, vec[0]),
        "Pipeline r2": lambda: (lambda s: m.Degrain(src, s, m.AnalyseMany(s, radius=2)))(m.Super(src, **kw)),
    }
    want = [c for c in a.cases.split(",") if c]
    res = {}
    for name, make in cases.items():
        if want and not any(x in name for x in want): continue
        try:
            dt, frames = timed(make, a.repeats); frames = frames or a.frames; res[name] = frames / dt
            print(f"{a.fmt:>10} t={a.threads} {name:<22}{frames / dt:9.2f} fps {dt / frames * 1000:9.2f} ms/frame", flush=True)
        except vs.Error as e:
            res[name] = None; print(f"{name}: {e}", flush=True)
    if a.json: json.dump(res, open(a.json, "w"), indent=1)

main()
