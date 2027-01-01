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
work in the other, except those made with `fast=1`.

```py
import vapoursynth as vs
core = vs.core
core.std.LoadPlugin("/path/to/mvub.so")

sup = core.mvub.Super(clip, blksize=16, overlap=8)
vectors = core.mvub.AnalyseMany(sup, radius=2)
clean = core.mvub.Degrain(clip, sup, vectors, thsad=300)
```

With `fast=1` in `Super` this takes about a third of the time, with other vectors: see [The fast way](#the-fast-way).

## Download

The [releases](https://github.com/theChaosCoder/mvu-blood/releases) have the finished plugin for 64-bit systems. Those named `-fast` are made from the
branch [`fast`](https://github.com/theChaosCoder/mvu-blood/tree/fast), whose search takes less time and finds other vectors, which match about as well.

| File | Needs |
|---|---|
| `linux-x64` | AVX2 and glibc 2.34 or newer, for example Debian 12 or Ubuntu 22.04 |
| `linux-arm64` | a CPU with the dot product instructions, as a Raspberry Pi 5 has, but not a 4, and glibc 2.34 or newer |
| `windows-x64` | AVX2, Windows 10 or 11, and the Visual C++ runtime, as VapourSynth does |
| `macos-arm64` | macOS 15 |

Releases whose number begins with 11 follow version 11 of the original and have no `linux-arm64`.

macOS refuses to load what a browser has downloaded, until `xattr -d com.apple.quarantine mvub.dylib` allows it.

## Building

Needs Blood 0.0.30 and its tools: Clang and LLD 16 or newer on Linux (18 or newer on ARM), Xcode's command line tools on a Mac,
and on Windows Clang and LLD 22 or newer, Visual Studio's C++ build tools and a Windows SDK.

```sh
blood pkg fetch    # once, for the tests' library
blood build mvutensils_blood --emit cdylib --opt 3 -o build/mvub.so
```

- Windows: the name ends in `.dll`. Add `--lto thin`, or the search is slow. An older Clang makes it slow in any case.
- Mac: the name ends in `.dylib`. For Intel Macs, which have no release, set `ARM_MAC` in `src/px.blood` to false and add
  `--target macos-x64`; this works on ARM Macs only.
- Linux on ARM: set `ARM_LINUX` in `src/px.blood` to true and change `0u8` to `255u8` in `src/x86.blood`. Without the second the build
  ends with an error of LLVM.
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

## The fast way

`Super` has one more argument, `fast`. With `fast=1` the usual chain for denoising takes about a third of the time:

```py
sup = core.mvub.Super(clip, blksize=16, overlap=8, fast=1)
vectors = core.mvub.AnalyseMany(sup, radius=2)
clean = core.mvub.Degrain(clip, sup, vectors, thsad=400)
```

`Analyse`, `AnalyseMany` and `Degrain` see by the super clip that it was made that way. **The results are not those of the original.**
Vectors, SADs and pictures are others. The pictures are about as close to clean ones or closer, see below. Without `fast` nothing
changes.

It takes GRAY and YUV420 of 8 to 16 bits and up to 16384 pixels either way, with `pel=2`, `blksize=16` and `overlap=8`, and a radius
of 4 at most. Everything else ends with an error that says so. `Degrain` takes only vectors that were found in such a super clip with it,
not those of `Recalculate`.

The other filters of the port refuse such a super clip but take the vectors, together with a usual super clip of the same `pad`. **Do not
give these vectors to the original's filters.** They do not know how they are stored, take every frame for a scene change and return the
source without an error, and `DepanAnalyse` finds no motion. Scripts that read `MVUtensilsAnalysisVectors` or `MVUtensilsAnalysisSAD`
find neither.

Speed of the three filters together, six clips of 1080p in 8 bits, radius 2. Each figure is the mean of the clips, in frames per second:

| | Threads | original | usual way | fast way | against the original | against the usual way |
|---|---:|---:|---:|---:|---:|---:|
| EPYC 7543 | 1 | 5.0 | 6.4 | 24 | 3.9 to 5.4 times | 3.3 to 4.0 times |
| EPYC 7543, 4 cores | 4 | 17 | 23 | 86 | 4.0 to 6.2 times | 3.1 to 4.8 times |
| Apple M4 | 1 | 19 | 35 | 109 | 4.9 to 6.8 times | 2.8 to 3.6 times |
| Apple M4 | 10 | 96 | 179 | 535 | 4.8 to 6.3 times | 2.7 to 3.4 times |

The EPYC is a shared server, whose figures vary by some 15 %. On Windows, where the fast way has to do without three instructions, it was
not measured. 10 and 16 bits take about a quarter more time than 8 on the M4, and a super clip has 5 MB a frame instead of 14, or 11
instead of 28 in 16 bits.

Closeness to the clean picture, PSNR of luma in dB. Noise with a deviation of 3 was added to the clips, and each side had the `thsad` that
suits it best, out of nine from 200 to 680:

| | original | fast way | |
|---|---:|---:|---:|
| `crowd_run` | 39.85 | 40.00 | +0.15 |
| `ducks_take_off` | 39.31 | 39.53 | +0.22 |
| `old_town_cross` | 40.06 | 40.21 | +0.16 |
| `park_joy` | 40.70 | 41.04 | +0.35 |
| `blue_sky` | 43.17 | 43.86 | +0.69 |
| `pedestrian_area` | 41.89 | 42.60 | +0.71 |

At the same `thsad`, PSNR was no lower at any of the nine on these clips, nor SSIM at the four that were tried. With the best `thsad` for
each, chroma gains more than luma. On another clip, buildings full of fine regular lines, luma was up to 0.6 dB worse or 0.3 dB better at
the same `thsad`, depending on it, and about equal (-0.04 to +0.25 dB) where each side had the one that suits it best. Repeating
patterns are the hard case, because the search does not see the finest detail.

What is different:

- The search is turned inside out. Instead of trying many vectors for a block, it takes a vector and tries it for a tile of 7x4 blocks
  at once, so that blocks that overlap share their SADs. It works on means of 2x2 pixels of luma. For odd vectors it moves the tile
  by a pixel, not the reference, so one plane is enough.
- Half pixels are not tried. They come out of the SADs on both sides of the best whole pixel.
- The SADs, on which `thsad` depends, are then taken on the pixels themselves, from half the rows of luma and a quarter of those of
  chroma, and brought to the scale of the others.
- `Super` stores whole pixels only, U and V in turn, and small pictures of plain means.
- `Degrain` goes by cells of 8x8 pixels, in which four blocks lie on each other. Each cell is the plain mean of what they predict,
  without a window. Blocks with the same vector are taken together, so that their pixels are read once: at least two in more than half
  of the cells, all four in about a tenth. Half pixels are made on the way.

In flat areas, black bars for instance, most vectors are as good as any other, and the fast way often takes one of a neighbour.
`VectorLengthMask` shows them. `Degrain` gives the same picture with each, except where such a block touches the picture, as in bars
whose height is a multiple of 8: up to five rows at the edge of the bar can change by a few steps, in single pixels by up to 27 of 255.
The original does that, too, in fewer pixels.

Some arguments have nothing to act on there:

- `Super`: `onelevel`, `sharp` and `rfilter` do nothing, and `pelclip` is refused. A `pad` above 16 changes nothing, and of two
  different ones below that the smaller counts both ways.
- `Analyse` and `AnalyseMany`: `search`, `searchparam`, `pelsearch`, `plevel`, `globalmv`, `pnew`, `pzero`, `pglobal`, `badsad`,
  `badrange`, `meander` and `trymany` do nothing, and `chroma` only decides whether the SADs count it. `levels` may be 0 or 1, `satd=1` is
  refused. `mvlambda` and `lsad` count up to 20000 and 16000.
- `Degrain`: a `limit` is refused.

## Tests

```sh
blood check && blood lint && blood test --release
PYTHON=path/to/venv/bin/python tests/run.sh build/mvub.so
```

Against the original, and in the real VapourSynth:

- `tests/compare.py` runs both plugins side by side, about 3700 cases in each of eleven formats, and compares every pixel,
  property and error message. Some of the clips are changed by hand, as no filter would make them. The fast way, which the original
  does not have, is held against the usual one: its pictures must be about as close to one without noise, and the same in whatever
  order and by however many threads they are made. It needs Python with VapourSynth, numpy
  and version 12 of the original. PyPI does not have that yet: `pip install git+https://github.com/myrsloik/mvutensils@09c4fb0`
  builds it, with Clang or GCC and FFTW. With `--digest DIR` it writes checksums of the port's results instead, which must be the
  same on every system. Each release has passed both on all of its systems.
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
- `tests/quick_tests.blood` checks the fast way: the planes of its super clip, its SADs and every pixel that its `Degrain` mixes against
  plain formulas, in all depths, and its search on small pictures against one that tries every vector. It runs the whole fast way in
  planes that end where the memory of the process does, with vectors that lead far away, too.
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

| Filter | 8 bits | 10 bits | 16 bits | float |
|---|---|---|---|---|
| `Super`, pel 2 | 433 / 613 (142 %) | 426 / 590 (138 %) | 419 / 449 (107 %) | 332 / 310 (93 %) |
| `Super`, pel 1, one level | 4144 / 4026 (97 %) | 3033 / 2605 (86 %) | 3052 / 3079 (101 %) | 1643 / 1559 (95 %) |
| `Analyse` | 165 / 245 (148 %) | 107 / 193 (180 %) | 107 / 194 (182 %) | 63.6 / 123 (194 %) |
| `Analyse`, 8/4, SATD | 35.3 / 48.7 (138 %) | 14.0 / 22.4 (160 %) | 14.0 / 22.3 (159 %) | 22.1 / 21.1 (95 %) |
| `Recalculate`, 8/4 | 126 / 173 (137 %) | 116 / 149 (129 %) | 116 / 148 (128 %) | 82.6 / 103 (125 %) |
| `Degrain1` | 104 / 526 (505 %) | 147 / 290 (197 %) | 148 / 288 (194 %) | 108 / 231 (214 %) |
| `Degrain2` | 73.4 / 375 (511 %) | 146 / 199 (136 %) | 148 / 208 (141 %) | 103 / 174 (169 %) |
| `Compensate` | 302 / 964 (319 %) | 510 / 728 (143 %) | 510 / 594 (117 %) | 230 / 475 (207 %) |
| `Flow` | 200 / 673 (337 %) | 201 / 638 (318 %) | 201 / 630 (313 %) | 191 / 616 (323 %) |
| `FlowBlur` | 42.7 / 279 (653 %) | 42.7 / 263 (616 %) | 42.8 / 262 (613 %) | 44.9 / 299 (666 %) |
| `FlowInter` | 67.4 / 145 (215 %) | 66.4 / 135 (203 %) | 66.9 / 135 (202 %) | 75.0 / 122 (163 %) |
| `FlowFPS` | 83.9 / 182 (217 %) | 82.9 / 170 (205 %) | 83.5 / 170 (204 %) | 93.7 / 153 (164 %) |
| `SADMask` | 2228 / 2275 (102 %) | 2457 / 2283 (93 %) | 2423 / 2217 (92 %) | 1722 / 2487 (144 %) |
| `SCDetection` | 5289 / 5265 (100 %) | 5361 / 5529 (103 %) | 5227 / 5522 (106 %) | 5315 / 5502 (104 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 27.9 / 57.1 (205 %) | 24.4 / 41.8 (171 %) | 24.3 / 41.9 (172 %) | 14.9 / 28.1 (189 %) |

Whole chains on a real video there, 1280x720 with 8 bits:

| Chain | 1 thread | 10 threads |
|---|---|---|
| `Degrain`, radius 1 | 79.5 / 139 (174 %) | 422 / 720 (171 %) |
| `Degrain`, radius 2 | 43.7 / 72.2 (165 %) | 247 / 400 (162 %) |
| `Degrain`, radius 3 | 29.8 / 47.7 (160 %) | 169 / 271 (160 %) |
| `Degrain`, radius 2, 8/4 | 18.5 / 24.8 (134 %) | 107 / 154 (144 %) |
| `Degrain`, radius 2, `Recalculate` to 8/4 | 32.2 / 45.2 (140 %) | 178 / 251 (141 %) |
| `Compensate` | 164 / 254 (155 %) | 811 / 1253 (154 %) |
| `FlowFPS` to twice the rate | 116 / 180 (155 %) | 617 / 989 (160 %) |
| `FlowBlur` | 48.4 / 93.7 (194 %) | 264 / 514 (195 %) |

The same video with grain added, `Degrain` with radius 3, run by `vspipe` and with the decoder and the grain in the time:

| Format | 1 thread | 10 threads |
|---|---|---|
| 8 bits | 24.7 / 45.6 (184 %) | 141 / 254 (180 %) |
| 10 bits | 21.6 / 34.5 (159 %) | 123 / 180 (146 %) |
| 16 bits | 21.6 / 34.7 (161 %) | 122 / 182 (149 %) |
| float | 13.4 / 23.4 (175 %) | 70.4 / 104 (148 %) |

On ARM Linux, a server with four Neoverse-N1 cores, one thread unless stated, version 12, original / port:

| Filter | 8 bits | 10 bits | 16 bits | float | 8 bits, 4 threads |
|---|---|---|---|---|---|
| `Super`, pel 2 | 132 / 141 (107 %) | 85.5 / 135 (158 %) | 85.8 / 101 (118 %) | 92.8 / 88.0 (95 %) | 435 / 420 (96 %) |
| `Super`, pel 1, one level | 851 / 769 (90 %) | 673 / 464 (69 %) | 666 / 578 (87 %) | 489 / 443 (91 %) | 1552 / 1371 (88 %) |
| `Analyse` | 8.7 / 62.0 (710 %) | 8.2 / 43.3 (530 %) | 8.2 / 43.0 (526 %) | 16.9 / 27.3 (162 %) | 28.9 / 193 (669 %) |
| `Analyse`, 8/4, SATD | 4.0 / 14.0 (352 %) | 3.7 / 5.5 (147 %) | 3.7 / 5.5 (147 %) | 4.2 / 6.2 (148 %) | 13.2 / 45.9 (347 %) |
| `Recalculate`, 8/4 | 13.7 / 48.4 (353 %) | 12.3 / 35.9 (293 %) | 12.3 / 36.0 (293 %) | 16.0 / 24.0 (150 %) | 45.2 / 154 (341 %) |
| `Degrain1` | 70.5 / 88.6 (126 %) | 53.2 / 54.1 (102 %) | 52.9 / 63.6 (120 %) | 42.9 / 53.2 (124 %) | 257 / 321 (125 %) |
| `Degrain2` | 48.0 / 62.5 (130 %) | 33.2 / 36.7 (111 %) | 32.7 / 28.1 (86 %) | 27.9 / 35.3 (127 %) | 175 / 232 (133 %) |
| `Compensate` | 145 / 186 (128 %) | 106 / 170 (161 %) | 107 / 171 (160 %) | 87.1 / 136 (156 %) | 420 / 536 (128 %) |
| `Flow` | 46.4 / 141 (303 %) | 67.2 / 138 (205 %) | 67.1 / 136 (203 %) | 68.3 / 130 (190 %) | 147 / 418 (285 %) |
| `FlowBlur` | 13.5 / 61.0 (453 %) | 13.8 / 58.0 (419 %) | 13.8 / 58.2 (420 %) | 14.4 / 62.0 (429 %) | 35.8 / 157 (439 %) |
| `FlowInter` | 17.1 / 31.6 (184 %) | 17.2 / 29.4 (171 %) | 17.2 / 29.3 (171 %) | 17.9 / 26.0 (145 %) | 50.2 / 86.9 (173 %) |
| `FlowFPS` | 21.6 / 40.1 (185 %) | 21.6 / 37.2 (172 %) | 21.6 / 37.1 (172 %) | 22.4 / 32.8 (147 %) | 69.4 / 128 (185 %) |
| `SADMask` | 369 / 511 (138 %) | 365 / 475 (130 %) | 407 / 468 (115 %) | 365 / 511 (140 %) | 968 / 1215 (125 %) |
| `SCDetection` | 1033 / 1110 (107 %) | 1028 / 1081 (105 %) | 1034 / 1072 (104 %) | 1041 / 1087 (104 %) | 1936 / 2023 (105 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 2.3 / 13.5 (583 %) | 2.1 / 8.9 (420 %) | 2.1 / 8.1 (386 %) | 3.9 / 6.1 (157 %) | 7.6 / 43.7 (572 %) |

The original is the file that its own workflow makes for ARM Linux, with GCC 14; its search is slow there. On the M4 above, built with
Clang, it is much closer to the port.

On Intel processors: GitHub's Xeons 8370C and 8573C gave much the same picture as AMD's. On its Mac with a Core i7-8700B of 2018
the last row of the first table ran at 129 to 145 % of the original's speed, but `Compensate` with 8 bits at half of it.

`bench/versus.py build/mvub.so --rounds 3` repeats the first column, `--fmt` and `--threads` give the others. It runs on a
synthetic picture; `--clip FILE.y4m` takes a real one.
`bench/quality.py` denoises real clips with both plugins and compares the pictures. `bench/video.py VIDEO port=build/mvub.so`
compares the results on any video, and the speed; it needs `pip install vapoursynth-bestsource`.

Blood's `std.simd` has no `vpsadbw`, the instruction for sums of absolute differences. `block.blood` writes them in a form
that LLVM 19 turns into it. Another version of LLVM may not, which would show only in the speed. For ARM they are written
with `udot`, and those of 16-bit samples with `uabd` and `uaddw`.

Where blocks of 16 and more overlap by half, as in `blksize=16, overlap=8`, neighbours share half of their pixels, and mostly look
around the same vector. There the search adds the SADs up from those of quarters, which it keeps for the next block and the next
row. Floats add up to another sum in another order, so for them the quarters only rule out vectors that cannot win. The results
are the same either way.

### Tiled filters of VapourSynth

VapourSynth's tiled filters (branch `tileadventures`, API 4.4) run together in bands of rows, so that the frame between two of them is
never written. The plugin does not use them, because there is little to nothing to gain:

- Tiles save memory traffic, and these filters mostly compute. At 3840x2160 with 16 bits on an EPYC 7543, `Analyse` takes 23 ns a
  pixel with one thread and 27 with all four. `Invert`, which does wait for memory, goes from 0.3 to 0.7 ns.
- The search cannot run in bands. Vectors point anywhere in other frames, and whether the scene changes is known only after the last
  block. `Super` hands its levels on as frame properties, which have to be there before the first row.
- `Degrain` already goes through the picture in rows of blocks.
- That leaves the one frame that `Degrain`, `Compensate` or a mask hands to a tiled filter. There that is at most 0.4 to 0.8 % of the
  time of a chain with radius 3, and nothing if the encoder or `resize` comes next.

The plugin runs on that branch as it is, with the same pictures. Scripts with several core filters in a row get faster by themselves.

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
