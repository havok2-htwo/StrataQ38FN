#!/usr/bin/env python3
"""LMCache MP server launcher for window-vllm-kv.sh: `python -m lmcache.v1.multiprocess.server ARGS`, except that the
Prometheus /metrics port is bound to 127.0.0.1.

lmcache 0.5.9 starts it with prometheus_client.start_http_server(port) (lmcache/v1/mp_observability/otel_init.py),
which binds 0.0.0.0 and has no host option.  This wrapper replaces the module attribute with a version whose default
addr is 127.0.0.1 before the server module runs; otel_init looks the function up on the module at call time, so the
patch applies.  The window checks the bound address after the start and refuses an arm that listens elsewhere.
"""
import functools
import runpy
import sys

import prometheus_client

_orig = prometheus_client.start_http_server


@functools.wraps(_orig)
def _loopback_start_http_server(port, addr="127.0.0.1", *args, **kwargs):
    return _orig(port, "127.0.0.1", *args, **kwargs)


prometheus_client.start_http_server = _loopback_start_http_server
sys.argv[0] = "lmcache.v1.multiprocess.server"
runpy.run_module("lmcache.v1.multiprocess.server", run_name="__main__", alter_sys=True)
