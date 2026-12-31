The motion vector filters of [mvutensils](https://github.com/myrsloik/mvutensils) v12 for VapourSynth, ported to [Blood](https://github.com/anomalyco/blood), without the Depan filters.

**This is the exact port, made from the branch `main`:** with 8 to 16 bits it gives the original's results bit for bit, and with float samples nearly everywhere. The [differences](https://github.com/theChaosCoder/mvu-blood#differences-from-the-original) are few and small: last digits of floats, and on Windows and Macs a step in masks with a `gamma`. The release named `-fast` searches in less time, but finds other vectors.

Speed of `Super` + `AnalyseMany` + `Degrain` with radius 2 against the original, 1080p with 8 bits, one thread: 122 % on a Ryzen 9600X with a real video, measured with version 11, and 165 % on an Apple M4 with a synthetic one and version 12. The [readme](https://github.com/theChaosCoder/mvu-blood#speed) has all filters.

| File | Needs |
|---|---|
| `linux-x64` | AVX2 and glibc 2.34 or newer, for example Debian 12 or Ubuntu 22.04 |
| `linux-arm64` | a CPU with the dot product instructions, as a Raspberry Pi 5 has, but not a 4, and glibc 2.34 or newer |
| `windows-x64` | AVX2, Windows 10 or 11, and the Visual C++ runtime, as VapourSynth does |
| `macos-arm64` | macOS 15 |

```py
core.std.LoadPlugin("/path/to/mvub.so")   # mvub.dll on Windows, mvub.dylib on a Mac
sup = core.mvub.Super(clip, blksize=16, overlap=8)
vectors = core.mvub.AnalyseMany(sup, radius=2)
clean = core.mvub.Degrain(clip, sup, vectors, thsad=300)
```

The namespace is `mvub`, so the original can stay loaded. Names and arguments are the same. On a Mac, allow what the browser has downloaded first: `xattr -d com.apple.quarantine mvub.dylib`.

Each file was held against the original on its own system, with about 41,000 cases, and all four files give the same results.
