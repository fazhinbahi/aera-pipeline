"""
Orchestration for the DR deck builder: scope -> tables -> PPTX bytes.

CLI (local, uses gcloud auth like the pre-work):
    python3 chatbot/dr_deck_build.py --sub-segment "EMEA DEVELOP" --out /tmp/emea_dev.pptx   # whole sub-segment
    python3 chatbot/dr_deck_build.py --sub-segment "APAC IMC" --countries Australia --out /tmp/au.pptx
    python3 chatbot/dr_deck_build.py --sub-segment "EMEA IMC" --countries Spain Italy --per-country --out /tmp/x.pptx
"""
import argparse
import datetime
import os
import sys
from typing import Callable, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dr_deck_data import (Cycle, bridge_from_fa, composition_from_fa, demand_plan_from_fa, fetch_bridge,
                          budget_by_country, fetch_budget_gap, fetch_demand_plan, fetch_fa_rows, fetch_n3_drivers,
                          fetch_npd_tracking, fetch_scope_map, pick_baseline)
from dr_deck_pptx import Section, build_deck

# How the deck names things: "IMC Australia Demand Review", "EMEA Develop",
# "Unconstrained Demand Plan _ Poland", "GTR US"
PRETTY_SUB = {
    "EMEA DEVELOP": "EMEA Develop", "EMEA ENTERP": "EMEA Enterprise",
    "APAC DEVELOP": "APAC Develop", "APAC ENTERP": "APAC Enterprise",
    "EMEA GTR": "GTR EMEA", "US GTR": "GTR US", "APAC GTR": "GTR APAC",
    "APAC IMC": "IMC APAC", "EMEA IMC": "IMC EMEA",
    "APAC": "APAC",                       # consolidated: APAC DEVELOP + APAC ENTERP (dr_deck_data.CONSOLIDATED)
    "GTR": "GTR",                         # consolidated: APAC GTR + EMEA GTR + US GTR
}


def pretty_sub(sub_segment: str) -> str:
    return PRETTY_SUB.get(sub_segment, sub_segment.title())


def section_name(business_segment: str, sub_segment: str, country: Optional[str]) -> str:
    if country:
        return f"IMC {country}" if business_segment == "IMC" else f"{pretty_sub(sub_segment)} _ {country}"
    return pretty_sub(sub_segment)


def deck_title(business_segment: str, sub_segment: str, countries: list[str]) -> str:
    if business_segment == "IMC" and len(countries) == 1:
        return f"IMC {countries[0]}"
    return pretty_sub(sub_segment)


def plan_scopes(business_segment: str, sub_segment: str, countries: list[str],
                all_countries: list[str], per_country: bool = False) -> list[tuple[str, list[str], bool]]:
    """Which sections the deck gets: (label, countries, is_subsegment_level).

    Every sub-segment is reviewed as a whole by default (Faizan, 16 Nov 2026):
    no country filter -> one section on the screen's sub-segment total rows.
    The country filter is optional and narrows the deck: one combined section
    for the selected countries (named after the country when only one is
    picked), plus one section per selected country when `per_country` is on.
    Sub-segment-level sections get a country bridge and a category bridge;
    country sections a category bridge."""
    countries = list(countries) or list(all_countries)
    whole = set(countries) >= set(all_countries)
    scopes: list[tuple[str, list[str], bool]] = []
    if whole:
        scopes.append((section_name(business_segment, sub_segment, None), countries, True))
    elif len(countries) == 1:
        # one country: the country section alone, no "(1 markets)" combined copy
        return [(section_name(business_segment, sub_segment, countries[0]), countries, False)]
    else:
        label = section_name(business_segment, sub_segment, None) + f" ({len(countries)} markets)"
        scopes.append((label, countries, True))
    if per_country:
        for c in countries:
            scopes.append((section_name(business_segment, sub_segment, c), [c], False))
    return scopes


