# Findings in mvutensils

Bugs, logic errors and oddities noticed in [mvutensils](https://github.com/myrsloik/mvutensils) v11 (commit `d7e0c54`)
while porting it. The Flow and Depan filters were not looked at.

Everything marked *shown* can be repeated with the original plugin alone:

```sh
python upstream/findings.py [numbers]
```

Number 6 has a program of its own, `upstream/wiener.cpp`. The rest was read in the source and is marked so.

The port reproduces the original's results, oddities included, unless the last line of an entry says otherwise.

## Wrong results

### 1. `OcclusionMask` loses strong occlusions in forward vectors (shown)

`MotionBlockPyramid.cpp:1946` and `:1957`

```cpp
int minb = isBackward ? std::max(0, bx + 1 - occlusion * time4096X / 4096) : bx;
int maxb = isBackward ? bx + 1 : std::min(bx + 1 - occlusion * time4096X / 4096, nBlkX - 1);
```

For backward vectors the darkened span grows with the occlusion, for forward vectors it shrinks. From two blocks on it is
empty, so the strongest occlusions leave no trace. Brightest pixel of the mask, 8x8 blocks:

| Difference of neighbouring vectors | 4 px | 8 px | 15 px | 16 px | 40 px |
|---|---|---|---|---|---|
| backward | 95 | 203 | 255 | 255 | 255 |
| forward | 101 | 190 | 239 | **0** | **0** |

The forward span was probably meant to mirror the backward one: `std::min(bx + occlusion * time4096X / 4096, nBlkX - 1)`.
The lines come from MVTools (`MaskFun.cpp:105`). `FlowInter.cpp:109` and `FlowFPS.cpp:162` use the same function for their
forward masks.

### 2. `Super` on a clip that already has super data keeps the old planes (shown)

`SuperPyramid.cpp:1098` stores the planes with `maAppend` and never deletes what is there. The new planes end up behind the
old ones, and all readers take the first. No error appears: `Degrain1` of a picture of value 200 returned 0, the content
of the first `Super`. This happens whenever a filter hands on the properties of a super clip and `Super` is called again
with the same `prefix`. Deleting the key before the loop solves it.

*The port deletes the old planes first.*

### 3. An edge gets darker where only one overlapping block fits (shown)

`Degrains.cpp:306`, `:317`, `Compensate.cpp:203`, `:215`

With one block across, the block is "last" and fades in on the left, although no neighbour covers that side. With one block
down it is "first" and fades out at the bottom. A picture of value 200, 16 pixels wide, `blksize=16`, `overlap=8`, starts with
2, 17, 44, 80. It takes a picture no larger than one block in one direction, so it is rare; the blocks may be up to
128x128, though. There is no window that keeps its full weight on both sides.

### 4. `trymany` turns down every candidate on strong contrasts in 4:4:4 (shown)

`MotionBlockPyramid.cpp:411`, used in `:858` to `:878`

`verybigSAD` is `blksize * 2^bits` and stands for "worse than anything". The SAD includes both chroma planes, however, so in
4:4:4 it can be three times as large. Candidates above the bound are never taken, however they compare to each other. Without
penalties a search must decide the same way for any contrast. With `trymany=0` it does; with `trymany=2` the sum of SADs
relative to the contrast rose from 1164 to 1182. `INT64_MAX / 2` as a bound would do.

### 5. `Analyse` leaves old vectors on frames without a reference (shown)

`Analyse.cpp:88`, `MotionBlockPyramid.cpp:1732`

A vector clip is a copy of its super clip and works as one. If it is used for another `Analyse`, frames whose reference lies
outside the clip keep the vectors of the first call, next to the `DeltaFrame` of the second. `SCDetection` and the masks then
take them as valid. `ExportFrameData` should delete `AnalysisVectors` and `AnalysisSAD` when it has none to store.

## Memory safety

### 6. The vertical sub-pel filter writes past planes with fewer than 6 rows (shown)

`SuperPyramid.cpp:373`, `VerticalWiener`, default `sharp=2`

The loops over the first two, the next three and the last row run whatever the height is, so 6 rows are written always. For
2 rows that is 4 rows too many, and as many are read. Such planes come from tiny clips with little padding, for example the
chroma of a 4 rows high 4:2:0 clip with `blksize=4` and `pad=0`. In the last sub-pel plane the rows lie past the end of the
frame.

*The port stays within the plane.*

### 17. `Analyse` reads past coarse chroma planes with `pad=2` (shown)

`SuperPyramid.cpp:263`, `PlaneDimensionLuma`

The size of the next level is rounded up if the padding is at least as large as the subsampling, and down otherwise. With
`pad=2` on a 4:2:0 clip luma has 2 pixels of padding and chroma 1, so luma levels are rounded up and those of chroma down.
Blocks are laid out by luma alone, and the last ones may reach a row or column past the padded chroma plane; in the last
row that is past the end of the frame's memory. Two calls of `Analyse` on the same 14x14 clip gave other vectors in about
70 of 300 cases with `pad=2`, and in none with `pad=4`. Rounding by the padding of luma for all planes would solve it.

*The port does the same, because super clips have to work in both plugins.*

### 19. `Super` hands out leftover memory for chroma that shrinks to nothing (shown)

The same rounding makes 0 out of a chroma level 1 pixel wide or high, for example on a 36x2 4:2:0 clip with `blksize=[16, 2]`.
`ReducePlane` and the padding then work on a picture of 0 rows or columns. What lands in the frame depends on what the memory
held before, so it differs from call to call. No block lies on such a level, and no filter reads it.

*The port fills these planes with 0.*

## Missing checks

### 7. `SCDetection` takes any clip for `vectors` (shown)

`SCDetection.cpp:109`. Nothing checks that the clip carries vectors. A plain clip, or a wrong `prefix`, marks every frame as a
scene change.

### 8. `Recalculate` takes vectors of another picture size (shown)

`MotionBlockPyramid.cpp:1821`, `IsCompatibleForRecalc` compares the bit depth alone. Vectors of a 64x64 clip are accepted for a
128x128 one, and spread over the wrong places. The readme demands that the resolution match.

### 9. Arguments that are ignored without a word (shown)

- `Super`: `pelclip` with `pel=1`, even if its size is wrong.
- `Degrain`: `planes=2` on a GRAY clip returns the clip unchanged.
- `Recalculate`: `meander` cannot change anything, because no block depends on the one before it.
- `VectorLengthMask`: `time`.

## Misleading messages

### 10. Errors that name the wrong thing (shown)

- `Degrain`: `limit=0` fails with "limit must be non-negative". The check in `Degrains.cpp:617` is `<= 0`; the message or the
  check is wrong. Limits below 0.5 are accepted for integer clips and become 0.
- `MotionBlockPyramid.cpp:1579`: a vector clip that fails is reported as "first frame from super clip".
  *The port says "vector clip".*
- The masks on a clip without vectors: "unsupported block grid for mask resizing". `Recalculate` on one, or on another bit
  depth: "wrong source or super clip frame size".

## Lost speed

### 11. `Degrain` copies planes it does not process (shown)

`Degrains.cpp:183` calls `getWritePtr` for all planes. That separates the ones that could stay shared with the source, so
`planes=0` still copies the chroma. The call belongs behind the check of `process`.

*The port asks for the planes it writes only.*

## Oddities

### 12. `SADMask` depends on whether chroma took part (shown)

`MotionBlockPyramid.cpp:1877` divides by the size of the luma block, while the SAD includes chroma. For a difference of 10 in all
planes of a 4:4:4 clip the mask is 101 with `chroma=False` and 255 with `chroma=True`. `thscd1` and `thsad` are scaled for
chroma, `ml` is not.

### 13. Chroma vectors are rounded in two ways (read)

`Analyse` rounds them toward zero (`MotionBlockPyramid.cpp:241`), `Degrain` and `Compensate` round them down. For odd negative
vectors the search therefore compares other chroma pixels than the filters use, 1 / `pel` pixel apart.

### 14. Predictors drift up and left (read)

`InterpolatePredictorsFromParent` ends in `>> normFactor` (`MotionBlockPyramid.cpp:74`), which rounds negative components down. The
comment at `RescaleToPel` (`:1069`) describes this very drift as a flaw of MVTools and avoids it there. Uniform motion is not
affected, and the search corrects the rest, so only the starting points differ.

### 15. The global motion resolves ties in two ways (read)

If several values are equally frequent, `EstimateGlobalMVDoubled` takes the one seen first, and its fallback for more than 64
distinct values the smallest (`MotionBlockPyramid.cpp:81`, `:152`).

### 16. A tiny `ml` gives still blocks no value (shown by `tests/compare.py`)

From about `ml=5e-20` down, `1 / ml²` is infinite as a float, and 0 times infinity is not a number. `VectorLengthMask`
converts that to an integer, which is undefined in C++. It came out as 0 here.

### 18. A hugely negative `lsad` gives undefined penalties (read)

`MotionBlockPyramid.cpp:462` multiplies `mvlambda` by the square of `lsad / max(lsad + sad / 2, 1)` and converts the result to
64 bits. With a negative `lsad` the divisor is 1, and from about `lsad=-96000000` on, with `mvlambda=1000`, the result does not
fit, which is undefined in C++. The port takes the largest number instead, so vectors may differ there.
