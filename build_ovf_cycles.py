"""
Order vs Forecast — one cycle per market from the pipeline tables.

Runs right after load_to_bq.py in the daily pipeline (and by hand to seed):
for each market of the Order vs Forecast page it derives the next five months'
adjusted forecast (adjfc_raw) and the orders already booked for those months
(order_history_raw) in the shape of Enrique's two Aera reports, and appends a
cycle to BigQuery (`ovf_cycles` + `ovf_rows`) unless the same content already
exists for the market. The Streamlit page then shows it to everyone.

    python3 build_ovf_cycles.py                 # all four markets, today
    python3 build_ovf_cycles.py --market gtr    # one market
    python3 build_ovf_cycles.py --ahead 6       # six months instead of five
"""
import argparse
import datetime as dt
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "chatbot"))
import ovf_data as D  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=[m["code"] for m in D.MARKETS], default=None)
    ap.add_argument("--ahead", type=int, default=D.MONTHS_AHEAD)
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    months = D.target_months(ahead=a.ahead)
    snapshot = None
    try:
        snapshot = D._client().get_table(f"{D.GCP_PROJECT}.{D.DATASET}.adjfc_raw").modified.replace(tzinfo=None)
    except Exception as e:
        print(f"  (adjfc_raw modified time unavailable: {e})")
    print(f"Order vs Forecast cycles — months {', '.join(months)}"
          + (f" — pipeline data of {snapshot:%d %b %Y %H:%M} UTC" if snapshot else ""))
    failed = 0
    for mk in D.MARKETS:
        if a.market and mk["code"] != a.market:
            continue
        t0 = time.time()
        try:
            orders, forecast = D.build_cycle_from_bq(mk, months)
            cid, created = D.add_cycle(mk, orders, forecast, source="pipeline", months=months, snapshot_at=snapshot,
                                       cycle_date=dt.date.today(), note=a.note, created_by="pipeline")
            print(f"  {mk['name']:16s} {len(orders):>6,} order rows · {len(forecast):>7,} forecast rows → "
                  f"{'NEW cycle ' + cid if created else 'unchanged, cycle ' + cid + ' kept'} ({time.time() - t0:.0f}s)")
        except Exception as e:
            failed += 1
            print(f"  {mk['name']:16s} FAILED: {type(e).__name__}: {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
