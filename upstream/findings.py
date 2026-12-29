"""Shows, with the original mvutensils alone, what UPSTREAM-FINDINGS.md describes.

With version 11 it shows the flaws, with version 12 what became of them. The numbers are those of the document. Usage: findings.py [--port mvub.so] [numbers]; with --port the port is looked at instead.
"""
import subprocess
import sys
import numpy as np
import vapoursynth as vs

core = vs.core
core.num_threads = 1
P = "MVUtensils"
port = sys.argv.pop(sys.argv.index("--port") + 1) if "--port" in sys.argv else None
if port:
    sys.argv.remove("--port")
    core.std.LoadPlugin(port)
X = core.mvub if port else core.mvu


def clip(frames, fmt=vs.GRAY8):
    """A clip of numpy frames; a frame is a list of planes, or one plane."""
    out = []
    for f in frames:
        planes = f if isinstance(f, list) else [f]
        base = core.std.BlankClip(width=planes[0].shape[1], height=planes[0].shape[0], format=fmt, length=1, keep=True)
        fr = base.get_frame(0).copy()
        for p, a in enumerate(planes): np.copyto(np.asarray(fr[p]), a)
        out.append(base.std.ModifyFrame(base, lambda n, f, fr=fr: fr))
    return core.std.Splice(out)


def noise(h, w, seed=1): return np.random.default_rng(seed).integers(0, 256, (h, w), np.uint8)
def luma(node, n=0, p=0): return np.asarray(node.get_frame(n)[p]).copy()
def error(f):
    try:
        r = f()
        (r[0] if isinstance(r, list) else r).get_frame(0)
    except vs.Error as e: return " ".join(f"error: {e}".split())
    return "accepted"


def tell(f):
    """Runs what prints for itself; an error of the plugin is a result as well."""
    try: f()
    except vs.Error as e: print("    error:", e)


def alone(name):
    """What a function of this file prints in a process of its own, for the process may not survive it."""
    r = subprocess.run([sys.executable, __file__, *(["--port", port] if port else []), "--alone", name], capture_output=True, text=True)
    return r.stdout.strip() or f"the process ends with signal {-r.returncode}"


def with_vectors(v, xy):
    """The vector clip with other vectors: `xy(bx, by)` gives those of a block."""
    def change(n, f):
        g = f.copy()
        nx, ny = g.props[P + "AnalysisNBlkX"], g.props[P + "AnalysisNBlkY"]
        packed = [xy(x, y) for y in range(ny) for x in range(nx)]
        g.props[P + "AnalysisVectors"] = [((x & 0xFFFFFFFF) | ((y & 0xFFFFFFFF) << 32)) - (1 << 64 if y < 0 else 0) for x, y in packed]
        g.props[P + "AnalysisSAD"] = [0] * (nx * ny)
        return g
    return v.std.ModifyFrame(v, change)


def n1():
    "OcclusionMask: strong occlusion vanishes for forward vectors"
    c = clip([noise(128, 128)] * 3)
    s = X.Super(c, blksize=8, overlap=0, pad=64, pel=1)
    for delta, name in ((1, "backward"), (-1, "forward ")):
        row = []
        for d in (2, 4, 8, 15, 16, 24, 40):
            v = with_vectors(X.Analyse(s, delta=delta), lambda x, y: (d if x < 8 else 0, 0))
            row.append(f"{d}px:{luma(X.OcclusionMask(v, ml=100), 1).max()}")
        print(f"   {name} brightest pixel by vector difference  " + "  ".join(row))


def n2():
    "Super on a clip that already carries super data: readers get the old planes"
    old, new = clip([np.zeros((64, 64), np.uint8)]), clip([np.full((64, 64), 200, np.uint8)])
    s = X.Super(new.std.CopyFrameProps(X.Super(old, blksize=8, overlap=0)), blksize=8, overlap=0)
    planes = s.get_frame(0).props[P + "SuperLevel0"]
    print("   planes stored for level 0 of a GRAY clip:", len(planes) if isinstance(planes, (list, tuple)) else 1)
    v = [X.Analyse(X.Super(core.std.BlankClip(new, length=3), blksize=8, overlap=0), delta=d) for d in (1, -1)]
    s3, n3 = s[0] * 3, new * 3
    print("   Degrain1 of a picture of 200:", np.unique(luma(X.Degrain1(n3, s3, v), 1)), "expected [200]")


