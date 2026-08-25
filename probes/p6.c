#include <stdint.h>
typedef struct { uint64_t lo, hi; } pair;
typedef struct { uint32_t a, b, c; uint64_t d; } quad;
pair t7(pair p, quad q, uint32_t *out) {
    pair r; r.lo = p.lo * q.a + q.c; r.hi = p.hi ^ q.d ^ (uint64_t)q.b;
    out[0]=q.a+q.b-q.c; out[1]=(uint32_t)q.d;
    struct { uint8_t tag; uint32_t val; } inner; inner.tag=(uint8_t)p.lo; inner.val=q.b*q.c;
    out[2]=inner.val+inner.tag;
    return r;
}
uint64_t t8(uint64_t a, uint64_t b, uint32_t *out) {
    unsigned __int128 m = (unsigned __int128)a * b;
    out[0]=(uint32_t)m; out[1]=(uint32_t)(m>>32);
    return (uint64_t)(m>>64) ^ (uint64_t)m;
}
