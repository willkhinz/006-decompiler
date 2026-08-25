#include <stdint.h>
#include <math.h>
double fmath(double a, double b, float c, uint32_t *out) {
    double d = a + b, e = a - b, f = a * b, g = a / b;
    double h = fmax(a, b), i2 = fmin(a, b);
    double j = __builtin_fabs(-d), k = -e;
    double l = sqrt(g);
    float fc = c * 2.0f + 1.0f;
    long li = (long)d; unsigned ui = (unsigned)c;
    double fd = (double)li, fu = (double)(uint64_t)ui;
    out[0] = ui; out[1] = (uint32_t)li;
    return ((((d*e+f-g)*h+i2)*j+k)*l*fc*fd*fu);
}
float fcmps(float a, float b) {
    if (a < b) return 1; else if (a >= b) return 2; else return 0;
}
double fcvtchain(double x) {
    float f = (float)x; double d = (double)f; return d * 2.5;
}
