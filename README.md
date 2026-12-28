# mvutensils in Blood

A port of [mvutensils](https://github.com/myrsloik/mvutensils) v11, the motion vector filters for
[VapourSynth](https://www.vapoursynth.com), from C++ to [Blood](https://github.com/anomalyco/blood). The Depan filters
are not part of it.

This branch deviates a little from the original for speed: see [Deviations](#deviations). The branch `main` does not.

| Ported | Left out |
|---|---|
| `Super`, `Analyse`, `AnalyseMany`, `Recalculate` | `DepanEstimate`, `DepanAnalyse` |
| `Degrain`, `Degrain1` … `Degrain25`, `Compensate` | `DepanStabilise`, `DepanCompensate` |
| `Flow`, `FlowInter`, `FlowFPS`, `FlowBlur` | |
| `VectorLengthMask`, `SADMask`, `OcclusionMask`, `SCDetection` | |

The filters live in the namespace `mvub`, so both plugins can be loaded together. Names, arguments and frame properties are the
original's, and its [readme](https://github.com/myrsloik/mvutensils) describes them. Super and vector clips of one plugin
work in the other.

```py
import vapoursynth as vs
core = vs.core
core.std.LoadPlugin("/path/to/mvub.so")

sup = core.mvub.Super(clip, blksize=16, overlap=8)
vectors = core.mvub.AnalyseMany(sup, radius=2)
clean = core.mvub.Degrain(clip, sup, vectors, thsad=300)
```

## Download

The [releases](https://github.com/theChaosCoder/mvu-blood/releases) have the finished plugin for 64-bit systems. Those named `-fast` are made from the
branch [`fast`](https://github.com/theChaosCoder/mvu-blood/tree/fast), the others from [`main`](https://github.com/theChaosCoder/mvu-blood/tree/main). There are none of this branch.

| File | Needs |
|---|---|
| `linux-x64` | AVX2 and glibc 2.34 or newer, for example Debian 12 or Ubuntu 22.04 |
| `windows-x64` | AVX2, Windows 10 or 11, and the Visual C++ runtime, as VapourSynth does |
| `macos-arm64` | macOS 15 |

macOS refuses to load what a browser has downloaded, until `xattr -d com.apple.quarantine mvub.dylib` allows it.

## Building

Needs Blood 0.0.25 and its tools: Clang and LLD 16 or newer on Linux, Xcode's command line tools on a Mac, and on Windows Clang
and LLD 22 or newer, Visual Studio's C++ build tools and a Windows SDK.

```sh
blood pkg fetch    # once, for the tests' library
blood build mvutensils_blood --emit cdylib --opt 3 -o build/mvub.so
```

- Windows: the name ends in `.dll`. Add `--lto thin`, or the search is slow. An older Clang makes it slow in any case.
- Mac: the name ends in `.dylib`. For Intel Macs, which have no release, set `ARM_MAC` in `src/block.blood` to false and add
  `--target macos-x64`; this works on ARM Macs only.
- Linux: on a system with glibc 2.36 or newer the plugin needs that, too, unless the variable `BLOOD_NO_RELR=1` is set.

`.github/workflows/build.yml` does all of it, and makes a release of each tag.

## Differences from the original

For 8 to 16 bits the results are the same bit for bit, and so are the error messages. Exceptions:

- The motion search finds other vectors by default: see [Deviations](#deviations).
- `Super` replaces the planes of an earlier `Super` instead of storing its own behind them. Chroma levels that shrink to nothing
  on tiny clips are filled with 0 and not left as the memory was; no filter reads them.
- The vertical sub-pel filter stays within planes of fewer than 6 rows.
- `Analyse` stays within the chroma planes also with `pad=2`, where some coarse levels of subsampled clips are smaller than its
  search allows for.
- Super clips without padding are refused. `Super` makes none.
- `Degrain` does not copy planes that it does not process.
- `Degrain`, `Compensate` and the flow filters refuse vector clips whose blocks do not cover the picture. The first two also
  refuse blocks outside of the super clip, the flow filters blocks of an odd size on a subsampled one. No clip of `Analyse` or
  `Recalculate` is like that. But `Recalculate` makes clips without any block of pictures no larger than the overlap. `Degrain`
  refuses those, where the original returns a picture that it never wrote.
- `FlowInter` asks for the second frame only if it blends.
- `FlowFPS` refuses frame rates whose product does not fit in 64 bits. The original crashes there, or counts wrong.
- `FlowInter` and `FlowFPS` treat a `delta` close to 2^31 like any other that leads beyond the end of the clip.
- An unreadable vector clip is reported as a vector clip, not as a super clip.
- Float SATD adds its coefficients in another order. The last digits differ, and a few blocks may settle on another vector.
- On CPUs with AVX-512 and on ARM the original rounds floats in two more places in another way: in the SADs, which may rarely lead
  to another vector, and in `FlowInter`, `FlowFPS` and `FlowBlur`. The port gives what the original gives with AVX2.
- The original on PyPI for Linux is built with GCC, which rounds floats otherwise than Clang in `Super` and `Degrain`: the last
  digits differ, by 4e-6 of the value at most, or of 0.01 where it is smaller. The port gives what the original built with Clang
  gives. All other float results were equal in the tests.
- `SADMask` and `OcclusionMask` with a `gamma` other than 1 may be a step off on Windows and Macs, also with 8 to 16 bits, where
  the original calculates less exactly than on Linux.
- The plugin stays in memory until the process ends, also when VapourSynth unloads it: Blood's runtime could not be removed
  without a crash.
- With a negative `lsad` of great size the original's penalties are undefined. The port does on ARM, too, what x86 makes of them.

The port gives the same bits on every system, floats included.

Oddities of the original are kept. [UPSTREAM-FINDINGS.md](UPSTREAM-FINDINGS.md) lists them, with programs that show them.

## Deviations

With its default arguments the motion search takes shortcuts, and about half of the vectors are not the original's, a quarter by
more than a pixel. They match about as well, as the tables below show.

This concerns `Analyse` and `AnalyseMany` with `search=2`, `searchparam` up to 2, `pelsearch` up to `pel`, more than one level,
and neither `trymany` nor a negative `lsad`, and `Recalculate` with `search=2` and `searchparam` up to 2, all of them with
blocks of at least 64 pixels. Any other search, such as `search=1`, finds the original's vectors bit for bit. A SAD is always
the true one of its vector, chroma included, and what the other filters make of a vector clip does not change. Within these
bounds `pelsearch`, and for `Recalculate` also `searchparam`, make no difference; a `pelsearch` of more than `pel` gives the
original's wider search. Blocks of 4x4 and 8x4 would lose 1 to 3 % in SAD.

- Vectors are refined by luma alone. Chroma has its say about the vector to start from, and about whether the refined one is
  better. `mvlambda` shrinks by the share of chroma, since it is weighed against luma alone; it stays that small for the choice
  of the start and for the wide search after a bad match, where chroma counts. Where luma cannot tell two vectors apart, chroma no
  longer decides: on a made-up clip that moves by exactly half a step of a vector the SADs rose by up to half.
- Coarser levels try a hexagon and the 8 vectors around its best one instead of all up to 2 pixels away. The finest level
  tries the 4 next to the start, and only if one of them is better the 8 around it.
- The finest level does not try the zero vector for its own sake, since the coarser ones did, unless `globalmv` is off.
- `pnew` counts two thirds: a shorter search finds fewer blocks that only look alike.
- A block is not refined at all if its start matches about as well as the better one of two neighbours did in the end: hardly
  worse for small blocks, up to a tenth worse from 16x16 on. It has to be a fair match, too, with a SAD of at most 7/4 `lsad`.
- `Recalculate` takes the same shortcuts as the finest level, but always refines what is above `thsad`. `pnew` counts half.

Measured with `bench/quality.py` on the first 7 frames of six 1080p clips (blue_sky, crowd_run, ducks_take_off, old_town_cross,
park_joy, pedestrian_area), 4:2:0 with 8 bits, with noise added, `pel=2`: `AnalyseMany` with radius 2, then `Degrain` with
`thsad=600` and `thscd1=1200`. Mean SAD of all vectors against the original's, and the change in PSNR against the clean clip in
dB. "Others" is the share of vectors that are not the original's, "far" that of those off by more than a pixel. Other formats,
SATD and other values of `pel` were not measured this way.

| Grid | Noise | SAD | Y | U | V | Worst clip and plane | Others | Far |
|---|---|---|---|---|---|---|---|---|
| 16/8 | 1 | -0.25 % | -0.023 | -0.014 | -0.014 | -0.067 | 42 % | 17 % |
| 16/8 | 3 | -0.16 % | -0.013 | -0.006 | -0.002 | -0.021 | 46 % | 21 % |
| 16/8 | 8 | -0.50 % | +0.047 | +0.049 | +0.049 | +0.011 | 53 % | 27 % |
| 8/4 | 1 | +0.07 % | -0.007 | -0.024 | -0.017 | -0.063 | 48 % | 23 % |
| 8/4 | 3 | +0.13 % | +0.002 | -0.003 | +0.005 | -0.018 | 52 % | 26 % |
| 8/4 | 8 | -0.13 % | +0.009 | +0.026 | +0.027 | +0.005 | 60 % | 33 % |

`Recalculate` after the original's `AnalyseMany`, at noise 3:

| Grid | SAD | Y | U | V | Worst clip and plane | Others | Far |
|---|---|---|---|---|---|---|---|
| 16/8 to 8/4 | +0.29 % | +0.011 | -0.011 | +0.010 | -0.051 | 31 % | 3 % |

On a real video, 1080p with 8 bits, the pictures of `Degrain` came out 53 to 54 dB from the original's, at default arguments.
Those of `Compensate`, `FlowFPS` and `FlowBlur`, which show single blocks as they are, were 40 to 42 dB from it, with samples
that differ by up to 170.

On two of the clips above `Analyse` runs at 231 % (park_joy) and 249 % (old_town_cross) of the original's speed, that of `main`
at 146 % and 142 %. More under [Speed](#speed).

## Tests

```sh
blood check && blood lint && blood test --release
PYTHON=path/to/venv/bin/python tests/run.sh build/mvub.so --near
```

- `tests/compare.py` runs both plugins side by side, about 2800 cases in each of ten formats, and compares every pixel,
  property and error message. It needs Python with VapourSynth, numpy and the original (`pip install vapoursynth-mvutensils`).
  `--near` allows other vectors where the usual search has shortcuts, and nowhere else. The original then measures them: it must
  come to the same SADs, and these must not be much higher than those of its own vectors. On the pictures of extreme contrast
  only the first is asked for.
  With `--digest DIR` it writes checksums of the port's results instead, which must be the same on every system. Each release
  has passed both on all three.
- `tests/unload.py` lets VapourSynth unload the plugin while threads that used it live on.
- `blood test` does not know the original. It checks the vector kernels against plain formulas on random blocks, and
  properties that must hold in any case: the weights of overlapping blocks add up at every pixel, those of `Degrain` to 256,
  and no vector that passes the validation leads out of the padded planes. The first and the last go through every block size.
  Whatever the kernels read or write there lies between two pages of memory that nobody may touch.
- Where there are few enough cases, the tests try all of them: all pairs of samples for SAD, every share of a vector, the place
  every vector leads to, the divisions of `FlowBlur`, and the times of the first 260,000 new frames, three hours of film, at all
  usual frame rates.
- Functions that run once a frame, plane or row state what they need and promise (`requires`, `ensures`), also in the finished
  plugin. A broken promise becomes an error of that frame, "internal error, please report it", and not a wrong picture.
- `tests/search_tests.blood` holds the motion search against `tests/plain_search.blood`, which takes the same decisions one
  after the other and is easy to check by eye: random small pictures, grids and arguments, whose vectors and SADs must be the
  same. The planes lie between pages that nobody may touch, so a search that leaves them crashes the test. Without `--release`
  this takes too long.

## Speed

Frames per second, original / port, 1920x1080, `blksize=16`, `overlap=8` unless stated, on a synthetic picture:

| Filter | 8 bits | 16 bits | float | 8 bits, 4 threads |
|---|---|---|---|---|
| `Super`, pel 2 | 667 / 740 (111 %) | 532 / 464 (87 %) | 316 / 280 (89 %) | 1497 / 1596 (107 %) |
| `Super`, pel 1, one level | 2777 / 2625 (95 %) | 2076 / 2124 (102 %) | 1185 / 1224 (103 %) | 3966 / 4293 (108 %) |
| `Analyse` | 132 / 274 (207 %) | 89.5 / 207 (231 %) | 58.2 / 154 (265 %) | 418 / 847 (202 %) |
| `Analyse`, 8/4, SATD | 40.0 / 71.6 (179 %) | 36.4 / 58.8 (161 %) | 19.3 / 47.6 (246 %) | 129 / 227 (176 %) |
| `Recalculate`, 8/4 | 85.4 / 211 (247 %) | 72.2 / 162 (225 %) | 64.6 / 137 (212 %) | 270 / 617 (229 %) |
| `Degrain1` | 401 / 469 (117 %) | 324 / 326 (101 %) | 305 / 300 (98 %) | 1317 / 1496 (114 %) |
| `Degrain2` | 314 / 353 (112 %) | 231 / 245 (106 %) | 187 / 192 (103 %) | 1015 / 1156 (114 %) |
| `Compensate` | 946 / 910 (96 %) | 701 / 688 (98 %) | 605 / 575 (95 %) | 2106 / 2057 (98 %) |
| `Flow` | 514 / 851 (166 %) | 343 / 775 (226 %) | 248 / 662 (267 %) | 1315 / 2134 (162 %) |
| `FlowBlur` | 44.0 / 419 (953 %) | 40.8 / 325 (798 %) | 27.2 / 367 (1347 %) | 117 / 1033 (881 %) |
| `FlowInter` | 164 / 201 (123 %) | 129 / 181 (141 %) | 97.4 / 169 (174 %) | 436 / 544 (125 %) |
| `FlowFPS` | 202 / 260 (129 %) | 161 / 238 (148 %) | 126 / 220 (174 %) | 622 / 777 (125 %) |
| `SADMask` | 1646 / 1985 (121 %) | 1746 / 1979 (113 %) | 1576 / 1978 (126 %) | 4553 / 5911 (130 %) |
| `SCDetection` | 3503 / 3698 (106 %) | 3628 / 3776 (104 %) | 3576 / 3860 (108 %) | 8859 / 8853 (100 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 34.3 / 64.2 (187 %) | 22.4 / 45.9 (205 %) | 14.7 / 34.1 (232 %) | 104 / 192 (185 %) |

The search, `Recalculate` and the last row are those of this branch. The other filters were measured on `main` and are the same.

The synthetic picture suits the flow filters of the port. Where 8 neighbours have the same vector it loads them at once, and
there nearly all have. Real motion is less even, which shows most in `FlowBlur`. The filters alone, port against original, 1080p
with 8 bits, one thread:

| Filter | Ryzen 9600X, synthetic | the same, three places of a real video | EPYC 7543, synthetic | the same, six real clips |
|---|---|---|---|---|
| `Flow` | 175 % | 142 to 166 % | 207 % | 143 to 208 % |
| `FlowBlur` | 956 % | 170 to 193 % | 718 % | 229 to 390 % |
| `FlowInter` | 126 % | 102 to 116 % | 189 % | 128 to 175 % |
| `FlowFPS` | 129 % | 102 to 114 % | 170 % | 121 to 172 % |

On the EPYC, which has no AVX-512, the original was that from PyPI.

Whole chains on a real video, 1080p with 8 bits, each row with all it takes from `Super` on:

| Chain | 1 thread | 12 threads |
|---|---|---|
| `Degrain`, radius 1 | 46.3 / 83.0 (179 %) | 299 / 441 (148 %) |
| `Degrain`, radius 2 | 23.5 / 45.0 (192 %) | 167 / 280 (168 %) |
| `Degrain`, radius 3 | 15.8 / 29.9 (190 %) | 111 / 192 (173 %) |
| `Degrain`, radius 2, 8/4 | 7.4 / 12.6 (170 %) | 54.0 / 89.0 (165 %) |
| `Degrain`, radius 2, `Recalculate` to 8/4 | 13.7 / 22.5 (164 %) | 94.2 / 132 (140 %) |
| `Compensate` | 103 / 167 (162 %) | 489 / 681 (139 %) |
| `FlowFPS` to twice the rate | 74.1 / 104 (141 %) | 469 / 653 (139 %) |
| `FlowBlur` | 32.6 / 56.9 (175 %) | 205 / 326 (159 %) |

Measured on an AMD Ryzen 5 9600X, 6 cores with 12 threads, one thread unless stated, both plugins in turn, the best of 3 rounds.
The original was built from source with clang 23 and uses AVX-512 there, the port AVX2. Without AVX-512 the original's flow filters
alone came to 78 to 89 % of their speed on the real video. The port uses AVX-512 if it is built with the variable `BLOOD_CPU=native`;
that made `FlowBlur` 11 % faster there and the other flow filters 4 % at most. On an EPYC 7543, which has no AVX-512, `main` ran the
last row of the first table at 133 % of the original's speed, with 8 bits and one thread.

On an Apple M4 with macOS 27, 8 bits, one thread, against the original from PyPI:

| Filter | original / port |
|---|---|
| `Super`, pel 2 | 469 / 641 (137 %) |
| `Super`, pel 1, one level | 5232 / 5220 (100 %) |
| `Analyse` | 151 / 319 (211 %) |
| `Analyse`, 8/4, SATD | 30.2 / 73.8 (244 %) |
| `Recalculate`, 8/4 | 103 / 203 (196 %) |
| `Degrain1` | 106 / 339 (321 %) |
| `Degrain2` | 72.6 / 264 (363 %) |
| `Compensate` | 287 / 482 (168 %) |
| `Flow` | 202 / 650 (322 %) |
| `FlowBlur` | 39.2 / 245 (626 %) |
| `FlowInter` | 66.9 / 138 (206 %) |
| `FlowFPS` | 83.5 / 172 (206 %) |
| `SADMask` | 2254 / 2615 (116 %) |
| `SCDetection` | 7265 / 7970 (110 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 24.7 / 60.1 (243 %) |

On Intel processors: GitHub's Xeons 8370C and 8573C gave much the same picture as AMD's. On its Mac with a Core i7-8700B of 2018
the last row of the first table ran at 129 to 145 % of the original's speed, but `Compensate` with 8 bits at half of it.

`bench/versus.py build/mvub.so --rounds 3` repeats the first column, `--fmt` and `--threads` give the others. It runs on a
synthetic picture; `--clip FILE.y4m` takes a real one.
`bench/quality.py` denoises real clips with both plugins and compares the pictures. `bench/video.py VIDEO port=build/mvub.so`
compares the results on any video, and the speed; it needs `pip install vapoursynth-bestsource`.

Blood's `std.simd` has no `vpsadbw`, the instruction for sums of absolute differences. `block.blood` writes them in a form
that LLVM 19 turns into it. Another version of LLVM may not, which would show only in the speed. For ARM Macs they are written
with `udot`.

## Source

| File | Contents |
|---|---|
| `plugin.blood` | the plugin, its filters and callbacks |
| `vs.blood` | the VapourSynth API |
| `filter.blood` | what all filters share: arguments, instances, requests |
| `px.blood` | sample types, raw rows, elementwise kernels |
| `pyramid.blood`, `super.blood` | super clips: geometry, planes, making them |
| `field.blood` | vector clips: layout, validation, scene changes |
| `block.blood`, `search.blood` | SAD and SATD, the block search |
| `analyse.blood`, `recalculate.blood` | the filters around the search |
| `mosaic.blood` | laying overlapping blocks into a plane |
| `enlarge.blood` | scaling values of blocks up to pixels |
| `flow.blood` | a vector for every pixel, what the flow filters share, and `Flow` |
| `blur.blood` | `FlowBlur`: the mean along two vectors |
| `between.blood`, `flowinter.blood`, `flowfps.blood` | pictures between two others, and the filters that draw them |
| `degrain.blood`, `compensate.blood`, `mask.blood`, `scdetection.blood` | the filters that use vectors |

## License

GPL-2.0-or-later, like the original. See [LICENSE](LICENSE). The algorithms come from MVTools, whose sources name Manao and
A.G. Balakhnin (Fizick) as authors, and from mvutensils by myrsloik.
