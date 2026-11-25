"""
Budget by country – the planner's own market / customer grouping – for the DR
deck's "Forecast vs Budget by Country" slide, from a sheet such as
EMEA_ENTERP_2027_Budget_by_Country.xlsx (tab 'Country Forecast': Country,
Customer(s), AERA forecast <cy>, Budget Forecast <ny> (9LC), AERA forecast <ny>,
Abs Diff, % Diff vs Budget, a TOTAL row last), written to
chatbot/assets/budget_by_country.csv.

    python3 extract_budget_by_country.py "~/Downloads/EMEA_ENTERP_2027_Budget_by_Country.xlsx" \
        --sub-segment "EMEA ENTERP" --year 2027

Rows of the same sub-segment and year are replaced; other sub-segments stay.
The Aera forecast columns are kept as the sheet had them (the slide says so and
quotes the live screen totals beside them); the TOTAL row's budget is kept when
the sheet types it in rather than summing the rows.
"""
import argparse
import csv
import datetime
import os
import re

import openpyxl

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chatbot", "assets", "budget_by_country.csv")
FIELDS = ["sub_segment", "year", "country", "customers", "aera_cy", "budget", "aera_ny", "source_file", "extracted"]
PLAIN_SUM = re.compile(r"^=\s*[\d.\s+\-]+$")


def _num(value, formula=None) -> float:
    """A cell's number: the cached value, else a plain '=a+b-c' formula added up
    (Google Sheets exports keep no cached value for some formula cells)."""
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(formula, str) and PLAIN_SUM.match(formula):
        total = 0.0
        for sign, digits in re.findall(r"([+-]?)\s*([\d.]+)", formula[1:]):
            total += -float(digits) if sign == "-" else float(digits)
        return total
    return 0.0


def _col(hdr: list[str], *needles: str, year=None, exclude: str = "") -> int | None:
    for i, h in enumerate(hdr):
        hl = h.lower()
        if all(n in hl for n in needles) and (year is None or str(year) in h) and not (exclude and exclude in hl):
            return i
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--sheet", default=None, help="tab name (default: the first tab)")
    ap.add_argument("--sub-segment", required=True)
    ap.add_argument("--year", type=int, required=True, help="budget year (the deck's next year)")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    path = os.path.expanduser(a.xlsx)
    wb_v = openpyxl.load_workbook(path, data_only=True)
    wb_f = openpyxl.load_workbook(path, data_only=False)
    ws_v = wb_v[a.sheet] if a.sheet else wb_v.worksheets[0]
    ws_f = wb_f[ws_v.title]
    hdr = [str(c.value).strip() if c.value is not None else "" for c in ws_v[1]]
    cy = a.year - 1
    cols = {
        "country": _col(hdr, "country"),
        "customers": _col(hdr, "customer"),
        "aera_cy": _col(hdr, "aera", year=cy),
        "budget": _col(hdr, "budget", year=a.year, exclude="aera") if _col(hdr, "budget", year=a.year, exclude="aera") is not None
                  else _col(hdr, "9lc", year=a.year, exclude="aera"),
        "aera_ny": _col(hdr, "aera", year=a.year),
    }
    missing = [k for k, i in cols.items() if i is None]
    if missing:
        raise SystemExit(f"columns not found in '{ws_v.title}': {missing}; header = {hdr}")

    today = datetime.date.today().isoformat()
    rows, total_budget = [], None
    for r_v, r_f in zip(ws_v.iter_rows(min_row=2), ws_f.iter_rows(min_row=2)):
        country = r_v[cols["country"]].value
        if country is None or str(country).strip() == "":
            continue
        country = str(country).strip()
        num = {k: _num(r_v[cols[k]].value, r_f[cols[k]].value) for k in ("aera_cy", "budget", "aera_ny")}
        if country.upper() == "TOTAL":
            if isinstance(r_v[cols["budget"]].value, (int, float)):
                total_budget = float(r_v[cols["budget"]].value)
            break
        rows.append({"sub_segment": a.sub_segment, "year": a.year, "country": country,
                     "customers": str(r_v[cols["customers"]].value or "").strip(),
                     "aera_cy": round(num["aera_cy"], 3), "budget": round(num["budget"], 3),
                     "aera_ny": round(num["aera_ny"], 3),
                     "source_file": os.path.basename(path), "extracted": today})
    if not rows:
        raise SystemExit("no market rows found")
    if total_budget is not None:
        rows.append({"sub_segment": a.sub_segment, "year": a.year, "country": "TOTAL", "customers": "",
                     "aera_cy": "", "budget": round(total_budget, 3), "aera_ny": "",
                     "source_file": os.path.basename(path), "extracted": today})

    keep = []
    if os.path.exists(a.out):
        with open(a.out, newline="") as f:
            keep = [x for x in csv.DictReader(f)
                    if not (x["sub_segment"] == a.sub_segment and int(x["year"]) == a.year)]
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(keep + rows)

    body = [r for r in rows if r["country"] != "TOTAL"]
    s_b = sum(r["budget"] for r in body)
    s_cy = sum(r["aera_cy"] for r in body)
    s_ny = sum(r["aera_ny"] for r in body)
    print(f"{len(body)} markets for {a.sub_segment} {a.year} from '{ws_v.title}' → {a.out}")
    print(f"  sum of rows: Aera {cy} {s_cy:,.0f} | Budget {a.year} {s_b:,.0f} | Aera {a.year} {s_ny:,.0f}")
    if total_budget is not None:
        print(f"  sheet TOTAL budget: {total_budget:,.1f} ({total_budget - s_b:+,.1f} vs the rows)")


if __name__ == "__main__":
    main()
