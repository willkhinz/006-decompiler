#include <stdint.h>
double fz(double a){ if (a < 0.0) return -a; if (a == 0.0) return 1; return a*3.0; }
float fzf(float a){ return a <= 0.5f ? a : -a; }
uint32_t lane(const int32_t *a, int i){
    int32_t v[8]; for(int j=0;j<8;j++) v[j]=a[j]*i;
    uint32_t hi = (uint32_t)v[7];
    return hi;
}
int32_t shiftk(const int32_t *a, int n, unsigned k){
    int32_t s=0; for(int i=0;i<n;i++) s += (a[i] >> k) ^ (a[i] << 2);
    return s;
}
typedef struct { double x,y,z,w; } vec4;
vec4 splat(double a){ vec4 v={a,a,a,a}; return v; }
