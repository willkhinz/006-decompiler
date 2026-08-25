#include <stdint.h>
#include <string.h>
static uint64_t fact(uint64_t n){ return n<2?1:n*fact(n-1); }
static uint64_t even(uint64_t n,uint32_t*out); static uint64_t odd(uint64_t n,uint32_t*out);
uint64_t even(uint64_t n,uint32_t*out){ return n==0?0:odd(n-1,out+1); }
uint64_t odd(uint64_t n,uint32_t*out){ return n==0?1:even(n-1,out); }
uint64_t t5(uint64_t a, uint64_t b, uint32_t *out) {
    char buf[64]; memset(buf, 'x', 40); memcpy(out, buf, 16);
    uint64_t r = fact(a & 7);
    r += even(b & 15, out + 4);
    const char *s = "hello world";
    size_t l = strlen(s);
    return r + l + buf[3];
}