def n7():
    "SCDetection takes any clip for vectors and reports a scene change everywhere"
    c = clip([noise(64, 64)] * 3)
    print("   ", [dict(X.SCDetection(c, c).get_frame(i).props).get("_SceneChangePrev") for i in range(3)])


def n8():
    "Recalculate accepts vectors of another picture size"
    big, small = clip([noise(128, 128)] * 3), clip([noise(64, 64)] * 3)
    v = X.Analyse(X.Super(small, blksize=8, overlap=0), delta=1)
    s = X.Super(big, blksize=8, overlap=0)
    print("    vectors of 64x64 for 128x128:", error(lambda: X.Recalculate(s, v)))
    f = clip([noise(64, 64)] * 3).resize.Point(format=vs.GRAY16)
    print("    vectors of 8 bits for 16:", error(lambda: X.Recalculate(X.Super(f, blksize=8, overlap=0), v)))


def n11():
    "Degrain copies the planes it does not process"
    y, u = noise(64, 64), noise(32, 32)
    c = clip([[y, u, u]] * 3, vs.YUV420P8)
    c.std.SetVideoCache(mode=1)
    s = X.Super(c, blksize=8, overlap=0)
    d = X.Degrain1(c, s, [X.Analyse(s, delta=x) for x in (1, -1)], planes=0)
    src, out = c.get_frame(1), d.get_frame(1)
    plain = c.std.SetFrameProps(a=1).get_frame(1)
    at = lambda f, p: f.get_read_ptr(p) if not hasattr(f.get_read_ptr(p), "value") else f.get_read_ptr(p).value
    print("    chroma shared with the source: SetFrameProps", at(plain, 1) == at(src, 1), "- Degrain1(planes=0)", at(out, 1) == at(src, 1))


def limits():
    c = clip([noise(64, 64, i) for i in range(3)])
    s = X.Super(c, blksize=8, overlap=0)
    v = [X.Analyse(s, delta=x) for x in (1, -1)]
    run = lambda **k: X.Degrain1(c, s, v, thsad=10000, thscd1=16320, **k)
    print("    limit=0:", error(lambda: run(limit=0)))
    for x in (0.4, 0.5): print(f"    limit={x}: largest change", np.abs(luma(run(limit=x), 1).astype(int) - luma(c, 1)).max())


def n10():
    "Errors that name the wrong thing"
    c = clip([noise(64, 64)] * 3)
    bad = c.std.FrameEval(lambda n: 1 / 0)
    print("    a vector clip that fails:", error(lambda: X.SCDetection(c, bad))[:90])
    print("    a plain clip as vectors: ", error(lambda: X.SADMask(c)))
    print("    a plain clip as vectors: ", error(lambda: X.Recalculate(X.Super(c, blksize=8, overlap=0), c)))
    gray = X.Super(c.resize.Point(format=vs.YUV420P8), blksize=8, overlap=4).std.ShufflePlanes(0, vs.GRAY)
    print("    gray, overlap 1:         ", error(lambda: X.Analyse(gray, overlap=1)))
    limits()


def n4():
    "trymany: candidates whose SAD passes blksize * 2^bits are all turned down, which chroma of 4:4:4 can cause"
    # Without penalties a search decides the same way for any contrast, unless a fixed bound gets in its way.
    free = dict(mvlambda=0, pnew=0, pzero=0, pglobal=0, badsad=2**30, delta=1, levels=1)
    bits = [np.kron(np.random.default_rng(i).integers(0, 2, (32, 32), np.uint8), np.ones((4, 4), np.uint8)) for i in range(3)]
    for t in (0, 2):
        r = []
        for contrast in (50, 250):
            c = clip([[np.roll(a, k, 1) * np.uint8(contrast) for a in bits] for k in (0, 5)], vs.YUV444P8)
            v = X.Analyse(X.Super(c, blksize=8, overlap=0, pel=1), trymany=t, **free).get_frame(0)
            r.append(sum(v.props[P + "AnalysisSAD"]) / contrast)
        print(f"    trymany={t}: sum of SADs / contrast, for contrasts of 50 and 250: {r[0]:.0f} {r[1]:.0f}")


