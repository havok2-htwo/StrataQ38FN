#!/usr/bin/env python3
"""S1 socket: one row per engine request from the Strata engine log (read-only).

Input: a prefiltered log (grep -an output: "<lineno>:<text>") with a line offset, or a raw engine log.
Per request (= one 'strata serve: prompt ...' line) the lines since the previous prompt line are joined:
  inside prompt_ms (r0 .. prompt done, generate.cpp P:19398 .. P:22441):
    park_ms / park_wait_ms / park_capture_ms : 'conversation cache: parked ... capture=async' (park of the previous
        conversation at this request's start, P:19882 -> P:18110; 'in X ms' includes wait_ms)
    slotpark_ms : 'parked ... capture=slot N' for a slot other than this request's admit slot (slot_park_flush, P:19535)
    giveback_ms : 'slot N gave back T tokens ... in X ms' (copy_from_slot, slot -> main, P:19900..P:20049)
    restore_ms  : 'conversation cache: restored T tokens (live|checkpoint) in X ms' (RAM cache -> main, P:20190)
    tier_ms     : 'conversation tier: restored T tokens from disk in X ms' (tier->load, before the restore)
    ovl_ms / ovl_drain_ms : 'overlapped read of T tokens in X ms (drain Y ms)' (the read itself, when overlapped)
  after prompt_ms (DONE printed first, P:24104; BADM after the copy, P:24268):
    takes_ms    : 'slot N takes T tokens (copied in X ms)' (tc0..tc4, P:24117..24259: slot_park_put + park_slot +
                  copy_to_slot main -> slot + checkpoint copy)
    chain_settle : slot number from 'T tokens not parked here: slot N parks them with its reply' (P:19856): the
                  previous request was an admission whose slot parks the conversation, so this request's r0 span ran
                  slot_chain_settle (P:19534 -> P:17954..17983: a deep copy of every main checkpoint into sl.chain)
    takes_park_ms : 'parked ... capture=slot N' with N = the admit slot (slot_park_put inside tc0..tc4, P:24120)
"""
import re, sys, csv, bisect, datetime

re_prompt = re.compile(r'^strata serve: prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of (\d+))? read in (\d+) ms '
                       r'\([^)]*\), (\d+) generated in (\d+) ms .*?(\d+) checkpoints( \(cancelled\))?')
re_takes = re.compile(r'^strata batch: slot (\d+) takes (\d+) tokens \(copied in ([\d.]+) ms\)')
re_gb = re.compile(r'^strata batch: slot (\d+) gave back (\d+) tokens of this conversation \((.*)\) in ([\d.]+) ms')
re_park = re.compile(r'conversation cache: (parked|skipped) (\d+) tokens in ([\d.]+) ms;.*capture=(async|slot (\d+)) '
                     r'capture_ms=([\d.]+) wait_ms=([\d.]+)')
re_rest = re.compile(r'conversation cache: restored (\d+)(?: of (\d+))? tokens \((live|checkpoint)\) in ([\d.]+) ms.*?( from=disk)?$')
re_tier = re.compile(r'conversation tier: restored (\d+) tokens from disk in ([\d.]+) ms')
re_ovl = re.compile(r'overlapped read of (\d+) tokens in (\d+) ms \(drain ([\d.]+) ms\)')
re_yield = re.compile(r'the prompt read gives way at (\d+) of (\d+) tokens; slot (\d+) holds it \(copied in ([\d.]+) ms')
re_start = re.compile(r'^\[strata\] (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) engine started: \S*/(strata-[\w-]+)')
re_split = re.compile(r'--layer-split (\S+)')
re_nopark = re.compile(r'tokens not parked here: slot (\d+)')
re_skip = re.compile(r'skip parking')

FIELDS = ['src', 'arm', 'engine', 'split', 'line', 'n', 'reused', 'new', 'read_n', 'cancelled', 'prompt_ms', 'gen',
          'decode_ms', 'ckpts', 'kind', 'park_ms', 'park_wait_ms', 'park_capture_ms', 'slotpark_ms', 'giveback_ms',
          'giveback_tokens', 'giveback_what', 'restore_ms', 'restore_tokens', 'restore_kind', 'tier_ms', 'ovl_ms',
          'ovl_drain_ms', 'yield_copy_ms', 'logged_in_prompt_ms', 'unlogged_ms', 'takes_ms', 'takes_park_ms',
          'takes_slot', 'source', 'chain_settle']


