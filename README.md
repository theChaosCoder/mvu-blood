# mvutensils in Blood

A port of [mvutensils](https://github.com/myrsloik/mvutensils) v11, the motion vector filters for
[VapourSynth](https://www.vapoursynth.com), from C++ to [Blood](https://github.com/anomalyco/blood). The Flow and Depan
filters are not part of it.

| Ported | Left out |
|---|---|
| `Super`, `Analyse`, `AnalyseMany`, `Recalculate` | `Flow`, `FlowInter`, `FlowFPS`, `FlowBlur` |
| `Degrain`, `Degrain1` … `Degrain25`, `Compensate` | `DepanEstimate`, `DepanAnalyse`, `DepanStabilise`, `DepanCompensate` |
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
blood build mvutensils_blood --emit cdylib --opt 3 -o build/mvub.so
```

## Differences from the original

For 8 to 16 bits the results are the same bit for bit, and so are the error messages. Exceptions:

- `Super` replaces the planes of an earlier `Super` instead of storing its own behind them.
- The vertical sub-pel filter stays within planes of fewer than 6 rows.
- `Degrain` does not copy planes that it does not process.
- An unreadable vector clip is reported as a vector clip, not as a super clip.
- Float SATD adds its coefficients in another order. The last digits differ, and a few blocks may settle on another vector.
  All other float results were equal in the tests.

Oddities of the original are kept. [UPSTREAM-FINDINGS.md](UPSTREAM-FINDINGS.md) lists them, with programs that show them.

## Tests

```sh
blood check && blood lint && blood test --release
tests/run.sh $PWD/build/mvub.so super,analyse,recalculate,degrain,compensate,masks,scdetection,harsh
```

- `tests/compare.py` runs both plugins side by side, about 1300 cases in each of ten formats, and compares every pixel,
  property and error message. It needs Python with VapourSynth, numpy and the original (`pip install vapoursynth-mvutensils`).
- `blood test` does not know the original. It checks the vector kernels against plain formulas on random blocks, and
  properties that must hold in any case: the weights of overlapping blocks add up at every pixel, those of `Degrain` to 256,
  and no vector that passes the validation leads out of the padded planes. The first and the last go through every block size.
  Whatever the kernels read or write there lies between two pages of memory that nobody may touch.
  `tests/proofs_tests.blood` tries every case there is, such as all pairs of samples for SAD.
- Functions that run once a frame, plane or row state what they need and promise (`requires`, `ensures`), also in the finished
  plugin. A broken promise becomes an error of that frame, "internal error, please report it", and not a wrong picture.
- `tests/search_tests.blood` holds the motion search against `tests/plain_search.blood`, which leaves nothing out and is easy to
  check by eye: random small pictures, grids and arguments, whose vectors and SADs must be the same. The planes lie between
  pages that nobody may touch, so a search that leaves them crashes the test. Without `--release` this takes too long.

## Speed

Frames per second, original / port, 1920x1080, `blksize=16`, `overlap=8` unless stated:

| Filter | 8 bits | 16 bits | float | 8 bits, 4 threads |
|---|---|---|---|---|
| `Super`, pel 2 | 89.9 / 75.8 (84 %) | 77.0 / 70.8 (92 %) | 70.6 / 86.9 (123 %) | 305 / 234 (77 %) |
| `Super`, pel 1, one level | 589 / 466 (79 %) | 366 / 444 (122 %) | 314 / 276 (88 %) | 926 / 1136 (123 %) |
| `Analyse` | 31.8 / 25.3 (80 %) | 19.9 / 17.6 (88 %) | 14.2 / 12.1 (85 %) | 93.1 / 70.8 (76 %) |
| `Analyse`, 8/4, SATD | 9.2 / 6.9 (75 %) | 7.9 / 5.7 (72 %) | 3.0 / 3.8 (127 %) | 26.4 / 20.3 (77 %) |
| `Recalculate`, 8/4 | 22.9 / 17.1 (75 %) | 15.8 / 15.3 (97 %) | 12.9 / 10.4 (81 %) | 71.8 / 51.8 (72 %) |
| `Degrain1` | 99.8 / 71.1 (71 %) | 65.4 / 54.5 (83 %) | 61.3 / 46.8 (76 %) | 309 / 248 (80 %) |
| `Degrain2` | 68.4 / 56.7 (83 %) | 50.4 / 40.9 (81 %) | 46.6 / 35.1 (75 %) | 216 / 150 (70 %) |
| `Compensate` | 195 / 172 (88 %) | 138 / 126 (91 %) | 112 / 118 (105 %) | 603 / 449 (74 %) |
| `SADMask` | 287 / 321 (112 %) | 246 / 305 (124 %) | 227 / 272 (120 %) | 710 / 914 (129 %) |
| `SCDetection` | 771 / 682 (88 %) | 682 / 627 (92 %) | 586 / 648 (110 %) | 1623 / 1348 (83 %) |
| `Super` + `AnalyseMany` + `Degrain2` | 7.3 / 5.6 (77 %) | 4.5 / 4.2 (93 %) | 2.4 / 2.0 (83 %) | 9.9 / 7.1 (72 %) |

Measured on 4 virtual cores of an AMD EPYC 7543, one thread unless stated, both plugins in turn, the best of 2 to 6 rounds. The
machine is shared: single values are off by up to 15 %.

`bench/versus.py build/mvub.so` repeats this. The largest gap is the SAD of 8-bit blocks: AVX2 has an instruction for it,
`vpsadbw`, which Blood's `std.simd` does not offer. It takes twice the time without.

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
| `degrain.blood`, `compensate.blood`, `mask.blood`, `scdetection.blood` | the filters that use vectors |

## License

GPL-2.0-or-later, like the original. See [LICENSE](LICENSE). The algorithms come from MVTools, whose sources name Manao and
A.G. Balakhnin (Fizick) as authors, and from mvutensils by myrsloik.
