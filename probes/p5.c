#include <stdint.h>
void vadd(const int32_t *a, const int32_t *b, int32_t *o, int n) {
    for (int i = 0; i < n; i++) o[i] = a[i] + b[i];
}
void vscale(int32_t *a, int n, int32_t k) {
    for (int i = 0; i < n; i++) a[i] = a[i] * k + 7;
}
int vmax(const int32_t *a, int n) {
    int m = a[0];
    for (int i = 1; i < n; i++) if (a[i] > m) m = a[i];
    return m;
}
uint32_t vsum(const uint32_t *a, int n) {
    uint32_t s = 0; for (int i = 0; i < n; i++) s += a[i]; return s;
}
