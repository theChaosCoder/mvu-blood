The motion vector filters of [mvutensils](https://github.com/myrsloik/mvutensils) v11 for VapourSynth, ported to [Blood](https://github.com/anomalyco/blood), without the Depan filters.

**This is the fast port, made from the branch `fast`:** with the default arguments its search takes shortcuts, and about half of the vectors are not the original's. They match about as well: over six clips with noise added, `Degrain` with radius 2 came at most 0.07 dB behind the original in any plane, and mostly level with it. A search that `Analyse` does not do by default, such as `search=1`, still finds the original's vectors, and all else is as exact as in the release without `-fast`. [Deviations](https://github.com/theChaosCoder/mvu-blood/tree/fast#deviations) has the details.

Speed of `Super` + `AnalyseMany` + `Degrain` with radius 2 against the original, 1080p with 8 bits, one thread: 162 % on a Ryzen 9600X with a real video, 195 % on an Apple M4 with a synthetic one. The exact port comes to 122 % and 160 %. The [readme](https://github.com/theChaosCoder/mvu-blood/tree/fast#speed) has all filters.

| File | Needs |
|---|---|
| `linux-x64` | AVX2 and glibc 2.34 or newer, for example Debian 12 or Ubuntu 22.04 |
| `windows-x64` | AVX2, Windows 10 or 11, and the Visual C++ runtime, as VapourSynth does |
| `macos-arm64` | macOS 15 |
| `macos-x64` | AVX2 and macOS 15 |

```py
core.std.LoadPlugin("/path/to/mvub.so")   # mvub.dll on Windows, mvub.dylib on a Mac
sup = core.mvub.Super(clip, blksize=16, overlap=8)
vectors = core.mvub.AnalyseMany(sup, radius=2)
clean = core.mvub.Degrain(clip, sup, vectors, thsad=300)
```

The namespace is `mvub`, so the original can stay loaded. Names and arguments are the same. On a Mac, allow what the browser has downloaded first: `xattr -d com.apple.quarantine mvub.dylib`.

Each file was held against the original from PyPI on its own system, with about 28,000 cases, in which only the vectors of the usual search may be others, and all four files give the same results.
