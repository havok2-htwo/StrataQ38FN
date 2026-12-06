// Is the HC read (bf16 default and Q8_0) row-invariant across the window size T?  Row k's outputs at T=1..8 must be
// bitwise those of the same row read alone (T=1).  Random weights/inputs, Flash-Next geometry (N 2560, HC 4, LR 320).
#include "strata/kernels/fused_gr.hpp"
#include <cuda_runtime.h>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <random>
#include <vector>
using namespace strata::kernels;
static void ck(cudaError_t e, const char* w) { if (e != cudaSuccess) { std::printf("%s: %s\n", w, cudaGetErrorString(e)); std::exit(1); } }
int main(int argc, char** argv) {
    const int N = 2560, HC = 4, LR = 320, D = N * HC, TM = 8;
    const bool q8 = argc > 1 && argv[1][0] == '1';
    const bool apply = argc > 2 && argv[2][0] == '1';
    std::mt19937 rng(std::getenv("SEED") ? std::atoi(std::getenv("SEED")) : 7); std::normal_distribution<float> nd(0.f, 1.f);
    auto bf = [](float f) { uint32_t i; std::memcpy(&i, &f, 4); return (uint16_t) (i >> 16); };
    std::vector<uint16_t> wd((size_t) LR * D), wu((size_t) D * LR), wi((size_t) HC * D);
    for (auto& x : wd) x = bf(nd(rng) * 0.02f); for (auto& x : wu) x = bf(nd(rng) * 0.05f); for (auto& x : wi) x = bf(nd(rng) * 0.02f);
    std::vector<float> wn(D), R((size_t) TM * D), bo((size_t) TM * N), ip((size_t) TM * HC);
    for (auto& x : wn) x = 1.f + 0.1f * nd(rng); for (auto& x : R) x = nd(rng); for (auto& x : bo) x = nd(rng); for (auto& x : ip) x = nd(rng);
    uint16_t *dwd, *dwu, *dwi; uint8_t *qd, *qu, *qi; float *dwn, *dR, *dbo, *dip, *dlo, *drs, *dinj, *dmix, *dxn;
    ck(cudaMalloc(&dwd, wd.size() * 2), "a"); ck(cudaMalloc(&dwu, wu.size() * 2), "a"); ck(cudaMalloc(&dwi, wi.size() * 2), "a");
    ck(cudaMalloc(&qd, wd.size() / 32 * 34), "a"); ck(cudaMalloc(&qu, wu.size() / 32 * 34), "a"); ck(cudaMalloc(&qi, wi.size() / 32 * 34), "a");
    ck(cudaMalloc(&dwn, D * 4), "a"); ck(cudaMalloc(&dR, R.size() * 4), "a"); ck(cudaMalloc(&dbo, bo.size() * 4), "a"); ck(cudaMalloc(&dip, ip.size() * 4), "a");
    ck(cudaMalloc(&dlo, TM * LR * 4), "a"); ck(cudaMalloc(&drs, TM * HC * 4), "a"); ck(cudaMalloc(&dinj, TM * HC * 4), "a"); ck(cudaMalloc(&dmix, TM * N * 4), "a");
    ck(cudaMalloc(&dxn, (size_t) TM * HC * N * 4), "a");
    cudaMemcpy(dwd, wd.data(), wd.size() * 2, cudaMemcpyHostToDevice); cudaMemcpy(dwu, wu.data(), wu.size() * 2, cudaMemcpyHostToDevice);
    cudaMemcpy(dwi, wi.data(), wi.size() * 2, cudaMemcpyHostToDevice); cudaMemcpy(dwn, wn.data(), D * 4, cudaMemcpyHostToDevice);
    cudaMemcpy(dbo, bo.data(), bo.size() * 4, cudaMemcpyHostToDevice); cudaMemcpy(dip, ip.data(), ip.size() * 4, cudaMemcpyHostToDevice);
    cudaStream_t st; cudaStreamCreate(&st);
    if (std::getenv("CHECK")) fused_gr_check();
    fused_gr_quantize_q8_0(dwd, qd, wd.size() / 32, st); fused_gr_quantize_q8_0(dwu, qu, wu.size() / 32, st); fused_gr_quantize_q8_0(dwi, qi, wi.size() / 32, st);
    ck(cudaStreamSynchronize(st), "q");
    // reference: each row alone (T=1); then rows 0..T-1 together for T = 2..8, plus row k placed at every slot position
    auto run = [&](const std::vector<int>& rows, std::vector<float>& mixed, std::vector<float>& rout, std::vector<float>& inj) {
        const int T = (int) rows.size();
        for (int t = 0; t < T; ++t) cudaMemcpyAsync(dR + (size_t) t * D, R.data() + (size_t) rows[t] * D, D * 4, cudaMemcpyHostToDevice, st);
        FusedGrArgs a[TM];
        for (int t = 0; t < T; ++t) {
            a[t].R = dR + (size_t) t * D; a[t].R_out = dR + (size_t) t * D; a[t].apply = apply;
            a[t].bo_prev = dbo + (size_t) rows[t] * N; a[t].inj_prev = dip + (size_t) rows[t] * HC;
            a[t].w_norm = dwn; a[t].w_down = dwd; a[t].w_up = dwu; a[t].w_inject = dwi;
            a[t].lo = dlo + t * LR; a[t].rs = drs + t * HC; a[t].inject_out = dinj + t * HC; a[t].mixed = dmix + (size_t) t * N;
            if (q8) { a[t].q8_down = qd; a[t].q8_up = qu; }
        }
        fused_gr_read_multi(a, T, dxn, st);
        ck(cudaStreamSynchronize(st), "run");
        mixed.resize((size_t) T * N); rout.resize((size_t) T * D); inj.resize((size_t) T * HC);
        cudaMemcpy(mixed.data(), dmix, mixed.size() * 4, cudaMemcpyDeviceToHost);
        cudaMemcpy(rout.data(), dR, rout.size() * 4, cudaMemcpyDeviceToHost);
        cudaMemcpy(inj.data(), dinj, inj.size() * 4, cudaMemcpyDeviceToHost);
    };
    std::vector<std::vector<float>> rm(TM), rr(TM), ri(TM);
    if (std::getenv("PROBE")) {   // row 0: lo / rs / part / ssg at T=1 vs T=2
        const int Q8_NKC = 16, PR = LR + HC;
        std::vector<float> m_, r_, i_;
        std::vector<float> lo1(LR), rs1(HC), lo2(LR), rs2(HC), p1((size_t) Q8_NKC * PR), p2((size_t) Q8_NKC * PR), s1(Q8_NKC), s2(Q8_NKC);
        run({0}, m_, r_, i_);
        cudaMemcpy(lo1.data(), dlo, LR * 4, cudaMemcpyDeviceToHost); cudaMemcpy(rs1.data(), drs, HC * 4, cudaMemcpyDeviceToHost);
        cudaMemcpy(p1.data(), dxn, p1.size() * 4, cudaMemcpyDeviceToHost); cudaMemcpy(s1.data(), dxn + (size_t) 1 * Q8_NKC * PR, Q8_NKC * 4, cudaMemcpyDeviceToHost);
        run({0, 1}, m_, r_, i_);
        cudaMemcpy(lo2.data(), dlo, LR * 4, cudaMemcpyDeviceToHost); cudaMemcpy(rs2.data(), drs, HC * 4, cudaMemcpyDeviceToHost);
        cudaMemcpy(p2.data(), dxn, p2.size() * 4, cudaMemcpyDeviceToHost); cudaMemcpy(s2.data(), dxn + (size_t) 2 * Q8_NKC * PR, Q8_NKC * 4, cudaMemcpyDeviceToHost);
        int dp = 0, ds = 0, dr = 0; for (size_t i = 0; i < p1.size(); ++i) dp += p1[i] != p2[i]; for (int i = 0; i < Q8_NKC; ++i) ds += s1[i] != s2[i];
        for (int i = 0; i < HC; ++i) { dr += rs1[i] != rs2[i]; if (rs1[i] != rs2[i]) std::printf("   rs[%d] %.9g vs %.9g\n", i, rs1[i], rs2[i]); }
        for (int i = 0; i < Q8_NKC; ++i) if (s1[i] != s2[i]) std::printf("   ssg[%d] %.9g vs %.9g\n", i, s1[i], s2[i]);
        std::printf("PROBE row0 T1 vs T2: part differ %d, ssg differ %d, rs differ %d\n", dp, ds, dr);
    }
    if (std::getenv("WARM")) { std::vector<float> a_, b_, c_; run({0}, a_, b_, c_); run({1, 2}, a_, b_, c_); }
    for (int k = 0; k < TM; ++k) run({k}, rm[k], rr[k], ri[k]);
    int bad = 0;
    for (int k = 0; k < TM; ++k) { std::vector<float> m2, r2, i2; run({k}, m2, r2, i2);
        if (std::memcmp(m2.data(), rm[k].data(), N * 4)) std::printf("  row %d alone twice: DIFFERENT (nondeterministic)\n", k); }
    { std::vector<int> all; for (int t = 0; t < TM; ++t) all.push_back(t); std::vector<float> m1, r1, i1, m2, r2, i2; run(all, m1, r1, i1); run(all, m2, r2, i2);
      for (int t = 0; t < TM; ++t) if (std::memcmp(m1.data() + (size_t) t * N, m2.data() + (size_t) t * N, N * 4)) std::printf("  T=8 twice: row %d DIFFERENT\n", t); }
    for (int T = 1; T <= TM; ++T)
        for (int off = 0; off + T <= TM; ++off) {
            std::vector<int> rows; for (int t = 0; t < T; ++t) rows.push_back(off + t);
            std::vector<float> m, r, i; run(rows, m, r, i);
            for (int t = 0; t < T; ++t) {
                const int k = rows[t];
                const bool okm = !std::memcmp(m.data() + (size_t) t * N, rm[k].data(), N * 4);
                const bool okr = !std::memcmp(r.data() + (size_t) t * D, rr[k].data(), D * 4);
                const bool oki = !std::memcmp(i.data() + (size_t) t * HC, ri[k].data(), HC * 4);
                if (!(okm && okr && oki)) {
                    int nd2 = 0; double mx = 0;
                    for (int j = 0; j < N; ++j) { const double dd = std::abs((double) m[(size_t) t * N + j] - rm[k][j]); if (dd > 0) { ++nd2; if (dd > mx) mx = dd; } }
                    if (bad < 12) std::printf("  T=%d off=%d row %d: mixed %s (%d differ, max %.3g) R_out %s inject %s\n", T, off, k, okm ? "ok" : "DIFF", nd2, mx, okr ? "ok" : "DIFF", oki ? "ok" : "DIFF");
                    ++bad;
                }
            }
        }
    std::printf("%s read (apply=%d): %s (%d row results differ from the row read alone)\n", q8 ? "Q8_0" : "bf16", (int) apply, bad ? "NOT T-invariant" : "T-invariant", bad);
    return bad ? 1 : 0;
}
