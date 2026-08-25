#include <stdint.h>
uint64_t t1(uint64_t a, uint64_t b, uint32_t *out) {
    int32_t x = (int32_t)a; unsigned u = (unsigned)b;
    out[0] = (uint32_t)(x / 7); out[1] = u % 13;
    out[2] = __builtin_popcount(a) + (uint32_t)__builtin_clzll(b);
    return __builtin_bswap64(a) ^ b;
}
int64_t t2(int64_t a, int64_t b) { return (a << 3) - (b >> 2) + (a * b); }
