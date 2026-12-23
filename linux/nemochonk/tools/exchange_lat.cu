// exchange_lat.cu - how long one small all-gather between N cards takes through pinned host memory (no P2P, no NVLink).
// Every card owns 1/N of a vector; after a round every card holds the whole vector. This is the step a second, sliced weight layout would
// need about 88 times per decode window (DESIGN-SLOTS.md, "Idea for one fast chat").
//   exchange_lat [bytes=12288] [rounds=2000] [devices=0,1,2,3]
// Mode "inside": one kernel per card runs all rounds (lower bound). Mode "chain": one send and one receive kernel per round, queued
// ahead, the way real layer kernels would sit between the exchanges. "graph": the same chain as a captured graph of 88 rounds.
// Words are 16 bytes: 12 of data plus a round tag, so no fence order between data and flag is needed. Data is checked every round.
// A card that waits longer than 2 s gives up (error count), so a fault cannot hang the machine.
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

#define CK(x) do { cudaError_t e_ = (x); if (e_ != cudaSuccess) { std::fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e_)); std::exit(3); } } while (0)

constexpr int kSlots = 2;   // a card reaches round r+2 only after every peer has finished reading round r

__device__ __forceinline__ uint3 word_of(int card, int round, int i) {
    return make_uint3((unsigned)(card * 1000003 + round * 7919 + i), (unsigned)(round ^ (i << 8)), (unsigned)(card + i * 31));
}
__device__ __forceinline__ void put(uint4* box, int card, int words, int round, int i) {
    const uint3 v = word_of(card, round, i);
    uint4* p = box + (size_t)((round % kSlots) * words + i);
    asm volatile("st.global.v4.u32 [%0], {%1, %2, %3, %4};" :: "l"(p), "r"(v.x), "r"(v.y), "r"(v.z), "r"((unsigned)round + 1) : "memory");
}
__device__ __forceinline__ unsigned get(const uint4* box, int card, int words, int round, int i, uint4* out) {   // 0 = good
    const uint4* p = box + (size_t)((round % kSlots) * words + i);
    uint4 v;
    const long long t0 = clock64();
    for (;;) {
        asm volatile("ld.volatile.global.v4.u32 {%0, %1, %2, %3}, [%4];" : "=r"(v.x), "=r"(v.y), "=r"(v.z), "=r"(v.w) : "l"(p) : "memory");
        if (v.w == (unsigned)round + 1) break;
        if (clock64() - t0 > 4000000000ll) return 1u << 16;
    }
    out[i] = v;
    const uint3 w = word_of(card, round, i);
    return (v.x != w.x || v.y != w.y || v.z != w.z) ? 1u : 0u;
}

// block = one owner's share of up to 256 words; thread = one word
__global__ void k_send(uint4* mine, int card, int words, int round) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < words) put(mine, card, words, round, i);
}
__global__ void k_recv(const uint4* const* boxes, int card, int n, int words, int round, uint4* out, unsigned* err) {
    const int j = blockIdx.x * blockDim.x + threadIdx.x, peer = j / words, i = j % words;
    if (peer >= n || peer == card) return;
    const unsigned e = get(boxes[peer], peer, words, round, i, out + (size_t)peer * words);
    if (e) atomicAdd(err, e);
}
// all rounds in one kernel, one block: a card's words are written by its threads, then the peers' words are read
__global__ void k_inside(uint4* mine, const uint4* const* boxes, int card, int n, int words, int rounds, uint4* out, unsigned* err) {
    const int t = threadIdx.x, T = blockDim.x;
    unsigned bad = 0;
    for (int r = 0; r < rounds; r++) {
        for (int i = t; i < words; i += T) put(mine, card, words, r, i);
        for (int j = t; j < n * words; j += T) {
            const int peer = j / words;
            if (peer != card) bad += get(boxes[peer], peer, words, r, j % words, out + (size_t)peer * words);
        }
        __syncthreads();
        if (bad >> 16) break;
    }
    if (bad) atomicAdd(err, bad);
}