def build_sections(business_segment: str, sub_segment: str, countries: list[str],
                   all_countries: list[str], per_country: bool = False,
                   cycle: Optional[Cycle] = None,
                   progress: Optional[Callable[[str], None]] = None,
                   chain_successors: bool = True,
                   baseline: Optional[datetime.date] = None) -> list[Section]:
    """Sections as laid out by `plan_scopes`: the whole sub-segment unless
    countries are selected, then the selected countries combined and, with
    `per_country`, one section per selected country."""
    cycle = cycle or Cycle.from_today()
    log = progress or (lambda msg: None)
    scopes = plan_scopes(business_segment, sub_segment, countries, all_countries, per_country)
    if not countries or set(countries) >= set(all_countries):
        log(f"{pretty_sub(sub_segment)} reviewed as a whole: one section on the screen's sub-segment total rows")
    elif len(scopes) == 1:
        log(f"{pretty_sub(sub_segment)} narrowed to {', '.join(scopes[0][1])}: one section")
    else:
        log(f"{pretty_sub(sub_segment)} narrowed to {len(countries)} market(s): "
            f"{len(scopes)} sections (combined, then one per country)")

    sections: list[Section] = []
    for name, cs, is_region in scopes:
        fa = fetch_fa_rows(sub_segment, cs, all_countries)
        why = ""
        dp_rtd = None
        gap = None
        bc = None
        comps: list = []
        if fa is not None:
            # Preferred: the Forecast Adjustments screen rows, Aera's own cycle
            cycle = Cycle.from_aera(fa.closed_through, fa.year)
            log(f"{name}: demand plan from the Aera screen (fetched {fa.fetch_date:%d %b %Y})")
            dp = demand_plan_from_fa(fa, cycle, sub_segment)
            fa_rtd = fetch_fa_rows(sub_segment, cs, all_countries, category="RTDS")
            if fa_rtd is not None:
                dp_rtd = demand_plan_from_fa(fa_rtd, cycle, sub_segment, category="RTDS")
                log(f"{name}: RTDs demand plan from the Aera screen")
            else:
                log(f"{name}: no RTDs rows on the Aera screen — RTDs slide carries a note instead of the table")
            # Forecast vs Budget (next year) by country x category, when a budget is
            # loaded for the scope (assets/budget_fy.csv via extract_budget_fy.py)
            try:
                gap = fetch_budget_gap(sub_segment, cs, cycle)
            except Exception as e:
                log(f"{name}: Forecast vs Budget unavailable ({e})")
            if gap is not None:
                log(f"{name}: Forecast vs Budget {gap.year} table ({len(gap.table)} rows, budget from {gap.budget_source})")
            # The planner's own 'Budget by Country' sheet (assets/budget_by_country.csv via
            # extract_budget_by_country.py), whole sub-segment only: its market groupings
            # do not follow the screen's country filter
            if set(cs) >= set(all_countries):
                try:
                    bc = budget_by_country(sub_segment, cycle, fa)
                except Exception as e:
                    log(f"{name}: Budget by Country unavailable ({e})")
                if bc is not None:
                    log(f"{name}: {bc.title} ({len(bc.table) - 1} markets, from {bc.budget_source}) "
                        f"+ split by customer ({len(bc.compositions)} charts)")
            # bridges and split waterfalls: this year and next year of each dimension,
            # stacked on one slide (Faizan, 8 Nov 2026)
            bridges = []
            for dim in (["country", "category"] if is_region else ["category"]):
                for ny in (False, True):
                    bridges.append(bridge_from_fa(fa, dim, cycle, next_year=ny))
                    comps.append(composition_from_fa(fa, dim, cycle, next_year=ny))
        else:
            # Fallback: report tables + month-start snapshots
            snap, why = pick_baseline(sub_segment, cs, cycle, baseline)
            log(f"{name}: demand plan from report tables" + (f" (baseline {snap:%d %b %Y})" if snap else ""))
            dp = fetch_demand_plan(sub_segment, cs, cycle, snap)
            if why:
                dp.footnotes.append(why)
            bridges = []
            if is_region:
                bridges.append(fetch_bridge(sub_segment, cs, "country", cycle, snap))
            bridges.append(fetch_bridge(sub_segment, cs, "category", cycle, snap))
        bridges = [b for b in bridges if b is not None]
        comps = [c for c in comps if c is not None]
        log(f"{name}: NPD tracking")
        npd = fetch_npd_tracking(sub_segment, cs, cycle)
        log(f"{name}: N-3 drivers")
        drv = fetch_n3_drivers(sub_segment, cs, chain_successors)
        log(f"{name}: forecast accuracy (monthly WMAPE / BIAS)")
        acc = acc_rtd = rca = None
        try:
            from dr_deck_accuracy import fetch_accuracy_series, fetch_rca_drivers
            acc = fetch_accuracy_series(sub_segment, cs)
            acc_rtd = fetch_accuracy_series(sub_segment, cs, category="RTDS")
            log(f"{name}: RTD accuracy series " + ("built" if acc_rtd is not None else "— no RTD units in the file"))
            rca = fetch_rca_drivers(sub_segment, cs)
            if rca is not None:
                rca.by_country = len(set(cs)) > 1      # multi-market scope: say which market each offender is in
        except Exception as e:              # the datos_reducidos tables are optional
            log(f"{name}: accuracy series unavailable ({e})")
        sections.append(Section(name=name, demand_plan=dp, demand_plan_rtd=dp_rtd, npd=npd, drivers=drv,
                                bridges=bridges, compositions=comps, accuracy=acc, accuracy_rtd=acc_rtd, rca=rca,
                                budget_gap=gap, budget_country=bc, baseline_note=why, cycle=cycle))
    return sections


def build(business_segment: str, sub_segment: str, countries: list[str], all_countries: list[str],
          per_country: bool = False, cycle: Optional[Cycle] = None,
          progress: Optional[Callable[[str], None]] = None,
          chain_successors: bool = True,
          baseline: Optional[datetime.date] = None) -> tuple[bytes, list[Section]]:
    """`countries` empty = the whole sub-segment (every country, screen totals)."""
    cycle = cycle or Cycle.from_today()
    countries = list(countries) or list(all_countries)
    sections = build_sections(business_segment, sub_segment, countries, all_countries,
                              per_country, cycle, progress, chain_successors, baseline)
    if sections and sections[0].cycle is not None:
        cycle = sections[0].cycle            # Aera's cycle when the screen rows were available
    codes = {s.name: sub_segment for s in sections}
    title = deck_title(business_segment, sub_segment, countries)
    data = build_deck(title, sections, cycle.label, cycle.year, cycle.next_year, codes)
    return data, sections


