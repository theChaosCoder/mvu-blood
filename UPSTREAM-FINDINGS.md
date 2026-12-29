# Findings in mvutensils

Bugs, logic errors and oddities noticed in [mvutensils](https://github.com/myrsloik/mvutensils) v11 (commit `d7e0c54`)
while porting it. Version 12 (commit `09c4fb0`) fixed most of them. The Depan filters were not looked at.

| | Findings |
|---|---|
| Fixed in 12 | 1 to 8, 10, 11, 16 to 20, 23, 25, 27, 30 to 33 |
| Partly fixed in 12 | [9](#9-arguments-that-are-ignored-without-a-word-shown--partly-fixed-in-12), [13](#13-chroma-vectors-are-rounded-in-two-ways-read--partly-fixed-in-12), [21](#21-the-share-of-a-vector-is-rounded-in-three-ways-shown--partly-fixed-in-12), [24](#24-flowfps-multiplies-frame-rates-without-a-check-shown--partly-fixed-in-12) |
| New or as before | 12, which the readme now explains, 26, 36 to 39, and of the trivial ones 14, 15, 22, 28, 29, 34, 35 |

What hardly matters is at the end, under [Trivial](#trivial): the last digits of floats, wording, and the like.

Everything marked *shown* can be repeated with the original plugin alone:

```sh
python upstream/findings.py [numbers]
```

With version 12 it shows the fixes. Number 6 has a program of its own, `upstream/wiener.cpp`. Numbers 16, 18, 28, 29, 34 and 35
were shown by the comparison with the port, 28 and 29 on a CPU with AVX-512 or an ARM Mac only, 34 on a Mac and 35 on Linux.
Number 22 needs a CPU with AVX2 but without AVX-512. The rest was read in the source and is marked so.

The entries of what is fixed, or partly so, describe version 11, lines included, unless they speak of version 12. The lines of
all others are those of version 12. The port reproduces the results of version 12, oddities included, unless the last line of an
entry says otherwise.

## Wrong results

### 1. `OcclusionMask` loses strong occlusions in forward vectors (shown) — fixed in 12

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

### 2. `Super` on a clip that already has super data keeps the old planes (shown) — fixed in 12

`SuperPyramid.cpp:1098` stores the planes with `maAppend` and never deletes what is there. The new planes end up behind the
old ones, and all readers take the first. No error appears: `Degrain1` of a picture of value 200 returned 0, the content
of the first `Super`. This happens whenever a filter hands on the properties of a super clip and `Super` is called again
with the same `prefix`. Deleting the key before the loop solves it.

### 3. An edge gets darker where only one overlapping block fits (shown) — fixed in 12

`Degrains.cpp:306`, `:317`, `Compensate.cpp:203`, `:215`

With one block across, the block is "last" and fades in on the left, although no neighbour covers that side. With one block
down it is "first" and fades out at the bottom. A picture of value 200, 16 pixels wide, `blksize=16`, `overlap=8`, starts with
2, 17, 44, 80. It takes a picture no larger than one block in one direction, so it is rare; the blocks may be up to
128x128, though. There is no window that keeps its full weight on both sides.

### 4. `trymany` turns down every candidate on strong contrasts in 4:4:4 (shown) — fixed in 12

`MotionBlockPyramid.cpp:411`, used in `:858` to `:878`

`verybigSAD` is `blksize * 2^bits` and stands for "worse than anything". The SAD includes both chroma planes, however, so in
4:4:4 it can be three times as large. Candidates above the bound are never taken, however they compare to each other. Without
penalties a search must decide the same way for any contrast. With `trymany=0` it does; with `trymany=2` the sum of SADs
relative to the contrast rose from 1164 to 1182. `INT64_MAX / 2` as a bound would do.

### 5. `Analyse` leaves old vectors on frames without a reference (shown) — fixed in 12

`Analyse.cpp:88`, `MotionBlockPyramid.cpp:1732`

A vector clip is a copy of its super clip and works as one. If it is used for another `Analyse`, frames whose reference lies
outside the clip keep the vectors of the first call, next to the `DeltaFrame` of the second. `SCDetection` and the masks then
take them as valid. `ExportFrameData` should delete `AnalysisVectors` and `AnalysisSAD` when it has none to store.

## Memory safety

### 6. The vertical sub-pel filter writes past planes with fewer than 6 rows (shown) — fixed in 12

`SuperPyramid.cpp:373`, `VerticalWiener`, default `sharp=2`

The loops over the first two, the next three and the last row run whatever the height is, so 6 rows are written always. For
4 rows that is 2 rows too many, and as many are read. Such planes come from tiny clips with little padding, for example the
chroma of a 4 rows high 4:2:0 clip with `blksize=4` and `pad=2`. In the last sub-pel plane the rows lie past the end of the
frame. `VerticalBicubic` (`sharp=1`, `:495`) has the same flaw with fewer than 4 rows (read).

### 17. `Analyse` reads past coarse chroma planes with `pad=2` (shown) — fixed in 12

`SuperPyramid.cpp:263`, `PlaneDimensionLuma`

The size of the next level is rounded up if the padding is at least as large as the subsampling, and down otherwise. With
`pad=2` on a 4:2:0 clip luma has 2 pixels of padding and chroma 1, so luma levels are rounded up and those of chroma down.
Blocks are laid out by luma alone, and the last ones may reach a row or column past the padded chroma plane; in the last
row that is past the end of the frame's memory. Two calls of `Analyse` on the same 14x14 clip gave other vectors in about
70 of 300 cases with `pad=2`, and in none with `pad=4`. Rounding by the padding of luma for all planes would solve it.

### 20. The Flow filters trust the number of blocks (shown for `Flow`) — fixed in 12

`Flow.cpp:204`, `FlowBlur.cpp:331`, `FlowInter.cpp:335`, `FlowFPS.cpp:385`

A pixel beyond the outer blocks takes the vector of the nearest one. `ValidateVectors` makes sure that no vector leads its own
block out of the padded plane, and that holds for all pixels as long as the blocks cover the picture. Nothing checks that they
do. A clip whose properties name one row of blocks, all with the longest vector allowed, makes `Flow` read a thousand rows
behind the plane: in a picture of value 100 everywhere, ten rows came out with something else. Every clip of `Analyse` and
`Recalculate` that has blocks covers the picture, so it takes one that is made up. The same goes for blocks of an odd size on a
subsampled clip (read): in chroma their size is rounded down, so that they drift away from their place in luma, for which the
vectors were checked.

### 30. `Degrain` and `Compensate` trust the grid of the blocks (shown) — fixed in 12

`Degrains.cpp:203`, `Compensate.cpp:192`, `Overlap.cpp:29`

Here, too, only the place a block is moved to is checked, not the one it comes from. Clips made up by hand, with 8x8 blocks on a
picture of 64x64, end the process: with 400 blocks in a row and vectors that all lead back into the picture, both filters write
the blocks behind the memory for the sums. An overlap larger than the block writes behind the windows before any block is
looked at. With too few blocks a part of the picture is never written (read).

### 32. `Degrain` hands out leftover memory if there are no blocks (shown) — fixed in 12

`Degrains.cpp:183`, `:271`

For a picture no larger than the overlap `Recalculate` returns vector clips with 0 blocks across or down. `Compensate` then
returns its source, and the masks refuse the clip, but `Degrain` returns a new frame that nothing was written to: a picture of
value 200, 96x8 pixels, comes out as 0 or as whatever the memory held.

### 33. `Analyse` reads one row above a plane without padding (read) — fixed in 12

A block that fills such a plane allows no vector but zero, and the limits, 0 and -1, end up at -1. `Super` refuses `pad=0`, so it
takes a super clip whose properties were altered.

### 36. Frame properties of another kind of clip end the process (shown for the first three, in version 12)

`Analyse.cpp:85`, `Compensate.cpp:141`, `MotionBlockPyramid.cpp:1485`, `Degrains.cpp:262`, `SuperPyramid.cpp:976`

The checks of version 12 leave some clips that are made up, or that carry the properties of others:

- The super data of a GRAY clip on frames of a YUV one, as `std.CopyFrameProps` makes them: `Analyse` crashes, since it hands on
  its argument `chroma` and not what is left of it after a look at the super clip. With `chroma=False` it works.
- A super clip whose format varies has no planes by its `VSVideoInfo`, so `Compensate` writes to an address that was never set.
- Vectors or SADs of the right number that are not whole numbers: all filters read them without asking for an error, for which
  VapourSynth ends the process.
- `Degrain` steps through all references with the pitch of the current frame's, which only an `assert` checks. With a
  `centersuper` of another sample size it reads past the planes.
- `SuperLevels` is believed: 1000000 of them take 641 MB, and more take minutes.

*The port refuses such clips, or gets by with what fits.*

## Overflows

### 24. `FlowFPS` multiplies frame rates without a check (shown) — partly fixed in 12

`FlowFPS.cpp:408` and `:410`. `muldivRational` multiplies the old rate by the new one in 64 bits. From 2^32 frames per second to
one frame in 2^32 seconds the product is 0, the division by it ends the process with `SIGFPE`. In `:410` the number of new
frames is then cut to 32 bits: a clip of 100 frames at `fps=1` with `num=42949673` has 4 frames instead of 4294967300, and with
`num=2147483648` the message is "The VSVideoInfo structure passed by FlowFPS is invalid". The same message appears where no
frame is left, as with five frames and `num=1, den=1000`.

Version 12 checks the products and the number of frames. With `num` or `den` 0 it still doubles the old rate before any check
(`FlowFPS.cpp:407`), which overflows from 2^62 frames per second on (read). It ends in an error all the same, but in one about
something else.

*The port checks that product, too.*

### 25. `FlowInter` and `FlowFPS` add the delta without a check (shown for `FlowInter`) — fixed in 12

`FlowInter.cpp:74`, `:86`, `:93`, `:232`, `FlowFPS.cpp:92`, `:136`. `Analyse` takes any `delta` up to 2^31 - 1. `n + off` then
turns negative from frame 1 on and passes the test `n + off < numFrames`. With frames of 50, 100 and 150 and `delta=1000`, all
beyond the end, the last frame stands in for the missing one: 100, 125, 150. With `delta=2147483647` it is the first: 100, 75,
100.

The check that the two vector clips point in opposite directions (`FlowInter.cpp:328`, `FlowFPS.cpp:378`) has the same flaw: it
negates the delta of the forward clip. For a clip made up by hand with the delta -2^31 that is undefined in C++, and whether both
filters refuse it depends on the compiler. Builds of clang 23 and GCC let it pass.

### 31. `AnalyseMany` multiplies the distance without a check (shown) — fixed in 12

`Analyse.cpp:287`, `:289`. The distances are `delta` times 1 to `radius`, in 32 bits. With `radius=4` and `delta=2^30` the
fourth is 0, and the message is "delta can't be 0". `Analyse` and `Recalculate` add `delta` to the number of the frame, which
overflows near 2^31 as well (read), but there the frames come without vectors, as they should.

### 37. `Super` takes a padding that does not fit into 32 bits (shown, in version 12)

`SuperPyramid.cpp:85`, `:86`, `:92`. The size of the padded plane is the picture's plus twice `pad`, and the height is then
multiplied by `pel` twice, all in 32 bits. From about 2^30 / `pel`^2 on, which is 2^28 by default, it is negative, for which
VapourSynth ends the process at the first frame. Larger ones can wrap to a positive size again. Then the filter writes outside of
the frame, and the process crashes.

*The port refuses such a `pad`.*

### 38. `Compensate` multiplies vectors by `time` in 32 bits (shown, in version 12)

`Compensate.cpp:150`, `:151`: `block.vector.x * time256 / 256`. From 2^23 on, in steps of 1 / `pel` pixels, the product does not fit,
also where `time` is 100. Vectors that long pass the check if the plane is large enough, 2^22 pixels wide with `pel=2` or 2^23 rows
high, and then lead to other pixels, or out of the plane, which may end the process. No search takes such steps in ordinary pictures,
but vectors come with the frame properties.

*The port multiplies in 64 bits.*

## Missing checks

### 39. The depth of a super clip's frames is not checked (shown, in version 12)

`SuperPyramid.cpp:969`. The depth in the properties is checked, and then replaced by that of the frame that carries them. VapourSynth
also knows formats with 17 to 31 bits, whose samples take 4 bytes. They are read as pairs of 16-bit ones: `Degrain1` turns a picture
of value 5 into one of 0x3e803e8.

*The port refuses such clips.*

### 7. `SCDetection` takes any clip for `vectors` (shown) — fixed in 12

`SCDetection.cpp:109`. Nothing checks that the clip carries vectors. A plain clip, or a wrong `prefix`, marks every frame as a
scene change.

### 8. `Recalculate` takes vectors of another picture size (shown) — fixed in 12

`MotionBlockPyramid.cpp:1821`, `IsCompatibleForRecalc` compares the bit depth alone. Vectors of a 64x64 clip are accepted for a
128x128 one, and spread over the wrong places. The readme demands that the resolution match.

## Lost speed

### 11. `Degrain` copies planes it does not process (shown) — fixed in 12

`Degrains.cpp:183` calls `getWritePtr` for all planes. That separates the ones that could stay shared with the source, so
`planes=0` still copies the chroma. The call belongs behind the check of `process`.

## Oddities

### 12. `SADMask` depends on whether chroma took part (shown)

`MotionBlockPyramid.cpp:1871` divides by the size of the luma block, while the SAD includes chroma. For a difference of 10 in all
planes of a 4:4:4 clip the mask is 101 with `chroma=False` and 255 with `chroma=True`. `thscd1` and `thsad` are scaled for
chroma, `ml` is not.

### 13. Chroma vectors are rounded in two ways (read) — partly fixed in 12

`Analyse` rounds them toward zero (`MotionBlockPyramid.cpp:241`), `Degrain` and `Compensate` round them down. For odd negative
vectors the search therefore compares other chroma pixels than the filters use, 1 / `pel` pixel apart.

In version 12 `Compensate` rounds like the search. `Degrain` still rounds down (`Degrains.h:169`), so that it takes the chroma of
such blocks from another place than `Compensate` does.

### 21. The share of a vector is rounded in three ways (shown) — partly fixed in 12

For a `time` below 100 `Compensate` rounds it toward zero (`Compensate.cpp:164`), `Flow` to the nearest (`FlowShared.h:301`), and
`FlowInter` and `FlowFPS` down (`FlowShared.h:184`). Down is a drift: both directions are rounded the same way, so with `pel=1`
and an odd motion the pixels of the picture half way between two frames are taken half a pixel too far left and up, whichever
way things move, and the picture lies as much too far right and down. With `pel=2` it is a quarter.

In version 12 all flow filters round to the nearest, halves toward zero, and the drift is gone. `Compensate` still rounds toward
zero (`Compensate.cpp:150`): with `pel=1` and `time=75` a vector of 1 moves nothing there, and a pixel in `Flow`.

### 23. `FlowBlur` reaches farther left and up than right and down (shown) — fixed in 12

`FlowBlur.cpp:113`, `:125`

The distances of the samples along a vector are cut off with `>> 8`, which rounds them down. With `pel=1` and the default `blur`
a motion of 5 pixels makes them 1.25 long: that is 1 pixel to the right, but 2 to the left, whichever way things move. On
average every sample but the pixel's own is taken half a sub-pel step too far left and up, so what is blurred moves right
and down.

### 26. `FlowInter` with `time=0` is not the frame itself (shown)

`FlowInter.cpp:107`, `MotionBlockPyramid.cpp:1941`. The masks of covered pixels keep a width of one or two blocks however small
`time` is, and where they are not 0 the other frame is mixed in. Between a frame of 50 and one of 200 the picture at `time=0`
goes up to 133. The same holds for `time=100`, and for the times close to them. `FlowFPS` hands on the frame itself where a new
one falls on it, so around such frames covered pixels jump.

## Trivial

Nobody would notice these in a picture or in use, and nothing crashes. Listed for completeness.

### Rounding of floats

#### 22. `FlowInter` rounds floats differently at the right edge (shown)

`FlowShared_AVX2.cpp:180` hands tiles of fewer than 8 columns to the plain code, which the compiler contracts to other fused
multiplications than the vector code has. So the last digit of the last 1 to 7 columns depends on whether the width modulo 64
is below 8.

*The port does the same.*

#### 28. The SADs of floats depend on the CPU (shown by `tests/compare.py`)

`SADFunctions_AVX512.cpp:240`, chosen in `SADFunctions.cpp:324`

For blocks 16 or more pixels wide there is a kernel for AVX-512 that adds up the differences in 16 lanes, where the one for AVX2
has 8. Another order rounds differently: on a Ryzen 9600X, 4 of 1200 SADs of `Recalculate` were off by 1 against an EPYC
7543, with the same input. Such a difference may tip a comparison between two vectors, so the same script can give
another picture on another computer.

*The port adds in the order of the kernel for AVX2 everywhere.*

#### 29. Floats of the flow filters depend on the CPU (shown by `tests/compare.py`)

`FlowShared_AVX512.cpp:284`, `:290`

With AVX-512 `FlowInter` and `FlowFPS` run the plain code for floats, which the compiler contracts to other fused multiplications
than those written out for AVX2. On a Ryzen 9600X the results were up to 5e-6 apart, relative to the value or to 0.01, whichever
is larger. With samples of extreme size there is no such bound: what is left where they cancel out is a matter of the rounding,
and where they overflow one result may be infinite and the other not a number. `FlowBlur` adds the samples up in another order;
that showed only with floats of extreme size, by 7e-8.

On ARM there is only the plain code, for these and for the SADs of floats in finding 28. On an Apple M4 the filters stayed within
the same bound. Of a million SADs 1 in 400 differed, mostly by 1, those of blocks of 128x128 by up to 782, which is 3e-6 of the
value, and so did one vector.

*The port rounds like the code for AVX2 everywhere.*

#### 34. Masks with a `gamma` depend on the C++ library (shown by `tests/compare.py`)

`MotionBlockPyramid.cpp:1858`, `:1906`

`SADMask` and `OcclusionMask` call `pow` with two floats. With libstdc++ that is the function for doubles, with libc++ on a Mac the
one for floats, whose last digit is less certain. With `gamma=0.5`, up to 1 in 100 pixels of a mask with 8 bits were a step apart
between Linux and a Mac. A cast to `double`, as `VectorLengthMask` has it in line 1830, would make them the same.

*The port calculates in doubles everywhere, as the original does on Linux.*

#### 35. Floats of `Super` and `Degrain` depend on the compiler (shown by `tests/compare.py`)

`SuperPyramid.cpp:396`, `:451`, `Degrains.h:105`

GCC makes one operation of a multiplication and an addition, which rounds once instead of twice, also where they stand in two
statements. Clang does so only within one. The wheels for Linux come from GCC 14, and those for Windows and macOS round
like Clang. So `Super` with `sharp=2` or `rfilter=2` and `Degrain` give floats whose last digits depend on the system, up to 4e-6
apart, relative to the value or to 0.01, whichever is larger. `-ffp-contract=off` for these two files would make them the same.

*The port rounds like the original built with Clang everywhere.*

### Everything else

#### 9. Arguments that are ignored without a word (shown) — partly fixed in 12

- `Super`: `pelclip` with `pel=1`, even if its size is wrong.
- `Degrain`: `planes=2` on a GRAY clip returns the clip unchanged.
- `Recalculate`: `meander` cannot change anything, because no block depends on the one before it.
- `VectorLengthMask`: `time`.

In version 12 the first is an error and the last two arguments are gone. `planes=2` on GRAY is still accepted.

#### 10. Errors that name the wrong thing (shown) — fixed in 12

- `Degrain`: `limit=0` fails with "limit must be non-negative". The check in `Degrains.cpp:617` is `<= 0`; the message or the
  check is wrong. Limits below 0.5 are accepted for integer clips and become 0.
- `MotionBlockPyramid.cpp:1579`: a vector clip that fails is reported as "first frame from super clip".
- `MotionBlockPyramid.cpp:1606`: a gray clip that still has the super data of a subsampled one, and an overlap that does not suit
  that chroma, fail with "bitdepth must match".
- The masks on a clip without vectors: "unsupported block grid for mask resizing". `Recalculate` on one, or on another bit
  depth: "wrong source or super clip frame size".

#### 14. Predictors drift up and left (read)

`InterpolatePredictorsFromParent` ends in `>> normFactor` (`MotionBlockPyramid.cpp:74`), which rounds negative components down.
The comment at `RescaleToPel` (`:1071`) describes this very drift as a flaw of MVTools and avoids it there. Uniform motion is
not affected, and the search corrects the rest, so only the starting points differ.

#### 15. The global motion resolves ties in two ways (read)

If several values are equally frequent, `EstimateGlobalMVDoubled` takes the one seen first, and its fallback for more than 64
distinct values the smallest (`MotionBlockPyramid.cpp:81`, `:152`).

#### 16. A tiny `ml` gives still blocks no value (shown by `tests/compare.py`) — fixed in 12

From about `ml=5e-20` down, `1 / ml²` is infinite as a float, and 0 times infinity is not a number. `VectorLengthMask`
converts that to an integer, which is undefined in C++. It came out as 0 here.

#### 18. A negative `lsad` gives undefined penalties (shown by `tests/compare.py`) — fixed in 12

`MotionBlockPyramid.cpp:462` multiplies `mvlambda` by the square of `lsad / max(lsad + sad / 2, 1)` and converts the result to
64 bits. With a negative `lsad` the divisor is 1 where the match is good, and the result may not fit, which is undefined in C++.
Both arguments are scaled by the size of a block and the bit depth: with `mvlambda=1000` and `pel=1` it takes `lsad=-96100000`
for 8x8 blocks of 8 bits, but only `lsad=-46` for 64x64 blocks of 16 bits. On x86 the result is then -2^63, and the search
prefers vectors an odd distance away from the prediction; on ARM it is 2^63 - 1, and other vectors win. The argument should be
refused below 0.

#### 19. `Super` hands out leftover memory for chroma that shrinks to nothing (shown) — fixed in 12

The rounding of finding 17 makes 0 out of a chroma level 1 pixel wide or high, for example on a 36x2 4:2:0 clip with
`blksize=[16, 2]`.
`ReducePlane` and the padding then work on a picture of 0 rows or columns. What lands in the frame depends on what the memory
held before, so it differs from call to call. No block lies on such a level, and no filter reads it.

#### 27. `FlowInter` asks for a frame it does not need (read) — fixed in 12

`FlowInter.cpp:86` requests the second frame of `clip` even with `blend=False`, which never reads it. `FlowFPS.cpp` has the check.
