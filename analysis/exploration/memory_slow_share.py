"""Share of slow requests (>= 50 ms) in the Baseline's one-client S2 blocks, per pair, level and stack.

The in-memory stores of EDC 0.15.1 take one write lock (InMemoryStatefulEntityStore, store-lib)
both for findByIdAndLease, which every state-changing command uses (EntityCommandHandler), and for
nextNotLeased, which every state machine iteration calls and which streams and sorts all entities
of the store. Commands such as terminate and suspend therefore have a fast mode (lock free) and a
slow mode (waiting for a scan), and a block's median depends on which mode dominates. Transfer
initiate instead always scans every transfer (InMemoryTransferProcessStore.findForCorrelationId).

Usage: python3 memory_slow_share.py MAIN_DIR [PAIR ...]
"""
import csv
import json
import statistics as st
import sys
from pathlib import Path

PAIRS = ["transfer_initiate", "negotiation_terminate", "transfer_terminate", "transfer_suspend", "negotiation_initiate"]
SLOW_MS = 50


def main():
    main_dir = Path(sys.argv[1])
    pairs = sys.argv[2:] or PAIRS
    print("pair,level,stack,n,slow_share,slow_median_ms,fast_median_ms,median_ms")
    for pair in pairs:
        for level in (1, 2, 3):
            for stack in (1, 2, 3):
                d = main_dir / f"memory_L{level}_stack{stack}" / f"{pair}_S2_c1"
                if not (d / "meta.json").exists():
                    continue
                m = json.loads((d / "meta.json").read_text())
                v = [int(r["elapsed"]) for r in list(csv.DictReader((d / "requests.jtl").open()))[m["warmup"]:]]
                slow = [x for x in v if x >= SLOW_MS]
                fast = [x for x in v if x < SLOW_MS]
                print(f"{pair},{level},{stack},{len(v)},{len(slow) / len(v):.4f},"
                      f"{st.median(slow) if slow else ''},{st.median(fast) if fast else ''},{st.median(v)}")


if __name__ == "__main__":
    main()
