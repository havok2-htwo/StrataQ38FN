#!/usr/bin/env bash
# Reads what the NemoChonk 2x2 layout depends on (read-only, safe next to production) into linux/results/nemochonk-topo-<ts>.txt:
# GPU topology / P2P / NVLink, PCIe generation + width (current and max), power limits, CPU SMT siblings (for the cpus.conf drop-ins),
# RAM, the free room on /media/raid0 (SSD tier) and the toolchain (CMake >= 3.24 for the standalone nemochonk build).
set -uo pipefail
L=/media/raid0/StrataQ38FN/linux
OUT=$L/results/nemochonk-topo-$(date +%Y%m%d-%H%M%S).txt
mkdir -p "$L/results"
sec() { echo; echo "=== $*"; }
{
  echo "nemochonk topo-check $(date -Is) on $(hostname)"
  sec "nvidia-smi topo -m";            nvidia-smi topo -m
  sec "nvidia-smi topo -p2p r (read)"; nvidia-smi topo -p2p r
  sec "nvidia-smi topo -p2p w (write)"; nvidia-smi topo -p2p w
  sec "NVLink";                        nvidia-smi nvlink --status 2>&1 | head -40
  sec "PCIe link (current / max), power, memory"
  nvidia-smi --query-gpu=index,pci.bus_id,name,pcie.link.gen.current,pcie.link.gen.max,pcie.link.width.current,pcie.link.width.max,power.limit,power.default_limit,power.max_limit,memory.total,memory.used --format=csv
  echo "(idle cards drop the link generation: read gen.current again under load, e.g. during a bench)"
  sec "CUDA P2P from the driver's view";  nvidia-smi -q | grep -iE 'Bus Id|Peer|P2P' | head -40
  sec "CPU (SMT siblings: cpus.conf assumes CPU N and N+64 are one core)"
  lscpu | grep -E 'Model name|^CPU\(s\)|Thread|Core|Socket|NUMA'
  grep -o -w -E 'avx2|avx512f|avx512_vnni|avx_vnni' /proc/cpuinfo | sort | uniq -c
  for c in 0 1 31 32 63 64 95 96 127; do f=/sys/devices/system/cpu/cpu$c/topology/thread_siblings_list; [ -r "$f" ] && echo "cpu$c siblings: $(cat "$f")"; done
  sec "RAM";  free -g; grep -E 'MemTotal|MemAvailable|Hugepagesize' /proc/meminfo
  sec "cgroup of production (strata.service)"; systemctl --user show strata.service -p MemoryMax -p MemoryCurrent -p ActiveState 2>&1
  sec "disk (SSD tier dirs, packs)"; df -h /media/raid0 /media/raid0/strata-kvspill* 2>/dev/null
  sec "toolchain"
  /usr/local/cuda-13.0/bin/nvcc --version | tail -2
  cmake --version 2>&1 | head -1; ninja --version 2>&1 | head -1
  [ -x /media/raid0/StrataQ38FN/Strata-236/.venv/bin/cmake ] && /media/raid0/StrataQ38FN/Strata-236/.venv/bin/cmake --version | head -1
  nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1
  sec "ports"; ss -ltnp 2>/dev/null | grep -E ':(8000|8080|8082|809[0-9])\b' || true
} 2>&1 | tee "$OUT"
echo; echo "written: $OUT"
