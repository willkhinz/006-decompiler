#include <stdint.h>
void vsub(int32_t *o,const int32_t *a,const int32_t *b,int n){for(int i=0;i<n;i++)o[i]=a[i]-b[i];}
void vand(int32_t *o,const int32_t *a,const int32_t *b,int n){for(int i=0;i<n;i++)o[i]=a[i]&b[i];}
void vorr(int32_t *o,const int32_t *a,const int32_t *b,int n){for(int i=0;i<n;i++)o[i]=a[i]|b[i];}
void vumax(uint32_t *o,const uint32_t *a,const uint32_t *b,int n){for(int i=0;i<n;i++)o[i]=a[i]>b[i]?a[i]:b[i];}
void vcmeq(uint32_t *o,const uint32_t *a,const uint32_t *b,int n){for(int i=0;i<n;i++)o[i]=a[i]==b[i];}
void vcmhi(uint32_t *o,const uint32_t *a,const uint32_t *b,int n){for(int i=0;i<n;i++)o[i]=a[i]>b[i];}
void vshr(uint32_t *o,const uint32_t *a,unsigned k,int n){for(int i=0;i<n;i++)o[i]=a[i]>>k;}
void vsar(int32_t *o,const int32_t *a,unsigned k,int n){for(int i=0;i<n;i++)o[i]=a[i]>>k;}
void vushl(uint32_t *o,const uint32_t *a,unsigned k,int n){for(int i=0;i<n;i++)o[i]=a[i]<<k;}
void vmulx(uint32_t *o,const uint32_t *a,uint32_t k,int n){for(int i=0;i<n;i++)o[i]=a[i]*k;}
void vabs(int32_t *o,const int32_t *a,int n){for(int i=0;i<n;i++)o[i]=a[i]<0?-a[i]:a[i];}
uint32_t vuminv(const uint32_t *a,int n){uint32_t m=~0u;for(int i=0;i<n;i++)if(a[i]<m)m=a[i];return m;}
uint32_t vsum64(const uint64_t *a,int n){uint64_t s=0;for(int i=0;i<n;i++)s+=a[i];return (uint32_t)s;}
void vbic(int32_t *o,const int32_t *a,const int32_t *b,int n){for(int i=0;i<n;i++)o[i]=a[i]&~b[i];}
