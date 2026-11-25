"""
Budget by country x category for the DR deck's "Forecast vs Budget" table, from
the DR Tool workbook's budget tab (e.g. 'Budget 2027 Emea D': one row per SKU
with monthly volumes and a 'Category (map)' column), written to
chatbot/assets/budget_fy.csv (sub_segment, year, country, category, budget).

    python3 extract_budget_fy.py "~/Downloads/DR Tool_Updated EMEA DEV oct.xlsx" \
        --sheet "Budget 2027 Emea D" --sub-segment "EMEA DEVELOP" --year 2027

Rows of the same sub-segment and year are replaced; other sub-segments stay.
"""
import argparse
import collections
import csv
import datetime
import os

import openpyxl

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chatbot", "assets", "budget_fy.csv")
FIELDS = ["sub_segment", "year", "country", "category", "budget", "source_file", "extracted"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--sub-segment", required=True)
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    wb = openpyxl.load_workbook(os.path.expanduser(a.xlsx), read_only=True, data_only=True)
    ws = wb[a.sheet]
    rows = ws.iter_rows(values_only=True)
    hdr = [str(h).strip() if h is not None else "" for h in next(rows)]
    ci, cc, cv = hdr.index("Country"), hdr.index("Category (map)"), hdr.index("Vol Total")
    tot: dict = collections.defaultdict(float)
    n = 0
    for r in rows:
        if r[ci] is None or r[cc] is None:
            continue
        tot[(str(r[ci]).strip(), str(r[cc]).strip())] += float(r[cv] or 0)
        n += 1
    keep = []
    if os.path.exists(a.out):
        with open(a.out, newline="") as f:
            keep = [x for x in csv.DictReader(f)
                    if not (x["sub_segment"] == a.sub_segment and int(x["year"]) == a.year)]
    today = datetime.date.today().isoformat()
    new = [{"sub_segment": a.sub_segment, "year": a.year, "country": c, "category": cat,
            "budget": round(v, 3), "source_file": os.path.basename(a.xlsx), "extracted": today}
           for (c, cat), v in sorted(tot.items()) if abs(v) >= 0.0005]
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(keep + new)
    by_c = collections.defaultdict(float)
    for x in new:
        by_c[x["country"]] += x["budget"]
    print(f"{n} SKU rows → {len(new)} country x category rows for {a.sub_segment} {a.year} → {a.out}")
    for c, v in sorted(by_c.items(), key=lambda kv: -kv[1]):
        print(f"  {c:16s} {v:12,.0f}")
    print(f"  {'TOTAL':16s} {sum(by_c.values()):12,.0f}")


if __name__ == "__main__":
    main()
