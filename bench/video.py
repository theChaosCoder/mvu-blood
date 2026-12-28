"""Original against port on a real video: the same results? and how fast?

Usage: video.py VIDEO NAME=PLUGIN.so [NAME=PLUGIN.so ...] [--at 10,50,90] [--frames 40] [--threads 1,12] [--rounds 3] [--cases Denoise]
Takes FRAMES pictures from each place AT (percent of the running time), decoded by ffmpeg beforehand, so that only the filters
are timed. Every plugin runs in a process of its own, in turn; the best round counts. "equal" compares every pixel of every
frame, and the vectors, with the original's; otherwise the PSNR against the original's result is given.
"""
import argparse, hashlib, json, os, subprocess, sys, tempfile, time
import numpy as np

FORMATS = {f"yuv{s}p{d}": (f"YUV{s}P{d[:2] or 8}", s, int(d[:2] or 8)) for s in ("420", "422", "444") for d in ("", "10le", "12le", "16le")}


def child(job):
    import vapoursynth as vs
    core = vs.core
    core.num_threads = job["threads"]
    if job["plugin"]: core.std.LoadPlugin(job["plugin"])
    m = core.mvub if job["plugin"] else core.mvu
    name, sub, bits = FORMATS[job["pix"]]
    w, h = job["size"]; cw, ch = w >> (sub != "444"), h >> (sub == "420")
    t = np.uint8 if bits == 8 else np.uint16
    raw = np.fromfile(job["raw"], t); size = w * h + 2 * cw * ch
    base = core.std.BlankClip(width=w, height=h, format=getattr(vs, name), length=1, fpsnum=job["fps"][0], fpsden=job["fps"][1], keep=True)
    clips = []
    for part in job["parts"]:
        out = []
        for n in range(*part):
            d = raw[n * size:][:size]; g = base.get_frame(0).copy()
            for p, a in enumerate((d[:w * h].reshape(h, w), d[w * h:][:cw * ch].reshape(ch, cw), d[w * h + cw * ch:].reshape(ch, cw))): np.copyto(np.asarray(g[p]), a)
            out.append(core.std.ModifyFrame(base, base, lambda n, f, g=g: g))
        c = core.std.Splice(out)
        c.std.SetVideoCache(mode=1, fixedsize=1, maxsize=len(out) + 8, maxhistory=len(out) + 8)
        for f in c.frames(close=True): pass
        clips.append(c)
    def vectors(c, r, **kw):
        s = m.Super(c, blksize=kw.get("blksize", 16), overlap=kw.get("overlap", 8)); return s, m.AnalyseMany(s, radius=r)
    def denoise(c, r=2, **kw):
        s, v = vectors(c, r, **kw); return m.Degrain(c, s, v)
    def refined(c):
        s, v = vectors(c, 2); return m.Degrain(c, s, m.Recalculate(s, v, blksize=8, overlap=4))
    def flow(f, **kw):
        def make(c):
            s, v = vectors(c, 1); return getattr(m, f)(c, s, v, **kw)
        return make
    double = dict(num=2 * job["fps"][0], den=job["fps"][1])
    def compensate(c):
        s, v = vectors(c, 1); return m.Compensate(c, s, v[0])
    cases = {
        "Denoise radius 1": lambda c: denoise(c, 1), "Denoise radius 2": denoise, "Denoise radius 3": lambda c: denoise(c, 3),
        "Denoise radius 2, 8x8": lambda c: denoise(c, blksize=8, overlap=4), "Denoise with Recalculate": refined,
        "Compensate": compensate, "FlowFPS, twice the rate": flow("FlowFPS", **double), "FlowBlur": flow("FlowBlur"),
        "Vectors alone": lambda c: vectors(c, 1)[1][0],
    }
    if job["only"] is None: return print(json.dumps(list(cases)))
    res = {}
    for case, make in cases.items():
        if case not in job["only"]: continue
        nodes = [make(c) for c in clips]
        t0 = time.perf_counter(); n = 0; kept = []
        for x in nodes:
            x.std.SetVideoCache(mode=0)
            for f in x.frames(close=False):
                n += 1
                if job["keep"]: kept.append(f)
        dt = time.perf_counter() - t0
        res[case] = {"fps": n / dt, "frames": n}
        if job["keep"]:
            path = f"{job['keep']}.{list(cases).index(case)}"
            with open(path, "wb") as o:
                for f in kept:
                    for p in range(f.format.num_planes): np.ascontiguousarray(np.asarray(f[p])).tofile(o)
            res[case]["file"] = path
            v = hashlib.sha256()
            for f in kept:
                for k in sorted(f.props):
                    if "Vectors" in k or "SAD" in k or k == "_SceneChangePrev": v.update(k.encode()); v.update(np.asarray(f.props[k], np.int64).tobytes())
            res[case]["props"] = v.hexdigest()
    print(json.dumps(res))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("ports", nargs="+"); ap.add_argument("--at", default="10,50,90"); ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--threads", default=f"1,{os.cpu_count()}"); ap.add_argument("--rounds", type=int, default=3); ap.add_argument("--cases", default="")
    a = ap.parse_args()
    d = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height,pix_fmt,r_frame_rate,color_transfer,field_order:format=duration", "-of", "json", a.video],
                                  check=True, capture_output=True, text=True).stdout)
    s, length = d["streams"][0], float(d["format"]["duration"]); fps = [int(x) for x in s["r_frame_rate"].split("/")]
    print(f"{os.path.basename(a.video)}: {s['codec_name']} {s['width']}x{s['height']} {s['pix_fmt']} {fps[0] / fps[1]:.3f} fps, {length:.1f} s, {s.get('field_order', '?')}, transfer {s.get('color_transfer', '?')}")
    if s["pix_fmt"] not in FORMATS: sys.exit(f"pixel format {s['pix_fmt']} is not known here")
    _, sub, bits = FORMATS[s["pix_fmt"]]; w, h = s["width"], s["height"]
    size = (w * h + 2 * (w >> (sub != "444")) * (h >> (sub == "420"))) * (1 if bits == 8 else 2)
    builds = [("original", "")] + [(n, os.path.abspath(p)) for n, p in (x.split("=", 1) for x in a.ports)]
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        parts, at = [], 0
        with open(f"{tmp}/raw", "wb") as raw:
            for x in a.at.split(","):
                y = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{length * float(x) / 100:.3f}", "-i", a.video, "-map", "0:v:0", "-frames:v", str(a.frames), "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", s["pix_fmt"], "-"], check=True, stdout=subprocess.PIPE).stdout
                n = len(y) // size
                if n < 8: print(f"at {x} %: only {n} frames, left out"); continue
                raw.write(y[:n * size]); parts.append((at, at + n)); at += n
        print("frames per place:", *(b - a for a, b in parts))
        job = dict(size=(w, h), pix=s["pix_fmt"], fps=fps, raw=f"{tmp}/raw", parts=parts)
        def run(only, plugin="", threads=1, keep=""):
            r = subprocess.run([sys.executable, __file__, "--child", json.dumps({**job, "plugin": plugin, "threads": threads, "keep": keep, "only": only})], capture_output=True, text=True)
            if r.returncode: sys.exit(f"{plugin or 'original'}: process ended with {r.returncode}\n{r.stderr[-3000:]}")
            return json.loads(r.stdout.splitlines()[-1])
        names = [n for n in run(None) if not a.cases or any(c in n for c in a.cases.split(","))]
        print("\n| Results against the original's |" + "".join(f" {n} |" for n, _ in builds[1:]) + "\n|---|" + "---|" * len(builds[1:]))
        for c in names:
            # One case at a time, for the results of all may not fit in memory.
            row = []; seen = {n: run([c], p, os.cpu_count(), f"{tmp}/{n}")[c] for n, p in builds}
            o = seen["original"]; x = np.memmap(o["file"], np.uint8 if bits == 8 else np.uint16, "r")
            for n, _ in builds[1:]:
                r = seen[n]; y = np.memmap(r["file"], x.dtype, "r")
                if x.size != y.size: row.append(f"{r['frames']} frames instead of {o['frames']}"); continue
                same, props = np.array_equal(x, y), o["props"] == r["props"]
                if same and props: row.append(f"equal, {o['frames']} frames"); continue
                e = np.mean([np.mean((x[i:i + 2**24].astype(np.float32) - y[i:i + 2**24]) ** 2) for i in range(0, x.size, 2**24)])
                row.append("other vectors" if same else f"{10 * np.log10((2**bits - 1) ** 2 / e):.1f} dB, {100 * np.mean(x != y):.1f} % of samples differ")
            print(f"| {c} | " + " | ".join(row) + " |", flush=True)
            for r in seen.values(): os.remove(r["file"])
        for t in (int(x) for x in a.threads.split(",")):
            best = {n: {} for n, _ in builds}
            for _ in range(a.rounds):
                for n, p in builds:
                    for c, r in run(names, p, t).items(): best[n][c] = max(best[n].get(c, 0), r["fps"])
            print(f"\n| fps, {t} thread{'s' * (t > 1)} | original |" + "".join(f" {n} |" for n, _ in builds[1:]) + "\n|---|---|" + "---|" * len(builds[1:]))
            for c in names: print(f"| {c} | {best['original'][c]:.1f} |" + "".join(f" {best[n][c]:.1f} ({100 * best[n][c] / best['original'][c]:.0f} %) |" for n, _ in builds[1:]), flush=True)


if sys.argv[1:2] == ["--child"]: child(json.loads(sys.argv[2]))
else: main()
