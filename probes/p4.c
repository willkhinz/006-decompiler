#include <stdint.h>
double t6(double a, double b, uint32_t *out) {
    double c = a * b + a / (b + 1.0);
    if (c > 10.0) c -= 1.5; else c += 2.25;
    float f = (float)c;
    long l = (long)c; unsigned ul = (unsigned)f;
    out[0] = ul; out[1] = (uint32_t)l;
    double arr[8]; for (int i=0;i<8;i++) arr[i] = c * i + a;
    double m = arr[0]; for (int i=1;i<8;i++) if (arr[i] > m) m = arr[i];
    return m < 0 ? -m : m;
}
