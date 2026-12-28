"""Original against port on a real video: the same results? and how fast? Needs BestSource: pip install vapoursynth-bestsource

Usage: video.py VIDEO NAME=PLUGIN.so [NAME=PLUGIN.so ...] [--at 10,50,90] [--frames 40] [--threads 1,12] [--rounds 3] [--cases Denoise]
                [--through 500]
Takes FRAMES pictures from each place AT, in percent of the video. They are decoded beforehand, so that only the filters are
timed. Then THROUGH pictures from the first place go straight from the file through the usual denoiser, decoding included.
Every plugin is timed in a process of its own, in turn, and the best round counts. "equal" means every pixel, vector and SAD
of every frame; otherwise the PSNR against the original's result is given.
"""
import argparse, json, os, subprocess, sys, tempfile, time
import numpy as np
import vapoursynth as vs

core = vs.core


def cases(m, fps):
    """What to make of a clip, by name, with the filters of `m`."""
    def vectors(c, r, blksize=16, overlap=8):
        s = m.Super(c, blksize=blksize, overlap=overlap)
        return s, m.AnalyseMany(s, radius=r)
    def denoise(r, **grid):
        def make(c):
            s, v = vectors(c, r, **grid)
            return m.Degrain(c, s, v)
        return make
    def refined(c):
        s, v = vectors(c, 2)
        return m.Degrain(c, s, m.Recalculate(s, v, blksize=8, overlap=4))
    def moved(f, both=True, **kw):
        def make(c):
            s, v = vectors(c, 1)
            return getattr(m, f)(c, s, v if both else v[0], **kw)
        return make
    return {
        "Denoise radius 1": denoise(1), "Denoise radius 2": denoise(2), "Denoise radius 3": denoise(3), "Denoise radius 2, blocks of 8x8": denoise(2, blksize=8, overlap=4),
        "Denoise radius 2, Recalculate": refined, "Compensate": moved("Compensate", False), "FlowFPS to twice the rate": moved("FlowFPS", num=2 * fps.numerator, den=fps.denominator),
        "FlowBlur": moved("FlowBlur"), "Vectors alone": lambda c: vectors(c, 1)[1][0],
    }


def source(a):
    c = core.bs.VideoSource(a.video, cachemode=2, cachepath=a.index)
    return c if c.fps else c.std.AssumeFPS(fpsnum=24000, fpsden=1001)


def stretch(c, a, percent, n):
    first = min(int(c.num_frames * percent / 100), max(0, c.num_frames - n))
    return c[first:first + n]


def places(c, a):
    """The pictures from all places, decoded."""
    out = [stretch(c, a, float(x), a.frames) for x in a.at.split(",")]
    for x in out:
        x.std.SetVideoCache(mode=1, fixedsize=1, maxsize=x.num_frames + 8, maxhistory=x.num_frames + 8)
        for f in x.frames(close=True): pass
    return out


def compare(nodes, others, fmt):
    """The outcome for two lists of clips, as text."""
    n, alike, error, off, size, worst = 0, True, 0.0, 0, 0, 0.0
    for x, y in zip(nodes, others):
        if x.num_frames != y.num_frames: return f"{y.num_frames} frames instead of {x.num_frames}"
        for f, g in zip(x.frames(close=True), y.frames(close=True)):
            n += 1
            for k in set(f.props) | set(g.props):
                if isinstance(f.props.get(k), (int, float, list, bytes)) and "Super" not in k: alike &= f.props[k] == g.props.get(k)
            for p in range(f.format.num_planes):
                a, b = np.asarray(f[p]), np.asarray(g[p])
                size += a.size
                if np.array_equal(a, b): continue
                d = np.abs(a.astype(np.float64) - b)
                error += (d ** 2).sum(); off += np.count_nonzero(d); worst = max(worst, d.max())
    if not off: return f"equal, {n} frames" if alike else f"other vectors, {n} frames"
    peak = (1 << fmt.bits_per_sample) - 1 if fmt.sample_type == vs.INTEGER else 1
    return f"{10 * np.log10(peak ** 2 * size / error):.1f} dB, {100 * off / size:.1f} % of samples differ, by {worst:g} at most"


