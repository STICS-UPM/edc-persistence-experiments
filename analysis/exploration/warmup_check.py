"""Warm-up check (D73 follow-up): does latency settle within the 50 warm-up requests?

For every configuration folder under the given stack folders, read requests.jtl in send order
and report the median latency per position window, the median connect time of the first
request, and two ratios:
  tail_ratio  = median(requests 26-50) / median(measured 51-250)  -> warm-up still settling?
  drift_ratio = median(measured 151-250) / median(measured 51-150) -> drift inside the block
Usage: python3 warmup_check.py <stack folder> [...] [--csv out.csv]
"""
import csv, statistics as st, sys
from pathlib import Path

WINDOWS = [(1, 1), (2, 10), (11, 25), (26, 50), (51, 100), (101, 150), (151, 250)]


def med(xs):
    return st.median(xs) if xs else float("nan")


def one(jtl: Path) -> dict:
    rows = sorted(csv.DictReader(open(jtl)), key=lambda r: int(r["timeStamp"]))
    el = [int(r["elapsed"]) for r in rows]
    win = {f"{a}-{b}": med(el[a - 1:b]) for a, b in WINDOWS}
    meas = el[50:]
    return {"config": jtl.parent.name, "n": len(el),
            "first_connect": int(rows[0].get("Connect", 0) or 0), **win,
            "tail_ratio": round(med(el[25:50]) / med(meas), 2),
            "drift_ratio": round(med(el[150:250]) / med(el[50:150]), 2)}


def main(argv):
    out = None
    if "--csv" in argv:
        i = argv.index("--csv"); out = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    res = []
    for d in argv:
        for jtl in sorted(Path(d).glob("*/requests.jtl")):
            r = one(jtl); r["stack"] = Path(d).name; res.append(r)
    if out:
        with open(out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(res[0])); w.writeheader(); w.writerows(res)
    for s in sorted({r["stack"] for r in res}):
        rs = [r for r in res if r["stack"] == s]
        tail = [r for r in rs if r["tail_ratio"] > 1.10]
        drift = [r for r in rs if abs(r["drift_ratio"] - 1) > 0.10]
        print(f"{s}: {len(rs)} configs; tail>1.10: {len(tail)}; |drift-1|>0.10: {len(drift)}")
        for r in sorted(rs, key=lambda r: -r["tail_ratio"])[:5]:
            print("   tail", r["config"], r["tail_ratio"], {k: r[k] for k in ("1-1", "2-10", "26-50", "51-100", "151-250")})
        for r in sorted(rs, key=lambda r: -abs(r["drift_ratio"] - 1))[:5]:
            print("   drift", r["config"], r["drift_ratio"], {k: r[k] for k in ("51-100", "101-150", "151-250")})


if __name__ == "__main__":
    main(sys.argv[1:])