def n5():
    "Analyse leaves old vectors on frames whose reference lies outside the clip"
    c = clip([noise(64, 64)] * 4)
    s = X.Super(c, blksize=8, overlap=0)
    v = X.Analyse(X.Analyse(s, delta=1), delta=3)
    for name, x in (("fresh super clip", X.Analyse(s, delta=3)), ("super clip with vectors", v)):
        print(f"    {name:<24} frames with vectors:", [P + "AnalysisVectors" in x.get_frame(i).props for i in range(4)],
              " scene changes:", [X.SCDetection(c, x).get_frame(i).props["_SceneChangeNext"] for i in range(4)])


def n9():
    "Arguments that are ignored without a word"
    c = clip([noise(64, 64)] * 3)
    print("    pelclip of a wrong size with pel=1:", error(lambda: X.Super(c, blksize=8, overlap=0, pel=1, pelclip=c.resize.Point(100, 90))))
    s = X.Super(c, blksize=8, overlap=0)
    print("    Degrain1(planes=2) on GRAY:", error(lambda: X.Degrain1(c, s, [X.Analyse(s, delta=x) for x in (1, -1)], planes=2)))
    tell(meander)
    tell(lengths)


def meander():
    c = clip([noise(128, 128, 1), np.roll(noise(128, 128, 1), (3, 5), (0, 1)), noise(128, 128, 2)])
    s = X.Super(c, blksize=8, overlap=4)
    v = X.Analyse(s, delta=1, levels=1)
    r = [[X.Recalculate(s, v, blksize=4, overlap=2, thsad=0, meander=m).get_frame(i).props[P + "AnalysisVectors"] for i in range(2)] for m in (0, 1)]
    print("    Recalculate: equal vectors with meander=0 and 1:", r[0] == r[1])


