// Calls the original's vertical sub-pel filter on planes with few rows and counts the rows it writes.
// clang++-19 -std=c++20 -I<mvutensils sources> -I<vapoursynth headers> -Wl,--unresolved-symbols=ignore-all wiener.cpp
#include "SuperPyramid.cpp"
#include <cstdio>
#include <vector>
int main() {
    for (int rows : {2, 3, 4, 5, 6, 8}) {
        const int width = 16;
        std::vector<uint8_t> src(width * 24, 100), dst(width * 24, 0xEE);
        VerticalWiener<uint8_t>(dst.data() + 4 * width, src.data() + 4 * width, width, width, rows, 8);
        int written = 0;
        for (int y = 0; y < 24; y++) written += dst[y * width] != 0xEE;
        std::printf("    plane of %d rows: %d rows written\n", rows, written);
    }
}
