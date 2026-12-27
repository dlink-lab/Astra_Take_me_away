#include <string.h>
#include "rk.h"
#include "wasm-rt-exceptions.h"
#include "wasm-rt-impl.h"
static w2c_rk mod;
static int active;
__declspec(dllexport) int rank_delta(const unsigned char *data, unsigned int bytes, int version, double *delta){
    if(bytes < 20 || bytes % 4 || bytes > 32*1024*1024 || (version!=2 && version!=1)) return -1;
    unsigned int n;
    memcpy(&n,data,4);
    if(n != 4) return -2;
    if(!active) wasm_rt_init();
    if (wasm_rt_impl_try()) {
        if (active) wasm2c_rk_free(&mod);
        active = 0;
        return -3;
    }
    if(!active) {wasm2c_rk_instantiate(&mod);active=1;}
    u32 pos=w2c_rk_allocate(&mod,bytes/4);
    wasm_rt_memory_t *mem=w2c_rk_memory(&mod);
    if((uint64_t)pos+bytes>mem->size) return -4;
    memcpy(mem->data+pos,data,bytes);
    u32 offset=version==2?w2c_rk_adjust_v2(&mod):w2c_rk_adjust(&mod);
    if(!offset || (uint64_t)offset+sizeof(double)*4>mem->size) return -5;
    memcpy(delta,mem->data+offset,sizeof(double)*4);
    return 0;
}
// Fixed-order double arithmetic matching lmfpd nearest(). Input is only app-owned detector data.
__declspec(dllexport) double nearest_ref(const float *ref,int rows,int cols,const double *x) {
    double best[7],xx=0.0;
    for(int k=0;k<7;k++)best[k]=1e300;
    for(int j=0;j<cols;j++)xx+=x[j]*x[j];
    for(int i=0;i<rows;i++) {
        double rr=0.0,xr=0.0;
        for(int j=0;j<cols;j++) {
            double v=ref[(size_t)i*cols+j];
            rr+=v*v;xr+=x[j]*v;
        }
        double d=xx+rr-2*xr;
        if(d<0)d=0;
        if(d<best[6]){
            int k=6;
            for(;k>0 && d<best[k-1];k--)best[k]=best[k-1];
            best[k]=d;
        }
    }
    double sum=0;
    for(int k=0;k<7;k++)sum+=best[k];
    return sum/7.0;
}
