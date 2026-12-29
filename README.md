# mvutensils in Blood

A port of [mvutensils](https://github.com/myrsloik/mvutensils) v12, the motion vector filters for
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

Releases whose number begins with 11 follow version 11 of the original.

macOS refuses to load what a browser has downloaded, until `xattr -d com.apple.quarantine mvub.dylib` allows it.

## Building

Needs Blood 0.0.26 and its tools: Clang and LLD 16 or newer on Linux, Xcode's command line tools on a Mac, and on Windows Clang
and LLD 22 or newer, Visual Studio's C++ build tools and a Windows SDK.

```sh
blood pkg fetch    # once, for the tests' library
blood build mvutensils_blood --emit cdylib --opt 3 -o build/mvub.so
```

- Windows: the name ends in `.dll`. Add `--lto thin`, or the search is slow. An older Clang makes it slow in any case.
- Mac: the name ends in `.dylib`. For Intel Macs, which have no release, set `ARM_MAC` in `src/px.blood` to false and add
  `--target macos-x64`; this works on ARM Macs only.
- Linux: on a system with glibc 2.36 or newer the plugin needs that, too, unless the variable `BLOOD_NO_RELR=1` is set.

`.github/workflows/build.yml` does all of it, and makes a release of each tag.

## Differences from the original

For 8 to 16 bits the results are the same bit for bit, and so are the error messages. Exceptions:

- The motion search finds other vectors by default: see [Deviations](#deviations).
- `FlowFPS` with `num` or `den` 0, which means twice the rate, refuses clips of 2^62 frames per second and more with another
  message, since twice that does not fit in 64 bits.
- A super clip that was converted between 8 bits, 9 to 16 bits and float is refused. The original takes its planes for something
  else.
- Super clips whose properties were altered by hand may be refused with another message, or only when the damaged level is used.
  Where such clips, or vectors that are not whole numbers, make the original crash, the port goes on or refuses them.
- `Compensate` follows vectors of 2^23 steps and more, for which the original calculates with too few bits. Super clips whose
  frames have 17 to 31 bits are refused, which the original takes for 16.
- `Super` refuses a `pad` with which a row takes 2^28 bytes or more, or a plane 2^31 rows or more, those between the pixels counted.
  With most of these the original ends the process at the first frame.
- Float SATD adds its coefficients in another order. The last digits differ, and a few blocks may settle on another vector.
- On CPUs with AVX-512 and on ARM the original rounds floats in two more places in another way: in the SADs, which may rarely lead
  to another vector, and in `FlowInter`, `FlowFPS` and `FlowBlur`. The port gives what the original gives with AVX2.
- The original's wheels for Linux are built with GCC, which rounds floats otherwise than Clang in `Super` and `Degrain`: the last
  digits differ, by 4e-6 of the value at most, or of 0.01 where it is smaller. The port gives what the original built with Clang
  gives. All other float results were equal in the tests.
- `SADMask` and `OcclusionMask` with a `gamma` other than 1 may be a step off on Windows and Macs, also with 8 to 16 bits, where
  the original calculates less exactly than on Linux.
- The plugin stays in memory until the process ends, also when VapourSynth unloads it: Blood's runtime could not be removed
  without a crash.

The port gives the same bits on every system, floats included.

Oddities of the original are kept. [UPSTREAM-FINDINGS.md](UPSTREAM-FINDINGS.md) lists them, with programs that show them, and
what version 12 has fixed of what turned up in version 11.

## Deviations

With its default arguments the motion search takes shortcuts, and about half of the vectors are not the original's, a quarter by
more than a pixel. They match about as well, as the tables below show.

This concerns `Analyse` and `AnalyseMany` with `search=2`, `searchparam` up to 2, `pelsearch` up to `pel`, more than one level,
and no `trymany`, and `Recalculate` with `search=2` and `searchparam` up to 2, all of them with blocks of at least 64 pixels.
Any other search, such as `search=1`, finds the original's vectors bit for bit. A SAD is always the true one of its vector,
chroma included, and what the other filters make of a vector clip does not change. Within these bounds `pelsearch`, and for
`Recalculate` also `searchparam`, make no difference; a `pelsearch` of more than `pel` gives the original's wider search. Blocks
of 4x4 and 8x4 would lose 1 to 3 % in SAD.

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

Against the original, and in the real VapourSynth:

- `tests/compare.py` runs both plugins side by side, about 3700 cases in each of eleven formats, and compares every pixel,
  property and error message. Some of the clips are changed by hand, as no filter would make them. It needs Python with VapourSynth, numpy
  and version 12 of the original. PyPI does not have that yet: `pip install git+https://github.com/myrsloik/mvutensils@09c4fb0`
  builds it, with Clang or GCC and FFTW. With `--digest DIR` it writes checksums of the port's results instead, which must be the
  same on every system. Each release has passed both on all three.
  `--near` allows other vectors where the usual search has shortcuts, and nowhere else. The original then measures them: it must
  come to the same SADs, and these must not be much higher than those of its own vectors. On the pictures of extreme contrast
  only the first is asked for.
- `tests/leaks.py` runs the same cases with the port alone, and clips whose properties are missing or of another kind. Nothing may
  be left when VapourSynth frees the core, no frame that a filter was given may change, and several threads must get the same
  frames as one.
- `tests/unload.py` lets VapourSynth unload the plugin while threads that used it live on.

By the compiler:

- References to frames and nodes, memory from `malloc` and a filter in the making are linear types: `blood check` refuses code
  with a path, errors included, on which one is forgotten, released twice or used after it went. The properties of a frame and
  the planes of a super clip are tied to it, so nothing reads them once it is gone. A filter cannot fetch frames in the call
  that should request them either. Not covered are bare addresses, the `Clip` of a node, which may outlive that, what a finished
  filter holds, and traps, which skip the releases.
- Functions that run once a frame, plane or row state what they need and promise (`requires`, `ensures`), also in the finished
  plugin. A broken promise becomes an error of that frame, "internal error, please report it", and not a wrong picture.

By `blood test`, which does not know the original:

- `tests/host_tests.blood` runs every filter in `tests/stand_in.blood`, a stand-in for VapourSynth that counts who holds what. It
  lets one call after the other fail and tries good and bad values for every argument. Whatever happens, a filter must release
  what it holds, fetch only what it has requested, and write only to frames of its own. What all frames of a filter share, its
  settings and tables, can only be read by every other frame, so a write to it ends the test even when no other thread is near.
  `blood test --release --asan --skip-tag counts` looks for wrong addresses in whole filters, and `--tsan -k threads` for races
  between four threads. Both see only what the tests run.
- `tests/search_tests.blood` holds the motion search against `tests/plain_search.blood`, which takes the same decisions one after
  the other and is easy to check by eye: random small pictures, grids and arguments, whose vectors and SADs must be the same.
  `tests/super_tests.blood` does so with every pixel of a super clip and the formulas. Without `--release` this takes too long.
- The vector kernels are checked against plain formulas on random blocks. The weights of overlapping blocks must add up at every
  pixel, those of `Degrain` to 256, and no vector that passes the validation may lead out of the padded planes. Whatever is read
  or written there lies between two pages of memory that nobody may touch.
- `tests/wide_tests.blood` does the same for sizes, padding and vectors next to where 32 bits end, which no picture of the other
  tests comes near.
- Where there are few enough cases, the tests try all of them: all pairs of samples for SAD, every share of a vector, the place
  every vector leads to, the divisions of `FlowBlur`, every small grid of blocks, and the times of the first 260,000 new frames,
  three hours of film, at all usual frame rates.

By hand, on an ARM Mac: `tests/traps.py` counts the checks for overflow, bounds and null that the compiler has left in the fastest
loops. If a change brings them back, no pixel is different, but a filter can lose half of its speed.

## Speed

The figures are from version 11 of the original and of the port, but for those of the Apple M4, which are from version 12.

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

On an Apple M4 with macOS 27, one thread, version 12, the original built from source with Apple's Clang, original / port:

| Filter | 8 bits | 16 bits |
|---|---|---|
| `Super`, pel 2 | 407 / 552 (136 %) | 406 / 432 (106 %) |
| `Super`, pel 1, one level | 3795 / 3675 (97 %) | 2953 / 3148 (107 %) |
| `Analyse` | 159 / 332 (208 %) | 104 / 263 (252 %) |
| `Analyse`, 8/4, SATD | 34.5 / 78.5 (228 %) | 13.8 / 45.6 (330 %) |
| `Recalculate`, 8/4 | 123 / 211 (172 %) | 115 / 195 (170 %) |
| `Degrain1` | 102 / 310 (304 %) | 146 / 209 (143 %) |
| `Degrain2` | 71.5 / 247 (346 %) | 144 / 154 (106 %) |
| `Compensate` | 286 / 442 (154 %) | 485 / 579 (119 %) |
| `Flow` | 188 / 622 (331 %) | 196 / 631 (323 %) |
| `FlowBlur` | 41.8 / 268 (642 %) | 41.5 / 256 (616 %) |
| `FlowInter` | 65.3 / 138 (211 %) | 65.0 / 131 (201 %) |
| `FlowFPS` | 81.7 / 175 (215 %) | 81.6 / 167 (204 %) |
| `SADMask` | 2041 / 2148 (105 %) | 2396 / 2154 (90 %) |
| `SCDetection` | 4783 / 4993 (104 %) | 5029 / 5110 (102 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 27.1 / 66.6 (246 %) | 23.9 / 48.4 (203 %) |

Whole chains on a real video there, 1280x720 with 8 bits:

| Chain | 1 thread | 10 threads |
|---|---|---|
| `Degrain`, radius 1 | 74.6 / 151 (202 %) | 363 / 709 (195 %) |
| `Degrain`, radius 2 | 40.5 / 85.1 (210 %) | 208 / 424 (204 %) |
| `Degrain`, radius 3 | 28.0 / 58.4 (208 %) | 141 / 282 (200 %) |
| `Degrain`, radius 2, 8/4 | 17.5 / 30.0 (171 %) | 91.0 / 161 (177 %) |
| `Degrain`, radius 2, `Recalculate` to 8/4 | 31.4 / 47.1 (150 %) | 147 / 235 (160 %) |
| `Compensate` | 157 / 259 (165 %) | 685 / 1130 (165 %) |
| `FlowFPS` to twice the rate | 111 / 201 (181 %) | 526 / 952 (181 %) |
| `FlowBlur` | 46.7 / 105 (224 %) | 227 / 523 (230 %) |

On Intel processors: GitHub's Xeons 8370C and 8573C gave much the same picture as AMD's. On its Mac with a Core i7-8700B of 2018
the last row of the first table ran at 129 to 145 % of the original's speed, but `Compensate` with 8 bits at half of it.

`bench/versus.py build/mvub.so --rounds 3` repeats the first column, `--fmt` and `--threads` give the others. It runs on a
synthetic picture; `--clip FILE.y4m` takes a real one.
`bench/quality.py` denoises real clips with both plugins and compares the pictures. `bench/video.py VIDEO port=build/mvub.so`
compares the results on any video, and the speed; it needs `pip install vapoursynth-bestsource`.

Blood's `std.simd` has no `vpsadbw`, the instruction for sums of absolute differences. `block.blood` writes them in a form
that LLVM 19 turns into it. Another version of LLVM may not, which would show only in the speed. For ARM Macs they are written
with `udot`, and those of 16-bit samples with `uabd` and `uaddw`.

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
