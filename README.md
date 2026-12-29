# mvutensils in Blood

A port of [mvutensils](https://github.com/myrsloik/mvutensils) v12, the motion vector filters for
[VapourSynth](https://www.vapoursynth.com), from C++ to [Blood](https://github.com/anomalyco/blood). The Depan filters
are not part of it.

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
branch [`fast`](https://github.com/theChaosCoder/mvu-blood/tree/fast), whose search takes less time and finds other vectors, which match about as well.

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

## Tests

```sh
blood check && blood lint && blood test --release
PYTHON=path/to/venv/bin/python tests/run.sh build/mvub.so
```

Against the original, and in the real VapourSynth:

- `tests/compare.py` runs both plugins side by side, about 3700 cases in each of eleven formats, and compares every pixel,
  property and error message. Some of the clips are changed by hand, as no filter would make them. It needs Python with VapourSynth, numpy
  and version 12 of the original. PyPI does not have that yet: `pip install git+https://github.com/myrsloik/mvutensils@09c4fb0`
  builds it, with Clang or GCC and FFTW. With `--digest DIR` it writes checksums of the port's results instead, which must be the
  same on every system. Each release has passed both on all three.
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
- `tests/search_tests.blood` holds the motion search against `tests/plain_search.blood`, which leaves nothing out and is easy to
  check by eye: random small pictures, grids and arguments, whose vectors and SADs must be the same. `tests/super_tests.blood`
  does so with every pixel of a super clip and the formulas. Without `--release` this takes too long.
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
| `Analyse` | 134 / 179 (133 %) | 91.5 / 122 (133 %) | 59.5 / 87.8 (148 %) | 421 / 568 (135 %) |
| `Analyse`, 8/4, SATD | 40.3 / 52.6 (130 %) | 35.4 / 35.9 (102 %) | 19.8 / 28.0 (141 %) | 131 / 171 (130 %) |
| `Recalculate`, 8/4 | 85.3 / 163 (191 %) | 72.7 / 125 (172 %) | 65.3 / 98.8 (151 %) | 277 / 505 (182 %) |
| `Degrain1` | 401 / 469 (117 %) | 324 / 326 (101 %) | 305 / 300 (98 %) | 1317 / 1496 (114 %) |
| `Degrain2` | 314 / 353 (112 %) | 231 / 245 (106 %) | 187 / 192 (103 %) | 1015 / 1156 (114 %) |
| `Compensate` | 946 / 910 (96 %) | 701 / 688 (98 %) | 605 / 575 (95 %) | 2106 / 2057 (98 %) |
| `Flow` | 514 / 851 (166 %) | 343 / 775 (226 %) | 248 / 662 (267 %) | 1315 / 2134 (162 %) |
| `FlowBlur` | 44.0 / 419 (953 %) | 40.8 / 325 (798 %) | 27.2 / 367 (1347 %) | 117 / 1033 (881 %) |
| `FlowInter` | 164 / 201 (123 %) | 129 / 181 (141 %) | 97.4 / 169 (174 %) | 436 / 544 (125 %) |
| `FlowFPS` | 202 / 260 (129 %) | 161 / 238 (148 %) | 126 / 220 (174 %) | 622 / 777 (125 %) |
| `SADMask` | 1646 / 1985 (121 %) | 1746 / 1979 (113 %) | 1576 / 1978 (126 %) | 4553 / 5911 (130 %) |
| `SCDetection` | 3503 / 3698 (106 %) | 3628 / 3776 (104 %) | 3576 / 3860 (108 %) | 8859 / 8853 (100 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 34.5 / 43.6 (127 %) | 22.8 / 29.6 (130 %) | 14.8 / 20.9 (141 %) | 106 / 135 (127 %) |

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
| `Degrain`, radius 1 | 46.3 / 55.4 (120 %) | 299 / 325 (109 %) |
| `Degrain`, radius 2 | 23.5 / 28.8 (122 %) | 167 / 186 (112 %) |
| `Degrain`, radius 3 | 15.8 / 19.0 (120 %) | 111 / 123 (111 %) |
| `Degrain`, radius 2, 8/4 | 7.4 / 9.8 (133 %) | 54.0 / 67.4 (125 %) |
| `Degrain`, radius 2, `Recalculate` to 8/4 | 13.7 / 17.3 (126 %) | 94.2 / 106 (113 %) |
| `Compensate` | 103 / 108 (105 %) | 489 / 532 (109 %) |
| `FlowFPS` to twice the rate | 74.1 / 81.6 (110 %) | 469 / 505 (108 %) |
| `FlowBlur` | 32.6 / 44.2 (136 %) | 205 / 268 (131 %) |

Measured on an AMD Ryzen 5 9600X, 6 cores with 12 threads, one thread unless stated, both plugins in turn, the best of 3 rounds.
The original was built from source with clang 23 and uses AVX-512 there, the port AVX2. Without AVX-512 the original's flow filters
alone came to 78 to 89 % of their speed on the real video. The port uses AVX-512 if it is built with the variable `BLOOD_CPU=native`;
that made `FlowBlur` 11 % faster there and the other flow filters 4 % at most. On an EPYC 7543, which has no AVX-512, `main` ran the
last row of the first table at 133 % of the original's speed, with 8 bits and one thread.

On an Apple M4 with macOS 27, one thread, version 12, the original built from source with Apple's Clang, original / port:

| Filter | 8 bits | 16 bits |
|---|---|---|
| `Super`, pel 2 | 409 / 583 (142 %) | 406 / 431 (106 %) |
| `Super`, pel 1, one level | 3986 / 3872 (97 %) | 2938 / 3027 (103 %) |
| `Analyse` | 161 / 195 (121 %) | 105 / 128 (122 %) |
| `Analyse`, 8/4, SATD | 34.7 / 47.7 (137 %) | 13.8 / 21.6 (157 %) |
| `Recalculate`, 8/4 | 124 / 166 (135 %) | 114 / 142 (124 %) |
| `Degrain1` | 102 / 317 (311 %) | 143 / 206 (144 %) |
| `Degrain2` | 71.6 / 251 (351 %) | 145 / 154 (106 %) |
| `Compensate` | 290 / 462 (160 %) | 492 / 569 (116 %) |
| `Flow` | 191 / 647 (339 %) | 195 / 629 (322 %) |
| `FlowBlur` | 42.0 / 272 (646 %) | 41.4 / 256 (618 %) |
| `FlowInter` | 65.4 / 140 (214 %) | 65.4 / 132 (201 %) |
| `FlowFPS` | 82.3 / 179 (217 %) | 81.9 / 166 (203 %) |
| `SADMask` | 2004 / 2188 (109 %) | 2386 / 2160 (91 %) |
| `SCDetection` | 4665 / 5182 (111 %) | 5065 / 5463 (108 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 27.2 / 44.9 (165 %) | 23.9 / 28.2 (118 %) |

Whole chains on a real video there, 1280x720 with 8 bits:

| Chain | 1 thread | 10 threads |
|---|---|---|
| `Degrain`, radius 1 | 74.6 / 116 (156 %) | 363 / 574 (158 %) |
| `Degrain`, radius 2 | 40.5 / 63.4 (157 %) | 208 / 323 (155 %) |
| `Degrain`, radius 3 | 28.0 / 43.1 (154 %) | 141 / 222 (157 %) |
| `Degrain`, radius 2, 8/4 | 17.5 / 22.9 (131 %) | 91.0 / 125 (137 %) |
| `Degrain`, radius 2, `Recalculate` to 8/4 | 31.4 / 39.1 (124 %) | 147 / 198 (134 %) |
| `Compensate` | 157 / 205 (130 %) | 685 / 959 (140 %) |
| `FlowFPS` to twice the rate | 111 / 160 (144 %) | 526 / 833 (158 %) |
| `FlowBlur` | 46.7 / 84.0 (180 %) | 227 / 448 (197 %) |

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