def fps_of(nodes):
    for x in nodes: x.std.SetVideoCache(mode=0)
    start = time.perf_counter(); n = 0
    for x in nodes:
        for f in x.frames(close=True): n += 1
    return n / (time.perf_counter() - start)


def child(a, what, plugin, threads, names):
    core.num_threads = threads
    if plugin: core.std.LoadPlugin(plugin)
    c = source(a)
    if what == "about":
        p = c.get_frame(0).props
        return dict(names=list(cases(core.mvu, c.fps)), text=f"{c.width}x{c.height} {c.format.name}, {float(c.fps):.3f} fps, {c.num_frames} frames, " + ", ".join(f"{k} {p[k]}" for k in ("_FieldBased", "_Matrix", "_Transfer", "_ColorRange", "_Range") if k in p))
    port = core.mvub if plugin else core.mvu
    if what == "through":
        c = stretch(c, a, float(a.at.split(",")[0]), a.through); old, new = (cases(m, c.fps)[names[0]] for m in (core.mvu, port))
        return fps_of([new(c) if names[1:] else c]) if threads else compare([old(c)], [new(c)], c.format)
    clips = places(c, a); old, new = cases(core.mvu, c.fps), cases(port, c.fps)
    if what == "same": return {x: compare([old[x](y) for y in clips], [new[x](y) for y in clips], c.format) for x in names}
    return {x: fps_of([new[x](y) for y in clips]) for x in names}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("ports", nargs="+"); ap.add_argument("--at", default="10,50,90"); ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--threads", default=f"1,{os.cpu_count()}"); ap.add_argument("--rounds", type=int, default=3); ap.add_argument("--cases", default=""); ap.add_argument("--through", type=int, default=500)
    ap.add_argument("--index", default=os.path.join(tempfile.gettempdir(), "mvu-video"), help="where BestSource keeps its index of the video"); ap.add_argument("--child", help=argparse.SUPPRESS)
    a = ap.parse_args(); a.video = os.path.abspath(a.video)
    if a.child: return print("\n" + json.dumps(child(a, *json.loads(a.child))))
    def run(what, plugin="", threads=os.cpu_count(), names=()):
        r = subprocess.run([sys.executable, *sys.argv, "--child", json.dumps([what, plugin, threads, names])], capture_output=True, text=True)
        if r.returncode: sys.exit(f"{plugin or 'original'}, {what}: the process ended with {r.returncode}\n{r.stderr[-3000:]}")
        return json.loads(r.stdout.splitlines()[-1])
    ports = [(n, os.path.abspath(p)) for n, p in (x.split("=", 1) for x in a.ports)]; builds = [("original", "")] + ports
    def table(head, rows, first): print(f"\n| {head} |" + "".join(f" {n} |" for n, _ in first) + "\n|---|" + "---|" * len(first) + "\n" + "\n".join("| " + " | ".join(r) + " |" for r in rows), flush=True)
    about = run("about"); names = [n for n in about["names"] if any(x in n for x in a.cases.split(","))]
    print(f"{os.path.basename(a.video)}: {about['text']}")
    same = {n: run("same", p, names=names) for n, p in ports}
    table("Results against the original's", [[c] + [same[n][c] for n, _ in ports] for c in names], ports)
    def ratio(x, best): return f"{x:.1f}" if x is best else f"{x:.1f} ({100 * x / best:.0f} %)"
    for t in (int(x) for x in a.threads.split(",")):
        best = {n: {} for n, _ in builds}
        for _ in range(a.rounds):
            for n, p in builds:
                for c, x in run("speed", p, t, names).items(): best[n][c] = max(best[n].get(c, 0), x)
        table(f"fps, {t} thread{'s' * (t > 1)}", [[c] + [ratio(best[n][c], best["original"][c]) for n, _ in builds] for c in names], builds)
    if a.through:
        c = "Denoise radius 2"; best = {}
        for _ in range(a.rounds):
            for n, p in builds: best[n] = max(best.get(n, 0), run("through", p, names=[c, "on"]))
        rows = [["decoding alone"] + [f"{run('through', names=[c]):.1f}"] + [""] * len(ports), [c] + [ratio(best[n], best["original"]) for n, _ in builds]]
        table(f"fps from the file, {a.through} frames, {os.cpu_count()} threads", rows + [["result", ""] + [run("through", p, 0, [c]) for _, p in ports]], builds)


main()
