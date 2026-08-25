#include <stdint.h>
void vops(const int32_t *a, const int32_t *b, int32_t *o, int n, int32_t k) {
    for (int i = 0; i < n; i++) {
        int32_t x = a[i], y = b[i];
        o[i]   = x + y;
        o[i+n] = x - y;
        o[i+2*n] = x * k;
        o[i+3*n] = x ^ y;
        o[i+4*n] = x & y;
        o[i+5*n] = x | y;
        o[i+6*n] = (x > y) ? x : y;
        o[i+7*n] = (x < y) ? x : y;
        o[i+8*n] = x >> (k & 7);
        o[i+9*n] = x << (k & 3);
        o[i+10*n] = ~x;
        o[i+11*n] = -(y);
        o[i+12*n] = ((uint32_t)x >> (k&7));
        o[i+13*n] = (x == y);
        o[i+14*n] = (x > y);
    }
}
void vops64(const int64_t *a, const int64_t *b, int64_t *o, int n) {
    for (int i = 0; i < n; i++) { o[i] = a[i] + b[i]; o[i+n] = a[i] > b[i] ? a[i] : b[i]; }
}
void vbytes(const uint8_t *a, uint8_t *o, int n) {
    for (int i = 0; i < n; i++) o[i] = a[i] ^ 0x5A;
}
int vreduce(const int32_t *a, int n) {
    int s = 0, mx = a[0];
    for (int i = 0; i < n; i++) { s += a[i]; if (a[i] > mx) mx = a[i]; }
    return s ^ mx;
}