def build_xlsx(sections: list[Section]) -> bytes:
    """Every table of every section as a sheet, for drilling during the review."""
    import io
    import re

    import pandas as pd

    buf = io.BytesIO()
    used: set[str] = set()

    def _sheet(name: str) -> str:
        base = re.sub(r"[\[\]:*?/\\]", "", name)[:31]
        out, k = base, 2
        while out in used:
            out = f"{base[:28]} {k}"
            k += 1
        used.add(out)
        return out

    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for s in sections:
            stem = s.name[:22]
            if s.demand_plan is not None:
                s.demand_plan.table.round(1).to_excel(xw, sheet_name=_sheet(f"{stem} plan"))
            if s.demand_plan_rtd is not None:
                s.demand_plan_rtd.table.round(1).to_excel(xw, sheet_name=_sheet(f"{stem} plan RTDs"))
            if s.budget_gap is not None:
                s.budget_gap.table.drop(columns=["kind"]).round(3).to_excel(
                    xw, sheet_name=_sheet(f"{stem} vs Budget"), index=False)
            if s.budget_country is not None:
                s.budget_country.table.drop(columns=["kind"]).round(4).to_excel(
                    xw, sheet_name=_sheet(f"{stem} Budget by Ctry"), index=False)
            for c in s.compositions + (s.budget_country.compositions if s.budget_country is not None else []):
                what = c.title.split("by ")[-1] if "by " in c.title else "split"
                rows = [(c.total_label.replace("\n", " "), c.total, 1.0)] + \
                       [(lbl, v, (v / c.total if c.total else 0.0)) for lbl, v in (c.detail or c.parts)]
                pd.DataFrame(rows, columns=["Part", "Adj FC FY (9LC)", "Share"]).round(3).to_excel(
                    xw, sheet_name=_sheet(f"{stem} split {what}"), index=False)
            if s.npd is not None and not s.npd.table.empty:
                s.npd.table.to_excel(xw, sheet_name=_sheet(f"{stem} NPD"), index=False)
            if s.drivers is not None:
                s.drivers.table.round(2).to_excel(xw, sheet_name=_sheet(f"{stem} N-3"), index=False)
            if s.rca is not None and not s.rca.table.empty:
                s.rca.table.round(2).to_excel(xw, sheet_name=_sheet(f"{stem} RCA"), index=False)
            for acc, tag in ((s.accuracy, "accuracy"), (s.accuracy_rtd, "accuracy RTD")):
                if acc is None:
                    continue
                t = acc.table.drop(columns=["label"]).copy()
                t["wmape"] = t["wmape"].round(4); t["bias"] = t["bias"].round(4)
                t.round(1).to_excel(xw, sheet_name=_sheet(f"{stem} {tag}"), index=False)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser(description="Build a DR deck from BigQuery")
    ap.add_argument("--sub-segment", required=True)
    ap.add_argument("--business-segment", default=None,
                    help="IMC / 3PD / GTR; default: the one named in the sub-segment, else the one "
                         "with most countries (a sub-segment can sit under several)")
    ap.add_argument("--countries", nargs="*", default=None,
                    help="optional filter; default: the whole sub-segment on the screen's total rows")
    ap.add_argument("--per-country", action="store_true",
                    help="with --countries: add one section per selected country after the combined one")
    ap.add_argument("--no-chain", action="store_true",
                    help="raw Power BI view in the N-3 table (no successor chaining)")
    ap.add_argument("--baseline", default=None,
                    help="snapshot month for N-1 / M-1, e.g. 2026-10-01 (default: latest on or before this month)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    baseline = datetime.date.fromisoformat(args.baseline) if args.baseline else None

    scope = fetch_scope_map()
    homes = [b for b, subs in scope.items() if args.sub_segment in subs]
    if not homes:
        sys.exit(f"sub-segment {args.sub_segment!r} not found; known: "
                 + ", ".join(sorted({s for subs in scope.values() for s in subs})))
    if args.business_segment:
        if args.business_segment not in homes:
            sys.exit(f"{args.sub_segment!r} is not under {args.business_segment!r}; it is under {homes}")
        bseg = args.business_segment
    else:
        named = [b for b in homes if b in args.sub_segment.split()]
        bseg = named[0] if named else max(homes, key=lambda b: len(scope[b][args.sub_segment]))
    all_c = scope[bseg][args.sub_segment]
    countries = args.countries or []
    data, sections = build(bseg, args.sub_segment, countries, all_c,
                           per_country=args.per_country, progress=print,
                           chain_successors=not args.no_chain, baseline=baseline)
    with open(args.out, "wb") as f:
        f.write(data)
    print(f"✓ {len(sections)} section(s) → {args.out} ({len(data)//1024} KB)")


if __name__ == "__main__":
    main()
