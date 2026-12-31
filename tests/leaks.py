"""Runs the port alone and looks for what no comparison of results shows. The original is not needed.

Usage: leaks.py --plugin build/mvub.so [--only super,properties] [--fmt YUV420P8,...]
It goes through all cases of compare.py, those that must fail included, and through frames whose properties are missing or
of another kind. Nothing may be left when VapourSynth frees the core, no filter may change a frame that it was given, none
may report an internal error, and the frames must be the same when several threads make them at once. For whatever is left
it names the first case that leaves something.
"""
import argparse, gc, os, sys, time
import numpy as np
import vapoursynth as vs
import compare, unload

ALL = 1 << 30


class Alone(compare.Report):
    """Takes the frames of the first `most` cases."""
    def __init__(self, most):
        super().__init__(0.0)
        self.most, self.last = most, ""

    def case(self, name, _, make, frames=None, **options):
        self.cases += 1
        if self.cases > self.most: return
        self.last = name
        def sums(clip, ask):
            asked = [ask(clip, i) for i in (range(clip.num_frames) if frames is None else frames) if i < clip.num_frames]
            return [take() for take in asked]
        def one(clip, i):
            sum = told(lambda: clip.get_frame(i))
            return lambda: sum
        def many(clip, i):
            frame = clip.get_frame_async(i)
            return lambda: told(frame.result)
        try:
            for clip, twin in zip(*(c if isinstance(c, list) else [c] for c in (make(), make()))):
                a, b = sums(clip, one), sums(twin, many)
                if a != b: self.wrong(name, "threads get other frames")
                broken = [x for x in a if "internal error" in x]
                if broken: self.wrong(name, broken[0])
        except vs.Error as e:
            if "internal error" in str(e): self.wrong(name, e)

    def wrong(self, name, what):
        self.bad += 1
        if self.bad <= 25 and self.most == ALL: print(f"WRONG {name}: {what}", flush=True)

    def refused(self, name, make, why): self.case(name, None, make)


def told(get):
    """What a frame holds, as a checksum, or the error in its place."""
    try:
        with get() as f:
            # Vectors and SADs as one array, since one by one they take most of the time.
            props = {k: np.asarray(x) if isinstance(x, list) and isinstance(x[0], (int, float)) else compare.spared(f.props, k) for k, x in f.props.items()}
            return compare.checksum([f.format.name, *(np.asarray(p) for p in f), *(y for k in sorted(props) for y in (k, props[k]))])
    except vs.Error as e: return str(e)


def properties(t, X, _, fmt):
    """Filters whose clips lack a property, or have another kind of value there, from the first frame on or from the second."""
    for grid in (dict(blksize=8, overlap=4), *((dict(blksize=16, overlap=8, fast=1),) if compare.goes_fast(fmt) else ())): damaged(t, X, fmt, grid)


def damaged(t, X, fmt, grid):
    """The same for super clips and vectors made with the arguments `grid`."""
    src = compare.source(fmt, 64, 48, 3)
    sup = compare.keep(X.Super(src, **grid))
    back, fore = (compare.keep(X.Analyse(sup, delta=d)) for d in (1, -1))
    names = ["Compensate", "SADMask", "OcclusionMask", "VectorLengthMask", "SCDetection", "Flow", "Degrain", "FlowBlur", "FlowInter", "FlowFPS", "Recalculate", "Analyse", "Super"]
    def make(name, clip, s, b):
        given = dict(clip=clip, super=s, vectors=b if names.index(name) < 6 else [b, fore], **grid)
        takes = [a.split(":")[0] for a in getattr(X, name).signature.split(";")]
        if name in ("Recalculate", "Analyse"): del given["blksize"], given["overlap"]
        return getattr(X, name)(**{k: x for k, x in given.items() if k in takes})
    def changed(clip, key, value, first):
        def change(n, f):
            g = f.copy()
            if n >= first:
                if key in g.props: del g.props[key]
                if value is not None: g.props[key] = value
            return g
        return clip.std.ModifyFrame(clip, change)
    other = src.get_frame(0)
    for clip, takes in ((sup, "super"), (back, "vectors")):
        for key in [k for k in clip.get_frame(0).props if k.startswith("MVUtensils") and ("Super" in k) == (clip is sup)]:
            count = 1 if isinstance(clip.get_frame(0).props[key], int) else len(clip.get_frame(0).props[key])
            for value, first in ((v, i) for v in (None, 7, [0.5] * count, "text", [other] * count) for i in (0, 1)):
                bad = compare.keep(changed(clip, key, value, first))
                for name in names:
                    if takes in getattr(X, name).signature:
                        case = f"{fmt} {name} {grid} with {key} {type(value[0] if isinstance(value, list) else value).__name__} from frame {first} on"
                        t.case(case, None, lambda: make(name, src, *((bad, back) if clip is sup else (sup, bad))))
                if clip is sup:
                    t.case(f"{fmt} Super {grid} of a clip with {key} from frame {first} on", None, lambda: make("Super", changed(src, key, value, first), None, None))


TESTS = {**compare.TESTS, "properties": properties}


def run(policy, plugin, name, fmt, most=ALL):
    """Runs one test in a core of its own. Gives its report and what VapourSynth says when it frees the core."""
    policy.local.env = env = policy.api.create_environment()
    core, said, given = vs.core.core, [], []
    core.add_log_handler(lambda kind, text: said.append(text))
    core.num_threads = 4
    core.std.LoadPlugin(plugin)
    sums = lambda clip: [told(lambda: clip.get_frame(i)) for i in range(clip.num_frames)]
    def noted(clip, keep=compare.keep):
        given.append((keep(clip), sums(clip)))
        return clip
    compare.keep, keep = noted, compare.keep
    t = Alone(most)
    try: TESTS[name](t, core.mvub, core.mvub, fmt)
    finally: compare.keep = keep
    if any(sums(clip) != old for clip, old in given): t.wrong(f"{fmt} {name}", "a frame that was given to a filter has changed")
    del core, given, noted
    gc.collect()
    policy.local.env = None
    policy.api.destroy_environment(env)
    return t, "; ".join(text for text in said if "freed" in text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin", required=True)
    ap.add_argument("--only", default=",".join(TESTS)); ap.add_argument("--fmt", default="YUV420P8,GRAY16,YUV444PS")
    a = ap.parse_args()
    policy, plugin, failed = unload.Policy(), os.path.abspath(a.plugin), False
    vs.register_policy(policy)
    for name in a.only.split(","):
        for fmt in a.fmt.split(","):
            start = time.time()
            t, left = run(policy, plugin, name, fmt)
            print(f"{name:<12}{fmt:<11}{t.cases:>5} cases, {t.bad} wrong, {left or 'nothing left'} ({time.time() - start:.1f} s)", flush=True)
            failed |= t.bad > 0 or left != ""
            if not left: continue
            good, bad = -1, t.cases
            while bad - good > 1:
                half = (good + bad) // 2
                if run(policy, plugin, name, fmt, half)[1]: bad = half
                else: good = half
            print(f"LEFT by {run(policy, plugin, name, fmt, bad)[0].last or 'the clips that the cases get'}", flush=True)
    sys.exit(failed)


if __name__ == "__main__":
    main()
