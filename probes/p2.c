#include <stdint.h>
uint64_t t3(uint64_t a, uint64_t b, uint32_t *out) {
    switch ((a + b) & 7) {
    case 0: out[0] = 1; break; case 1: out[1] = 2; break;
    case 2: out[2] = 3; break; case 3: out[3] = 5; break;
    case 4: out[4] = 8; break; case 5: out[5] = 13; break;
    default: out[6] = 21; break;
    }
    return a * b;
}
uint64_t t4(uint64_t n, uint64_t s, uint32_t *out) {
    uint32_t acc = 0;
    for (uint64_t i = 0; i < n; i++) { acc = acc * 1664525u + 1013904223u + (uint32_t)i; if (acc & 1) acc ^= (uint32_t)s; }
    for (uint64_t i = n; i > 0; i--) acc += (uint32_t)(i ^ s);
    do { acc = acc >> 1 | acc << 31; } while (acc & 0xF);
    while (acc > 100) acc -= 100;
    out[0] = acc; return acc;
}
