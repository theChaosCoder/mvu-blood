# mvutensils in Blood

A port of [mvutensils](https://github.com/myrsloik/mvutensils) v11, the motion vector filters for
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

## Building

Needs Blood 0.0.25 and an x86-64 CPU with AVX2 (x86-64-v3).

```sh
blood pkg fetch    # once, for the tests' library
blood build mvutensils_blood --emit cdylib --opt 3 -o build/mvub.so
```

## Differences from the original

For 8 to 16 bits the results are the same bit for bit, and so are the error messages. Exceptions:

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
- On CPUs with AVX-512 the original rounds floats in two more places in another way: in the SADs, and in `FlowInter`, `FlowFPS`
  and `FlowBlur`. The port gives what the original gives without AVX-512. All other float results were equal in the tests.

Oddities of the original are kept. [UPSTREAM-FINDINGS.md](UPSTREAM-FINDINGS.md) lists them, with programs that show them.

## Tests

```sh
blood check && blood lint && blood test --release
PYTHON=path/to/venv/bin/python tests/run.sh $PWD/build/mvub.so super,analyse,recalculate,degrain,compensate,masks,scdetection,flow,flowinter,flowfps,flowblur,harsh
```

- `tests/compare.py` runs both plugins side by side, about 2800 cases in each of ten formats, and compares every pixel,
  property and error message. It needs Python with VapourSynth, numpy and the original (`pip install vapoursynth-mvutensils`).
- `blood test` does not know the original. It checks the vector kernels against plain formulas on random blocks, and
  properties that must hold in any case: the weights of overlapping blocks add up at every pixel, those of `Degrain` to 256,
  and no vector that passes the validation leads out of the padded planes. The first and the last go through every block size.
  Whatever the kernels read or write there lies between two pages of memory that nobody may touch.
- Where there are few enough cases, the tests try all of them: all pairs of samples for SAD, every share of a vector, the place
  every vector leads to, the divisions of `FlowBlur`, and the times of the first 260,000 new frames, three hours of film, at all
  usual frame rates.
- Functions that run once a frame, plane or row state what they need and promise (`requires`, `ensures`), also in the finished
  plugin. A broken promise becomes an error of that frame, "internal error, please report it", and not a wrong picture.
- `tests/search_tests.blood` holds the motion search against `tests/plain_search.blood`, which leaves nothing out and is easy to
  check by eye: random small pictures, grids and arguments, whose vectors and SADs must be the same. The planes lie between
  pages that nobody may touch, so a search that leaves them crashes the test. Without `--release` this takes too long.

## Speed

Frames per second, original / port, 1920x1080, `blksize=16`, `overlap=8` unless stated:

| Filter | 8 bits | 16 bits | float | 8 bits, 4 threads |
|---|---|---|---|---|
| `Super`, pel 2 | 112 / 81.2 (73 %) | 93.1 / 76.4 (82 %) | 96.0 / 110 (114 %) | 448 / 264 (59 %) |
| `Super`, pel 1, one level | 640 / 582 (91 %) | 481 / 546 (114 %) | 423 / 408 (96 %) | 1355 / 1312 (97 %) |
| `Analyse` | 38.1 / 44.8 (118 %) | 25.7 / 32.2 (125 %) | 18.5 / 23.7 (128 %) | 128 / 166 (129 %) |
| `Analyse`, 8/4, SATD | 11.0 / 11.3 (103 %) | 10.5 / 9.6 (91 %) | 3.7 / 7.4 (199 %) | 35.5 / 42.0 (118 %) |
| `Recalculate`, 8/4 | 28.2 / 36.4 (129 %) | 23.5 / 25.8 (110 %) | 16.4 / 24.0 (146 %) | 77.8 / 110 (142 %) |
| `Degrain1` | 123 / 129 (105 %) | 82.1 / 97.6 (119 %) | 84.9 / 88.2 (104 %) | 407 / 449 (110 %) |
| `Degrain2` | 77.2 / 92.1 (119 %) | 64.7 / 65.1 (101 %) | 56.4 / 61.0 (108 %) | 228 / 318 (139 %) |
| `Compensate` | 233 / 213 (92 %) | 184 / 184 (100 %) | 157 / 201 (128 %) | 690 / 656 (95 %) |
| `SADMask` | 352 / 386 (110 %) | 351 / 411 (117 %) | 333 / 530 (159 %) | 964 / 1064 (110 %) |
| `SCDetection` | 840 / 928 (110 %) | 887 / 977 (110 %) | 1011 / 1071 (106 %) | 2140 / 1864 (87 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 8.9 / 12.0 (134 %) | 5.6 / 6.9 (123 %) | 4.2 / 5.7 (135 %) | 28.2 / 33.5 (119 %) |

Measured on 4 virtual cores of an AMD EPYC 7543, one thread unless stated, both plugins in turn, the best of 3 rounds. The
machine is shared: single values are off by up to 15 %.

`bench/versus.py build/mvub.so --rounds 3` repeats the first column, `--fmt` and `--threads` give the others. It runs on a
synthetic picture; `--clip FILE.y4m` takes a real one.
`bench/quality.py` denoises real clips with both plugins and compares the pictures. `bench/video.py VIDEO port=build/mvub.so`
compares the results on any video, and the speed; it needs `pip install vapoursynth-bestsource`.

Blood's `std.simd` has no `vpsadbw`, the instruction for sums of absolute differences. `block.blood` writes them in a form
that LLVM 19 turns into it. Another version of LLVM may not, which would show only in the speed.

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