def parse(lines, src, arm, offset=0, engine0='', split0=''):
    engine, split = engine0, split0
    cur = None
    out = []

    def fresh():
        return dict(park_ms=0.0, park_wait_ms=0.0, park_capture_ms=0.0, slotparks=[], giveback_ms=0.0,
                    giveback_tokens=0, giveback_what='', restore_ms=0.0, restore_tokens=0, restore_kind='', tier_ms=0.0,
                    ovl_ms=0.0, ovl_drain_ms=0.0, yield_copy_ms=0.0, takes_ms='', takes_slot='', chain_settle='')
    cur = fresh()
    for raw in lines:
        if offset is None:
            ln, text = raw
        else:
            i = raw.find(':')
            ln, text = int(raw[:i]) + offset, raw[i + 1:].rstrip('\n')
        m = re_start.search(text)
        if m:
            engine = m.group(2)
            ms = re_split.search(text)
            split = ms.group(1) if ms else ''
            cur = fresh()
            continue
        m = re_prompt.match(text)
        if m:
            n, reused, new = int(m.group(1)), int(m.group(2)), int(m.group(3))
            read_n = int(m.group(4)) if m.group(4) else new
            prompt_ms = float(m.group(5))
            ts = cur['takes_slot']
            slotpark = sum(ms for s, ms in cur['slotparks'] if str(s) != str(ts))
            takes_park = sum(ms for s, ms in cur['slotparks'] if str(s) == str(ts))
            logged = cur['park_ms'] + slotpark + cur['giveback_ms'] + cur['restore_ms'] + cur['tier_ms']
            kind = 'batch' if cur['takes_ms'] != '' else 'solo'
            source = ('slot' if cur['giveback_ms'] or cur['giveback_tokens'] else
                      'tier' if cur['tier_ms'] else 'ram' if cur['restore_tokens'] else
                      'cold' if reused == 0 else 'live')
            r = dict(src=src, arm=arm, engine=engine, split=split, line=ln, n=n, reused=reused, new=new, read_n=read_n,
                     cancelled=1 if (m.group(9) or m.group(4)) else 0, prompt_ms=prompt_ms, gen=int(m.group(6)),
                     decode_ms=float(m.group(7)), ckpts=int(m.group(8)), kind=kind,
                     park_ms=cur['park_ms'], park_wait_ms=cur['park_wait_ms'], park_capture_ms=cur['park_capture_ms'],
                     slotpark_ms=round(slotpark, 1), giveback_ms=cur['giveback_ms'],
                     giveback_tokens=cur['giveback_tokens'], giveback_what=cur['giveback_what'],
                     restore_ms=cur['restore_ms'], restore_tokens=cur['restore_tokens'],
                     restore_kind=cur['restore_kind'], tier_ms=cur['tier_ms'], ovl_ms=cur['ovl_ms'],
                     ovl_drain_ms=cur['ovl_drain_ms'], yield_copy_ms=cur['yield_copy_ms'],
                     logged_in_prompt_ms=round(logged, 1), unlogged_ms=round(prompt_ms - logged, 1),
                     takes_ms=cur['takes_ms'], takes_park_ms=round(takes_park, 1) if ts != '' else '',
                     takes_slot=ts, source=source, chain_settle=cur['chain_settle'])
            out.append(r)
            cur = fresh()
            continue
        m = re_nopark.search(text)
        if m:
            cur['chain_settle'] = m.group(1); continue
        m = re_takes.match(text)
        if m:
            cur['takes_slot'] = m.group(1); cur['takes_ms'] = float(m.group(3)); continue
        m = re_gb.match(text)
        if m:
            cur['giveback_ms'] += float(m.group(4)); cur['giveback_tokens'] = int(m.group(2))
            cur['giveback_what'] = m.group(3); continue
        m = re_park.search(text)
        if m:
            if m.group(4) == 'async':
                cur['park_ms'] += float(m.group(3)); cur['park_wait_ms'] += float(m.group(7))
                cur['park_capture_ms'] += float(m.group(6))
            else:
                cur['slotparks'].append((m.group(5), float(m.group(3))))
            continue
        m = re_rest.search(text)
        if m:
            cur['restore_ms'] += float(m.group(4)); cur['restore_tokens'] = int(m.group(1))
            cur['restore_kind'] = m.group(3) + ('-disk' if m.group(5) else ''); continue
        m = re_tier.search(text)
        if m:
            cur['tier_ms'] += float(m.group(2)); continue
        m = re_ovl.search(text)
        if m:
            cur['ovl_ms'] += float(m.group(2)); cur['ovl_drain_ms'] += float(m.group(3)); continue
        m = re_yield.search(text)
        if m:
            cur['yield_copy_ms'] += float(m.group(4)); continue
    return out


if __name__ == '__main__':
    pass