int main(int argc, char** argv) {
    const int bytes = argc > 1 ? std::atoi(argv[1]) : 12288, rounds = argc > 2 ? std::atoi(argv[2]) : 2000;
    std::vector<int> dev;
    { std::string s = argc > 3 ? argv[3] : "0,1,2,3"; for (char* p = std::strtok(&s[0], ","); p; p = std::strtok(nullptr, ",")) dev.push_back(std::atoi(p)); }
    const int n = (int)dev.size(), words = std::max(1, (bytes / n + 11) / 12);
    std::vector<uint4*> box(n), out(n);
    std::vector<const uint4**> tab(n);
    std::vector<unsigned*> err(n);
    std::vector<cudaStream_t> st(n);
    for (int c = 0; c < n; c++) CK(cudaHostAlloc(&box[c], sizeof(uint4) * words * kSlots, cudaHostAllocPortable | cudaHostAllocMapped));
    for (int c = 0; c < n; c++) {
        CK(cudaSetDevice(dev[c]));
        CK(cudaStreamCreateWithFlags(&st[c], cudaStreamNonBlocking));
        CK(cudaMalloc(&out[c], sizeof(uint4) * words * n));
        CK(cudaMalloc(&tab[c], sizeof(uint4*) * n));
        CK(cudaMalloc(&err[c], sizeof(unsigned)));
        std::vector<const uint4*> dp(n);
        for (int k = 0; k < n; k++) { void* d; CK(cudaHostGetDevicePointer(&d, box[k], 0)); dp[k] = (const uint4*)d; }
        CK(cudaMemcpy(tab[c], dp.data(), sizeof(uint4*) * n, cudaMemcpyHostToDevice));
    }
    auto run = [&](const char* name, int total, auto&& body) {   // body(c) queues the work of card c; returns after it is done
        for (int c = 0; c < n; c++) {
            std::memset(box[c], 0, sizeof(uint4) * words * kSlots);
            CK(cudaSetDevice(dev[c])); CK(cudaMemset(err[c], 0, sizeof(unsigned)));
        }
        std::vector<double> ms(n);
        std::vector<std::thread> th;
        for (int c = 0; c < n; c++) th.emplace_back([&, c] {
            CK(cudaSetDevice(dev[c]));
            cudaEvent_t a, b; CK(cudaEventCreate(&a)); CK(cudaEventCreate(&b));
            CK(cudaEventRecord(a, st[c])); body(c); CK(cudaEventRecord(b, st[c]));
            CK(cudaEventSynchronize(b));
            float t; CK(cudaEventElapsedTime(&t, a, b)); ms[c] = t;
            CK(cudaEventDestroy(a)); CK(cudaEventDestroy(b));
        });
        for (auto& t : th) t.join();
        unsigned bad = 0;
        for (int c = 0; c < n; c++) { unsigned e; CK(cudaSetDevice(dev[c])); CK(cudaMemcpy(&e, err[c], 4, cudaMemcpyDeviceToHost)); bad += e; }
        std::printf("%-7s %d cards, %d bytes per round (%d words of 12 per card): %.2f us per round, errors %u\n", name, n, words * 12 * n, words,
                    1000.0 * *std::max_element(ms.begin(), ms.end()) / total, bad);
        std::fflush(stdout);
        return bad == 0;
    };
    const dim3 one(1), sb((words + 255) / 256), rb((n * words + 255) / 256);
    bool ok = true;
    for (int rep = 0; rep < 3; rep++)
        ok &= run("inside", rounds, [&](int c) { k_inside<<<one, 512, 0, st[c]>>>(box[c], tab[c], c, n, words, rounds, out[c], err[c]); CK(cudaGetLastError()); });
    const int cr = std::min(rounds, 400);   // the queue of a stream holds about 1,000 launches
    auto chain = [&](int c, int r0, int k) {
        for (int r = r0; r < r0 + k; r++) {
            k_send<<<sb, 256, 0, st[c]>>>(box[c], c, words, r);
            k_recv<<<rb, 256, 0, st[c]>>>(tab[c], c, n, words, r, out[c], err[c]);
        }
        CK(cudaGetLastError());
    };
    for (int rep = 0; rep < 3 && ok; rep++) ok &= run("chain", cr, [&](int c) { chain(c, 0, cr); });
    std::vector<cudaGraphExec_t> ex(n);
    for (int c = 0; c < n && ok; c++) {
        cudaGraph_t g;
        CK(cudaSetDevice(dev[c])); CK(cudaStreamBeginCapture(st[c], cudaStreamCaptureModeThreadLocal));
        chain(c, 0, 88);
        CK(cudaStreamEndCapture(st[c], &g)); CK(cudaGraphInstantiate(&ex[c], g, 0));
    }
    // one graph launch per run: the round tags are baked in, so the boxes must be cleared before the next one
    for (int rep = 0; rep < 5 && ok; rep++) ok &= run("graph", 88, [&](int c) { CK(cudaGraphLaunch(ex[c], st[c])); });
    return ok ? 0 : 1;
}