def n3():
    "With a single overlapping block across or down, Degrain and Compensate darken an edge"
    for w, h in ((16, 48), (48, 16), (48, 48)):
        c = clip([np.full((h, w), 200, np.uint8)] * 3)
        s = X.Super(c, blksize=16, overlap=8, pad=16)
        v = [X.Analyse(s, delta=x) for x in (1, -1)]
        a, b = luma(X.Degrain1(c, s, v), 1), luma(X.Compensate(c, s, v[0]), 1)
        print(f"    {w}x{h} of 200: row 0 of Degrain1", a[0, :4], "column 0, last rows", a[-3:, w // 2], " Compensate darkest", b.min())


def lengths():
    y = noise(64, 64)
    c = clip([[y, y, y], [y // 2, y // 2, y // 2], [y, y, y]], vs.YUV444P8)
    s = X.Super(c, blksize=8, overlap=0)
    v = X.Analyse(s, delta=1)
    a, b = (luma(X.VectorLengthMask(v, time=t, thscd1=16320), 0) for t in (0, 100))
    print("    VectorLengthMask equal for time=0 and 100:", bool((a == b).all()))


def n12():
    "SADMask depends on whether chroma took part"
    flat = lambda x: [np.full((64, 64), x, np.uint8)] * 3
    c = clip([flat(100), flat(110)], vs.YUV444P8)
    s = X.Super(c, blksize=8, overlap=0)
    print("    SADMask for a difference of 10 in all planes:", {f"chroma={q}": int(luma(X.SADMask(X.Analyse(s, delta=1, chroma=q), thscd1=16320), 0).max()) for q in (0, 1)})


def n17():
    "Analyse reads past coarse chroma planes with pad=2: two calls on the same clip disagree"
    for pad in (2, 4):
        off = 0
        for i in range(300):
            y = [noise(14, 14, 3 * i + k) for k in range(3)]
            c = clip([[a, a[:7, :7], a[7:, 7:]] for a in y], vs.YUV420P8)
            s = X.Super(c, blksize=4, overlap=2, pad=pad, pel=1)
            s.std.SetVideoCache(mode=0)
            a, b = (X.Analyse(s, search=1, searchparam=6).get_frame(0).props for _ in range(2))
            off += any(a[P + "Analysis" + k] != b[P + "Analysis" + k] for k in ("Vectors", "SAD"))
        print(f"    pad={pad}: {off} of 300 pictures of 14x14 got other vectors in the second call")


def n19():
    "Super fills chroma levels that shrink to nothing with leftover memory"
    c = clip([[noise(2, 36), noise(1, 18), noise(1, 18)]], vs.YUV420P8)
    seen = set()
    for k in range(20):
        junk = [core.std.BlankClip(width=300 + 8 * k, height=300, format=vs.GRAY8, color=9 * k, length=1).get_frame(0) for _ in range(3)]
        f = X.Super(c, blksize=[16, 2], overlap=0, pad=[64, 16]).get_frame(0)
        seen.add(np.asarray(f.props[P + "SuperLevel1"][1][0]).tobytes())
        del junk, f
    print("    20 calls on the same clip gave", len(seen), "different planes")

def short_grid():
    c = core.std.BlankClip(width=1920, height=1080, format=vs.GRAY8, length=2, color=100)
    s = X.Super(c, blksize=8, overlap=0, pel=1)
    def one_row(n, f):
        g = f.copy()
        far = g.props[P + "AnalysisHeight"] + g.props[P + "AnalysisVPad"] - 9
        g.props[P + "AnalysisNBlkY"] = 1
        if P + "AnalysisSAD" in g.props:
            g.props[P + "AnalysisVectors"], g.props[P + "AnalysisSAD"] = [far << 32] * g.props[P + "AnalysisNBlkX"], [0] * g.props[P + "AnalysisNBlkX"]
        return g
    v = X.Analyse(s)
    v = v.std.ModifyFrame(v, one_row)
    if error(lambda: X.Flow(c, s, v)) != "accepted": return print(error(lambda: X.Flow(c, s, v)))
    print("rows with something else in a picture that is 100 everywhere:", int((luma(X.Flow(c, s, v)) != 100).any(1).sum()))


def n20():
    "Flow takes vector clips whose blocks don't cover the picture, and reads outside of its planes"
    print("   ", alone("short_grid"))


def n21():
    "The share of a vector is rounded in three ways"
    ramp = np.tile(np.arange(64, 192, 2, dtype=np.uint8), (64, 1))
    c = clip([ramp] * 3)
    s = X.Super(c, blksize=8, overlap=0, pel=1)
    for time in (50, 75):
        for x in (-1, 1):
            v = [with_vectors(X.Analyse(s, delta=d), lambda bx, by, x=x * d: (x, 0)) for d in (1, -1)]
            r = [(int(luma(f, 1)[32, 32]) - 128) / 2 for f in (X.Compensate(c, s, v[0], time=time), X.Flow(c, s, v[0], time=time), X.FlowInter(c, s, v, time=time))]
            print(f"    {time} % of a backward vector of {x:2d}: Compensate {r[0]:+} pixels, Flow {r[1]:+}; FlowInter, as far between two frames, {r[2]:+}")


def n22():
    "FlowInter rounds floats in other places where the last tile has fewer than 8 columns"
    rows = np.random.default_rng(1).random((3, 64, 72), np.float32)
    out = []
    for w in (70, 72):
        c = clip([r[:, :w].copy() for r in rows], vs.GRAYS)
        s = X.Super(c, blksize=8, overlap=0, pel=1)
        v = [with_vectors(X.Analyse(s, delta=d), lambda bx, by: (0, (bx * 3 + by * 2) % 5 - 2)) for d in (1, -1)]
        # Without forward vectors on the first frame it is blended without those of the neighbouring frames.
        v[1] = X.Analyse(s, delta=-1)[:1] + v[1][1:]
        out.append(luma(X.FlowInter(c, s, v, ml=5), 0)[:, :70])
    differ = (out[0] != out[1]).any(0)
    print("    columns that differ between a picture 70 and one 72 pixels wide:", np.flatnonzero(differ).tolist(), "by up to", float(np.abs(out[0] - out[1]).max()))


def n23():
    "FlowBlur reaches farther left and up than right and down"
    line = np.zeros((64, 64), np.uint8)
    line[:, 32] = 255
    c = clip([line] * 3)
    s = X.Super(c, blksize=8, overlap=0, pel=1)
    for x in (-5, 5):
        v = [with_vectors(X.Analyse(s, delta=d), lambda bx, by, x=x * d: (x, 0)) for d in (1, -1)]
        print(f"    motion of {x:2d} pixels: samples at", [32 - int(i) for i in np.flatnonzero(luma(X.FlowBlur(c, s, v), 1)[32])[::-1]])


def still(fps):
    c = core.std.BlankClip(width=64, height=64, format=vs.GRAY8, length=100, fpsnum=fps, fpsden=1)
    s = X.Super(c, blksize=8, overlap=0)
    return c, s, [X.Analyse(s, delta=d) for d in (1, -1)]


def huge_rates(): print(error(lambda: X.FlowFPS(*still(2**32), num=1, den=2**32)))


def n24():
    "FlowFPS: rates whose products pass 64 bits end the process, or give another number of frames"
    print("    2^32 frames per second to 2^-32:", alone("huge_rates"))
    for num in (42949672, 42949673, 2**31):
        try: r = f"{X.FlowFPS(*still(1), num=num).num_frames} frames"
        except vs.Error as e: r = f"error: {e}"
        print(f"    100 frames at 1 per second to {num} per second, {100 * num} frames: {r}")


def n25():
    "FlowInter: with a huge delta the number of the second frame overflows"
    c = clip([np.full((64, 64), x, np.uint8) for x in (50, 100, 150)])
    s = X.Super(c, blksize=8, overlap=0)
    for delta in (1000, 2**31 - 1):
        v = [X.Analyse(s, delta=d) for d in (delta, -delta)]
        print(f"    frames of 50, 100 and 150, each half blended with the last one, delta={delta}:", [int(luma(X.FlowInter(c, s, v), n)[0, 0]) for n in range(3)])


def n26():
    "FlowInter with time=0 is not the frame itself where something is covered"
    c = clip([np.full((64, 64), x, np.uint8) for x in (50, 200)])
    s = X.Super(c, blksize=8, overlap=0, pel=1)
    v = [with_vectors(X.Analyse(s, delta=d), lambda x, y: (6 if x < 4 else 0, 0)) for d in (1, -1)]
    for t in (0, 100): print(f"    from a frame of 50 to one of 200: time={t} gives values from", *(f(luma(X.FlowInter(c, s, v, time=t, thscd1=16320), 0)) for f in (np.min, np.max)))


def odd_grid(f, **props):
    """What Degrain1 or Compensate makes of vectors on a grid that does not fit the picture; all lead to its top left corner."""
    c = clip([noise(64, 64, k) for k in range(2)])
    s = X.Super(c, blksize=8, overlap=4, pad=16, pel=1)
    v = [X.Analyse(s, delta=d) for d in (1, -1)]
    v = [x.std.ModifyFrame(x, lambda n, f: (g := f.copy(), [g.props.__setitem__(P + "Analysis" + k, y) for k, y in props.items()])[0]) for x in v]
    v = [with_vectors(x, lambda bx, by: (-4 * bx, -4 * by)) for x in v]
    print(error(lambda: X.Degrain1(c, s, v) if f == "Degrain1" else X.Compensate(c, s, v[0])))


def many_blocks(): odd_grid("Degrain1", NBlkX=400)
def many_blocks_too(): odd_grid("Compensate", NBlkX=400)
def huge_overlap(): odd_grid("Compensate", OverlapX=100000)


def n30():
    "Degrain and Compensate take vector clips whose blocks do not fit the picture, and write outside of their memory"
    print("    Degrain1 with 400 blocks of 8x8 across a picture of 64x64:", alone("many_blocks"))
    print("    Compensate with the same:", alone("many_blocks_too"))
    print("    Compensate with an overlap of 100000:", alone("huge_overlap"))


def n31():
    "AnalyseMany multiplies the distance without a check"
    s = X.Super(clip([noise(64, 64)] * 2), blksize=8, overlap=0)
    for delta in (2**29, 2**30): print(f"    radius=4, delta=2^{delta.bit_length() - 1}:", error(lambda: X.AnalyseMany(s, radius=4, delta=delta)))


def n32():
    "Degrain returns a frame that nothing was written to if the vector clip has no blocks"
    c = core.std.BlankClip(width=96, height=8, format=vs.GRAY8, length=3, color=200)
    s = X.Super(c, blksize=8, overlap=0)
    v = [X.Recalculate(s, X.Analyse(s, delta=d), blksize=16, overlap=8) for d in (1, -1)]
    print("    blocks:", *(v[0].get_frame(1).props[P + "AnalysisNBlk" + k] for k in "XY"))
    for f, make in (("Compensate", lambda: X.Compensate(c, s, v[0])), ("Degrain1", lambda: X.Degrain1(c, s, v))):
        e = error(make)
        print(f"    a picture of value 200 after {f}:", f"{luma(make(), 1).min()} to {luma(make(), 1).max()}" if e == "accepted" else e)


def props_of_gray():
    c = core.std.BlankClip(width=64, height=48, format=vs.YUV420P8, length=2)
    s = X.Super(c.std.ShufflePlanes(0, vs.GRAY), blksize=8, overlap=0)
    print(error(lambda: X.Analyse(c.std.CopyFrameProps(s))))


def format_varies():
    c = clip([noise(48, 64, k) for k in range(2)])
    s = X.Super(c, blksize=8, overlap=0)
    other = core.std.BlankClip(width=64, height=48, format=vs.YUV420P8, length=1).std.CopyFrameProps(s)
    print(error(lambda: X.Compensate(c, core.std.Splice([s[0], other], mismatch=True), X.Analyse(s), thscd1=16320)))


def broken_numbers():
    c = clip([noise(48, 64, k) for k in range(2)])
    def halves(n, f):
        g = f.copy()
        g.props[P + "AnalysisVectors"] = [0.5] * (g.props[P + "AnalysisNBlkX"] * g.props[P + "AnalysisNBlkY"])
        return g
    v = X.Analyse(X.Super(c, blksize=8, overlap=0))
    print(error(lambda: X.SCDetection(c, v.std.ModifyFrame(v, halves))))


def n36():
    "Frame properties of another kind of clip end the process"
    print("    Analyse with the super data of a GRAY clip on YUV frames:", alone("props_of_gray"))
    print("    Compensate with a super clip whose format varies:", alone("format_varies"))
    print("    SCDetection with vectors that are not whole numbers:", alone("broken_numbers"))


def huge_pad(): print(error(lambda: X.Super(clip([noise(64, 64)]), blksize=8, overlap=0, pad=2**30)))


def n37():
    "Super takes a padding that does not fit into 32 bits"
    print("    pad=2^30:", alone("huge_pad"))


def far(w, h, pel, vector):
    """The first pixel that `Compensate` takes along a vector of the first block, in a picture of 50 whose far half is 200."""
    a = np.full((h, w), 50, np.uint8)
    a[h // 2 if h > w else 0:, w // 2 if w > h else 0:] = 200
    c = clip([a] * 2)
    s = X.Super(c, blksize=4, overlap=0, pad=4, pel=pel, onelevel=True)
    v = with_vectors(X.Analyse(s, blksize=4, overlap=0, delta=-1, search=0), lambda x, y: vector if x == y == 0 else (0, 0))
    print(luma(X.Compensate(c, s, v, thscd2=100), 1)[0, 0])


def far_down(): far(4, 2**23 + 64, 1, (0, 2**23))


def n38():
    "Compensate: vectors from 2^23 steps on overflow and lead elsewhere, also out of the plane"
    for x in (2**23 - 1, 2**23): print(f"    a pixel of 200, {x} half pixels to the right:", end=" "); far(2**22 + 64, 4, 2, (x, 0))
    print("    the same with whole pixels downward:", alone("far_down"))


def n39():
    "Super clips whose frames have 17 to 31 bits are taken for ones with 16"
    c = core.std.BlankClip(width=64, height=64, format=vs.GRAY16, length=3, color=1000)
    deep = core.std.BlankClip(c, format=core.query_video_format(vs.GRAY, vs.INTEGER, 17).id, color=5)
    s = X.Super(c, blksize=16, overlap=0, pad=16, pel=1)
    v = [X.Analyse(s, blksize=16, overlap=0, delta=d) for d in (1, -1)]
    print("    a picture of value 5 after Degrain1:", hex(luma(X.Degrain1(deep, deep.std.CopyFrameProps(s), v), 1)[0, 0]))


if "--alone" in sys.argv: globals()[sys.argv[-1]]()
elif __name__ == "__main__":
    tests = {int(k[1:]): v for k, v in list(globals().items()) if k[0] == "n" and k[1:].isdigit()}
    for n in [int(a) for a in sys.argv[1:]] or sorted(tests):
        print(f"{n}. {tests[n].__doc__}")
        try: tell(tests[n])
        except Exception as e: print("    FAILED:", type(e).__name__, e)
