"""Original and port in turn, round after round; the best run of each counts. Prints a Markdown table of fps.

Usage: versus.py PLUGIN.so [--fmt YUV420P8] [--threads 1] [--rounds 2] [--frames 6] [--cases Super,Degrain] [--clip FILE.y4m]
"""
import argparse, json, os, subprocess, sys, tempfile

ap = argparse.ArgumentParser()
ap.add_argument("plugin"); ap.add_argument("--fmt", default="YUV420P8"); ap.add_argument("--threads", type=int, default=1)
ap.add_argument("--rounds", type=int, default=2); ap.add_argument("--frames", type=int, default=6); ap.add_argument("--cases", default="")
ap.add_argument("--clip", default="", help="y4m file to take the pictures from, 4:2:0 with 8 bits")
a = ap.parse_args()
bench = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench.py")
best = {"mvu": {}, "mvub": {}}
for _ in range(a.rounds):
    for ns, seen in best.items():
        with tempfile.TemporaryDirectory() as home:
            out = os.path.join(home, "fps.json")
            subprocess.run([sys.executable, bench, "--plugin", os.path.abspath(a.plugin), "--ns", ns, "--fmt", a.fmt, "--threads", str(a.threads), "--frames", str(a.frames),
                            "--cases", a.cases, "--clip", a.clip, "--json", out], check=True, stdout=subprocess.DEVNULL)
            with open(out) as f: result = json.load(f)
            for case, fps in result.items(): seen[case] = max(seen.get(case, 0), fps)
print(f"| {a.fmt}, {a.threads} thread{'s' * (a.threads > 1)} | original | port | port / original |\n|---|---|---|---|")
for case, fps in best["mvu"].items(): print(f"| {case} | {fps:.1f} | {best['mvub'][case]:.1f} | {100 * best['mvub'][case] / fps:.0f} % |")
