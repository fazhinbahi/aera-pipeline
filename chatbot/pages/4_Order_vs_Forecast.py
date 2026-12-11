"""Order vs Forecast — Enrique's "Complete Dashboard", hosted.

Orders already booked for the next five months against the adjusted forecast,
per sub-segment, country (+ customer for EMEA Enterprise), sub-brand/size and
month, with flags, a shared action log, the evolution of an item across cycles
and the sub-brand equivalences. Same tabs, flags and statuses as the local tool;
the data is the pipeline's daily snapshot (or an on-demand pull from Aera) and
the log lives in BigQuery, so everyone sees the same thing. See ovf_data.py.
"""
import datetime as dt
import importlib
import os
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ovf_data as D
importlib.reload(D)           # pushes are live, as on the deck page

st.set_page_config(page_title="Order vs Forecast", page_icon="🧾", layout="wide")

DIRECTION_LABEL = {"C": "Order → Forecast", "F": "Forecast → Order"}


# ── caches ───────────────────────────────────────────────────────────────────
@st.cache_data(ttl=600, show_spinner=False)
def _cycles(mk_code: str) -> pd.DataFrame:
    return D.list_cycles(mk_code)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _rows(cycle_id: str):
    return D.cycle_rows(cycle_id)              # a cycle never changes once stored


@st.cache_data(ttl=60, show_spinner=False)
def _acts(mk_code: str) -> pd.DataFrame:
    return D.actions_current(mk_code)


@st.cache_data(ttl=3600, show_spinner=False)
def _mat_map() -> dict:
    return D.material_map()


@st.cache_data(ttl=120, show_spinner=False)
def _manual_pairs() -> pd.DataFrame:
    return D.manual_pairs()


def _after_write():
    _acts.clear(); _cycles.clear(); _manual_pairs.clear()


def _secret(name: str) -> str:
    v = os.environ.get(name, "")
    if not v:
        try:
            v = st.secrets.get(name, "")
        except Exception:
            v = ""
    return str(v or "")


def _fmt_date(d) -> str:
    return "" if d is None or pd.isna(d) else f"{pd.to_datetime(d):%d %b %Y}"


# ── header + scope ───────────────────────────────────────────────────────────
st.title("Order vs Forecast")
st.caption("Orders already booked for the coming months against the adjusted forecast — Enrique's review tool, "
           "shared: one set of cycles and one action log for everyone, refreshed by the nightly pipeline "
           "or on demand from Aera.")

c1, c2, c3, c4 = st.columns([1.3, 1.6, 0.8, 1.3])
with c1:
    mk = st.selectbox("Market", D.MARKETS, format_func=lambda m: f"{m['name']} · {m['desc']}", key="ovf_market")
cycles = _cycles(mk["code"])
with c2:
    if len(cycles):
        labels = list(cycles["label"])
        want = st.session_state.pop("ovf_select_cycle", None)
        idx = next((i for i, c in enumerate(cycles["cycle_id"]) if str(c) == str(want)), 0) if want else 0
        cyc_label = st.selectbox("Cycle", labels, index=idx, key=f"ovf_cycle_{mk['code']}")
        cycle = cycles.iloc[labels.index(cyc_label)].to_dict()
    else:
        cycle = None
        st.selectbox("Cycle", ["— no cycle yet —"], disabled=True)
with c3:
    thr_default = float(cycle["threshold"]) if cycle and cycle.get("threshold") else D.DEFAULT_THRESHOLD
    thr_pct = st.number_input("Threshold %", min_value=0.5, max_value=100.0, value=round(thr_default * 100, 1), step=0.5)
    threshold = thr_pct / 100.0
with c4:
    author = st.text_input("Your name (author of the actions you log)", value=st.session_state.get("ovf_author", ""),
                           placeholder="e.g. Enrique")
    st.session_state["ovf_author"] = author.strip()

subsegs = None
if len(mk["subsegments"]) > 1:
    subsegs = st.multiselect("Sub-segments", mk["subsegments"], default=mk["subsegments"], format_func=D.subseg_label) or None

# ── refresh row ──────────────────────────────────────────────────────────────
r1, r2, r3 = st.columns([1.2, 1.2, 3])
with r1:
    if st.button("⟳ Snapshot from pipeline tables", help="Builds a new cycle from the BigQuery tables the nightly "
                                                          "pipeline loads (adjfc_raw / order_history_raw)."):
        with st.spinner("Building the cycle from BigQuery…"):
            months = D.target_months()
            o, f = D.build_cycle_from_bq(mk, months)
            try:
                snap = D._client().get_table(f"{D.GCP_PROJECT}.{D.DATASET}.adjfc_raw").modified.replace(tzinfo=None)
            except Exception:
                snap = None
            cid, created = D.add_cycle(mk, o, f, "pipeline", months, snapshot_at=snap, cycle_date=dt.date.today(),
                                       created_by=author or "page")
        _after_write()
        st.session_state["ovf_select_cycle"] = cid
        st.toast("New cycle created." if created else "The tables have not changed since the last cycle — nothing new.")
        st.rerun()
with r2:
    user, pwd = _secret("AERA_USERNAME"), _secret("AERA_PASSWORD")
    if user and pwd:
        ahead = st.session_state.get("ovf_ahead", D.MONTHS_AHEAD)
        if st.button("⟳ Update from Aera now", help="Downloads the two COMPLETO reports for this market straight from "
                                                      "Aera (read only, about a minute) and stores them as a new cycle."):
            months = D.target_months(ahead=ahead)
            try:
                with st.status(f"Downloading from Aera · {', '.join(months)}", expanded=True) as status:
                    o, f = D.fetch_from_aera(mk, months, user, pwd, progress=lambda m: status.write(m))
                    cid, created = D.add_cycle(mk, o, f, "aera", months, snapshot_at=dt.datetime.utcnow(),
                                               cycle_date=dt.date.today(), created_by=author or "page")
                    status.update(label="Done", state="complete")
                _after_write()
                st.session_state["ovf_select_cycle"] = cid
                st.toast("New cycle created from Aera." if created else "Aera has not changed since the last cycle.")
                st.rerun()
            except Exception as e:
                st.error(f"Aera download failed: {e}")
    else:
        st.caption("⟳ Update from Aera now — add AERA_USERNAME and AERA_PASSWORD to the app's secrets to enable "
                   "the on-demand pull. Until then the nightly pipeline refreshes the cycles.")
with r3:
    if cycle:
        st.caption(f"Cycle **{cycle['label']}** · months {cycle['months']} · {int(cycle['n_orders']):,} order rows · "
                   f"{int(cycle['n_forecast']):,} forecast rows · data of {_fmt_date(cycle['snapshot_at'])} "
                   f"{pd.to_datetime(cycle['snapshot_at']):%H:%M} UTC" if pd.notna(cycle.get("snapshot_at")) else "")

if cycle is None:
    st.info("No cycle stored for this market yet. Click **Snapshot from pipeline tables** to create the first one.")
    st.stop()

# ── the cycle's view ─────────────────────────────────────────────────────────
with st.spinner("Matching orders and forecast…"):
    orders, forecast = _rows(str(cycle["cycle_id"]))
    acts = _acts(mk["code"])
    man = _manual_pairs()
    pairs = [(o, f) for o, f in zip(man["order_subbrand"], man["forecast_subbrand"])] + [(o, f) for o, f, _ in D.seed_pairs()]
    mp = D.MappingIndex(pairs, _mat_map(), forecast)
    view = D.build_view(mk, cycle, orders, forecast, acts, mp, threshold, subsegs=subsegs)
comp_all, fvo_all, k = view["comparison"], view["fvo"], view["kpis"]

cat_opts = [c for c in D.CAT_ORDER if (len(comp_all) and (comp_all["cat"] == c).any()) or (len(fvo_all) and (fvo_all["cat"] == c).any())]
cats = st.multiselect("Categories", cat_opts, default=[], format_func=D.cat_label, placeholder="All categories")
comp = comp_all[comp_all["cat"].isin(cats)] if (cats and len(comp_all)) else comp_all
fvo = fvo_all[fvo_all["cat"].isin(cats)] if (cats and len(fvo_all)) else fvo_all

tab_sum, tab_c, tab_f, tab_log, tab_evo, tab_map = st.tabs(
    ["Summary", "Orders → Forecast", "Forecast → Orders", "Action log", "Evolution", "Mapping"])


# ── helpers for the two review tabs ──────────────────────────────────────────
def _last_text(r) -> str:
    if not r.get("last_status"):
        return ""
    s = f"{r['last_status']} · {_fmt_date(r.get('last_date'))}"
    if r.get("last_author"):
        s += f" · {r['last_author']}"
    if r.get("last_important"):
        s = "★ " + s
    if r.get("n_actions", 0) > 1:
        s += f" (+{r['n_actions'] - 1})"
    return s


def _filtered(df: pd.DataFrame, mode: str, q: str) -> pd.DataFrame:
    if not len(df):
        return df
    if mode == "Pending":
        df = df[df["pending"]]
    elif mode == "Flagged":
        df = df[df["flag"] != "OK"]
    elif mode == "With action this cycle":
        df = df[df["acted_month"]]
    if q.strip():
        terms = [t for t in q.casefold().split() if t]
        hay = (df["country"].astype(str) + " " + df["customer"].astype(str) + " " + df["customer_name"].astype(str) + " "
               + df["subbrand"].astype(str) + " " + df.get("fc_subbrand", pd.Series("", index=df.index)).fillna("").astype(str)
               + " " + df.get("sku", pd.Series("", index=df.index)).astype(str) + " " + df["month"].astype(str)).str.casefold()
        for t in terms:
            df = df[hay.str.contains(t, regex=False)]
            hay = hay[df.index]
    return df


def _action_form(direction: str, rows: pd.DataFrame, selected: list[int], key: str):
    """Status / comment / date / important + 'Mark Done' and 'Log action' for the selected rows."""
    n = len(selected)
    st.markdown(f"**{n} row{'s' if n != 1 else ''} selected** — tick rows in the table to log an action on them.")
    f1, f2, f3, f4 = st.columns([1.4, 2.4, 1, 0.8])
    with f1:
        status = st.selectbox("Status", [c for c, _, _ in D.STATUSES], format_func=lambda c: D.STATUS_LABEL[c], key=f"{key}_status")
    with f2:
        comment = st.text_input("Comment (optional)", key=f"{key}_comment")
    with f3:
        when = st.date_input("Date the action was taken", value=dt.date.today(), key=f"{key}_date")
    with f4:
        important = st.checkbox("Important", key=f"{key}_imp")
    b1, b2, _ = st.columns([1, 1, 4])
    go_done = b1.button(f"✓ Mark Done ({n})", disabled=not n, key=f"{key}_done")
    go_log = b2.button(f"Log action ({n})", disabled=not n, key=f"{key}_log", type="primary")
    if go_done or go_log:
        if not st.session_state.get("ovf_author"):
            st.warning("Type your name at the top first — every action carries its author.")
            return
        items = rows.iloc[selected].to_dict("records")
        D.add_actions(mk["code"], items, direction, "hecho" if go_done else status, comment, when, important,
                      st.session_state["ovf_author"], str(cycle["cycle_id"]), pd.to_datetime(cycle["cycle_date"]).date())
        _after_write()
        st.toast(f"{n} action{'s' if n != 1 else ''} saved.")
        st.rerun()


NUM = st.column_config.NumberColumn(format="%.0f")
PCT = st.column_config.NumberColumn("Diff %", format="%.1f%%")

# ── Summary ──────────────────────────────────────────────────────────────────
with tab_sum:
    m = st.columns(5)
    m[0].metric("Pending orders", k["c_pending"], help="Order rows with an open flag and no closing action in this cycle")
    m[1].metric("Review", k["c_revisar"], help=f"|orders − forecast| / forecast above {threshold:.1%}")
    m[2].metric("No forecast", k["c_sin_forecast"])
    m[3].metric("Unmapped", k["c_sin_mapeo"], help="The order sub-brand could not be matched to a forecast sub-brand")
    m[4].metric("Different SKU", k["c_sku_distinto"], help="The ordered SKU is not among the forecast's SKUs")
    m = st.columns(5)
    m[0].metric("Forecast without order", k["f_sin_orden"])
    m[1].metric("Pending forecast items", k["f_pending"])
    m[2].metric("Actions this cycle (month)", k["actions_cycle"])
    m[3].metric("Persists after Done", k["persists"], help="Closed in an earlier cycle but flagged again now")
    m[4].metric("Verified", k["verified"], help="Closed in an earlier cycle and clean now")
    s1, s2 = st.columns(2)
    with s1:
        st.markdown("**By category**")
        st.dataframe(view["cat_summary"], use_container_width=True, hide_index=True)
    with s2:
        st.markdown("**By sub-segment**")
        ss = []
        for s in mk["subsegments"]:
            nc = int((comp_all["subsegment"].map(D.cf) == D.cf(s)).sum()) if len(comp_all) else 0
            nf = int((fvo_all["subsegment"].map(D.cf) == D.cf(s)).sum()) if len(fvo_all) else 0
            pend = (int(comp_all[comp_all["subsegment"].map(D.cf) == D.cf(s)]["pending"].sum()) if len(comp_all) else 0) + \
                   (int(fvo_all[fvo_all["subsegment"].map(D.cf) == D.cf(s)]["pending"].sum()) if len(fvo_all) else 0)
            ss.append({"Sub-segment": D.subseg_label(s), "Order rows": nc, "Forecast rows": nf, "Pending": pend})
        st.dataframe(pd.DataFrame(ss), use_container_width=True, hide_index=True)
    st.caption("Flags — Review: |orders − forecast| / forecast above the threshold · No forecast: orders but forecast 0 · "
               "Unmapped: the order sub-brand has no forecast equivalent (SKU or mapping) · No order: forecast but no order · "
               "Different SKU: the ordered SKU is not in the matching forecast. Matching per sub-segment + country"
               + (" + customer" if mk["customer"] else "") + " + sub-brand/size + month. Figures in 9LC.")

# ── Orders → Forecast ────────────────────────────────────────────────────────
with tab_c:
    h1, h2 = st.columns([1.5, 2])
    mode_c = h1.radio("Show", ["Pending", "Flagged", "All", "With action this cycle"], horizontal=True, key="ovf_mode_c")
    q_c = h2.text_input("Search (country, customer, sub-brand, SKU, month)", key="ovf_q_c")
    dfc = _filtered(comp, mode_c, q_c)
    if not len(dfc):
        st.info("No order rows in this view.")
    else:
        show = pd.DataFrame({
            "Sub-segment": dfc["subsegment"].map(D.subseg_label), "Country": dfc["country"],
            **({"Customer": dfc["customer_name"].where(dfc["customer_name"] != "", dfc["customer"]) + " (" + dfc["customer"] + ")"}
               if mk["customer"] else {}),
            "SubBrand (order)": dfc["subbrand"], "SubBrand (forecast)": dfc["fc_subbrand"].fillna("—"), "SKU": dfc["sku"],
            "Month": dfc["month"], "Orders": dfc["order_qty"].round(0), "Forecast": dfc["fc_qty"].round(0),
            "Diff": dfc["diff"].round(0), "Diff %": (dfc["diff_pct"] * 100).round(1), "Flag": dfc["flag_label"],
            "SKU flag": dfc["flag_sku_label"], "Pending": dfc["pending"], "Follow-up": dfc["verif"],
            "Last action": [_last_text(r) for r in dfc.to_dict("records")],
        }).reset_index(drop=True)
        ev = st.dataframe(show, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="multi-row",
                          column_config={"Orders": NUM, "Forecast": NUM, "Diff": NUM, "Diff %": PCT,
                                         "Pending": st.column_config.CheckboxColumn(disabled=True)},
                          height=min(600, 38 + 35 * len(show)), key=f"ovf_tbl_c_{cycle['cycle_id']}")
        st.caption(f"{len(dfc):,} of {len(comp):,} order rows · tick rows to log an action; the whole table is in the Excel export.")
        _action_form("C", dfc.reset_index(drop=True), list(ev.selection.rows), "c")

# ── Forecast → Orders ────────────────────────────────────────────────────────
with tab_f:
    h1, h2, h3 = st.columns([1.5, 2, 1])
    mode_f = h1.radio("Show", ["Pending", "Flagged", "All", "With action this cycle"], horizontal=True, key="ovf_mode_f")
    q_f = h2.text_input("Search (country, customer, sub-brand, month)", key="ovf_q_f")
    show_empty = h3.checkbox("Show empty forecast rows", value=False, help="Forecast 0 and no order (hidden by default)")
    dff = fvo if show_empty else (fvo[fvo["flag"] != "VACIO"] if len(fvo) else fvo)
    dff = _filtered(dff, mode_f, q_f)
    if not len(dff):
        st.info("No forecast rows in this view.")
    else:
        show = pd.DataFrame({
            "Sub-segment": dff["subsegment"].map(D.subseg_label), "Country": dff["country"],
            **({"Customer": dff["customer_name"].where(dff["customer_name"] != "", dff["customer"]) + " (" + dff["customer"] + ")"}
               if mk["customer"] else {}),
            "SubBrand (forecast)": dff["subbrand"], "SubBrand (orders)": dff["order_subbrands"], "SKUs": dff["fc_skus"],
            "Month": dff["month"], "Forecast": dff["fc_qty"].round(0), "Orders": dff["order_qty"].round(0),
            "Diff": dff["diff"].round(0), "Diff %": (dff["diff_pct"] * 100).round(1), "Flag": dff["flag_label"],
            "Pending": dff["pending"], "Follow-up": dff["verif"],
            "Last action": [_last_text(r) for r in dff.to_dict("records")],
        }).reset_index(drop=True)
        ev = st.dataframe(show, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="multi-row",
                          column_config={"Orders": NUM, "Forecast": NUM, "Diff": NUM, "Diff %": PCT,
                                         "Pending": st.column_config.CheckboxColumn(disabled=True)},
                          height=min(600, 38 + 35 * len(show)), key=f"ovf_tbl_f_{cycle['cycle_id']}")
        hidden = int((fvo["flag"] == "VACIO").sum()) if (len(fvo) and not show_empty) else 0
        st.caption(f"{len(dff):,} of {len(fvo):,} forecast items" + (f" ({hidden:,} empty hidden)" if hidden else "")
                   + " · tick rows to log an action.")
        _action_form("F", dff.reset_index(drop=True), list(ev.selection.rows), "f")

# ── Action log ───────────────────────────────────────────────────────────────
with tab_log:
    live = acts if len(acts) else acts
    l1, l2, l3, l4, l5 = st.columns([1.5, 1.2, 1.2, 1.4, 1])
    f_status = l1.multiselect("Status", [c for c, _, _ in D.STATUSES], format_func=lambda c: D.STATUS_LABEL[c], placeholder="Any status")
    f_dir = l2.selectbox("Type", ["Both", "Order → Forecast", "Forecast → Order"])
    f_country = l3.multiselect("Country", sorted(set(acts["country"])) if len(acts) else [], placeholder="All countries")
    f_from = l4.date_input("From", value=None, key="ovf_log_from")
    f_to = l4.date_input("To", value=None, key="ovf_log_to")
    f_q = l5.text_input("Search", key="ovf_log_q")
    o1, o2 = st.columns([1, 1])
    f_void = o1.checkbox("Include voided", value=False)
    f_imp = o2.checkbox("Important only", value=False)
    lg = acts.copy()
    if len(lg):
        if not f_void:
            lg = lg[lg["voided"] == 0]
        if f_status:
            lg = lg[lg["status"].isin(f_status)]
        if f_dir != "Both":
            lg = lg[lg["direction"] == ("C" if f_dir.startswith("Order") else "F")]
        if f_country:
            lg = lg[lg["country"].isin(f_country)]
        if f_from:
            lg = lg[lg["action_date"] >= f_from]
        if f_to:
            lg = lg[lg["action_date"] <= f_to]
        if f_imp:
            lg = lg[lg["important"] == 1]
        if subsegs:
            lg = lg[lg["subsegment"].map(D.cf).isin({D.cf(x) for x in subsegs})]
        if f_q.strip():
            hay = lg.astype(str).agg(" ".join, axis=1).str.casefold()
            for t in f_q.casefold().split():
                lg = lg[hay.str.contains(t, regex=False)]
                hay = hay[lg.index]
    if not len(lg):
        st.info("No actions logged" + (" for these filters." if len(acts) else " yet for this market."))
    else:
        lg = lg.sort_values(["action_date", "event_ts"], ascending=False).reset_index(drop=True)
        show = pd.DataFrame({
            "Action date": lg["action_date"].map(_fmt_date), "Cycle": lg["cycle_date"].map(_fmt_date),
            "Type": lg["direction"].map(DIRECTION_LABEL), "Sub-segment": lg["subsegment"].map(D.subseg_label),
            "Country": lg["country"], **({"Customer": lg["customer_name"].where(lg["customer_name"] != "", lg["customer"])} if mk["customer"] else {}),
            "SubBrand": lg["subbrand"], "SKU": lg["sku"], "Month": lg["month"],
            "Flag then": lg["flag_at_time"].map(lambda f: D.FLAG_LABEL.get(f, f)),
            "Orders": lg["order_qty"].round(0), "Forecast then": lg["fcst_qty"].round(0),
            "Status": lg["status"].map(lambda s: D.STATUS_LABEL.get(s, s)), "Comment": lg["comment"],
            "★": lg["important"].map(lambda v: "★" if v else ""), "Author": lg["author"],
            "Voided": lg["voided"].map(lambda v: "voided" if v else ""),
        })
        ev = st.dataframe(show, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row",
                          column_config={"Orders": NUM, "Forecast then": NUM}, height=min(520, 38 + 35 * len(show)),
                          key="ovf_tbl_log")
        st.caption(f"{len(lg):,} action{'s' if len(lg) != 1 else ''} · select one to edit, void or restore it.")
        sel = list(ev.selection.rows)
        if sel:
            cur = lg.iloc[sel[0]]
            st.markdown(f"**Edit action** — {DIRECTION_LABEL.get(cur['direction'], cur['direction'])} · {cur['country']} · "
                        f"{cur['subbrand']} · {cur['month']} · logged by {cur['author'] or '—'}")
            e1, e2, e3, e4 = st.columns([1.4, 2.4, 1, 0.8])
            codes = [c for c, _, _ in D.STATUSES]
            n_status = e1.selectbox("Status", codes, index=codes.index(cur["status"]) if cur["status"] in codes else 0,
                                    format_func=lambda c: D.STATUS_LABEL[c], key="ovf_edit_status")
            n_comment = e2.text_input("Comment", value=cur["comment"], key="ovf_edit_comment")
            n_date = e3.date_input("Action date", value=cur["action_date"], key="ovf_edit_date")
            n_imp = e4.checkbox("Important", value=bool(cur["important"]), key="ovf_edit_imp")
            b1, b2, _ = st.columns([1, 1, 4])
            if b1.button("Save changes", type="primary"):
                if not st.session_state.get("ovf_author"):
                    st.warning("Type your name at the top first.")
                else:
                    D.amend_action(cur, {"status": n_status, "comment": n_comment, "action_date": n_date,
                                         "important": 1 if n_imp else 0}, st.session_state["ovf_author"])
                    _after_write(); st.toast("Action updated."); st.rerun()
            label = "Restore" if cur["voided"] else "Void"
            if b2.button(label):
                if not st.session_state.get("ovf_author"):
                    st.warning("Type your name at the top first.")
                else:
                    D.amend_action(cur, {"voided": 0 if cur["voided"] else 1}, st.session_state["ovf_author"])
                    _after_write(); st.toast(f"Action {label.lower()}d."); st.rerun()
        # export with the current forecast of each item (latest cycle of the market)
        latest = cycles.iloc[0]
        _, latest_f = _rows(str(latest["cycle_id"]))
        exp = D.attach_current_forecast(lg, latest_f, _fmt_date(latest["cycle_date"]))
        meta = {"Market": mk["name"], "From": _fmt_date(f_from) if f_from else "", "To": _fmt_date(f_to) if f_to else "",
                "Status": ", ".join(D.STATUS_LABEL[s] for s in f_status) if f_status else "any",
                "Exported": f"{dt.datetime.now():%d %b %Y %H:%M}", "Current forecast from cycle": latest["label"]}
        st.download_button("⤓ Export log to Excel", D.log_xlsx(exp, meta),
                           file_name=f"action_log_{mk['code']}_{dt.date.today():%Y%m%d}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ── Evolution ────────────────────────────────────────────────────────────────
with tab_evo:
    st.markdown("Follow one sub-brand (or customer) across the market's cycles: orders / forecast · flag per month and cycle, "
                "and every action logged on it.")
    e1, e2, e3 = st.columns([1.2, 2, 0.8])
    countries = sorted(set(orders["country"]) | set(forecast["country"]))
    e_country = e1.selectbox("Country", ["All countries"] + countries)
    e_q = e2.text_input("Sub-brand, SKU or customer", placeholder="e.g. 1800 Cristalino")
    e_n = e3.number_input("Cycles back", min_value=2, max_value=24, value=8)
    if st.button("Search evolution", type="primary"):
        if not e_q.strip() and e_country == "All countries":
            st.warning("Narrow it down: pick a country or type a sub-brand.")
        else:
            with st.spinner("Reading the cycles…"):
                groups = D.evolution(mk, cycles.to_dict("records"), _rows, acts, mp,
                                     "" if e_country == "All countries" else e_country, e_q, subsegs, max_cycles=int(e_n))
            if not groups:
                st.info("Nothing matches.")
            for g in groups[:25]:
                who = f" · {g['customer_name'] or g['customer']}" if g["customer"] else ""
                with st.expander(f"{D.subseg_label(g['subsegment'])} · {g['country']}{who} · {g['subbrand']}"
                                 + (f" → {g['fc_subbrand']}" if g["fc_subbrand"] and g["fc_subbrand"] != g["subbrand"] else "")
                                 + (f" · {g['n_actions']} action{'s' if g['n_actions'] != 1 else ''}" if g["n_actions"] else ""),
                                 expanded=len(groups) == 1):
                    st.dataframe(g["table"], use_container_width=True, hide_index=True)
                    st.caption("Cells: orders / forecast · flag, one column per cycle.")
                    for a in sorted(g["actions"], key=lambda a: (str(a["action_date"]), str(a["event_ts"])), reverse=True):
                        st.markdown(f"- {_fmt_date(a['action_date'])} · **{D.STATUS_LABEL.get(a['status'], a['status'])}** · "
                                    f"{a['month']}{' · ' + a['sku'] if a['sku'] else ''} · {a['author'] or '—'}"
                                    + (f" — {a['comment']}" if a["comment"] else "") + (" ★" if a.get("important") else ""))
            if len(groups) > 25:
                st.caption(f"{len(groups)} groups match; the first 25 are shown — narrow the search.")

# ── Mapping ──────────────────────────────────────────────────────────────────
with tab_map:
    st.markdown("Order sub-brands are matched to forecast sub-brands **by SKU first** (the material master), then by "
                "these equivalences (Enrique's seed plus the pairs added here). Only what neither resolves shows as *Unmapped*.")
    unm = comp_all[comp_all["flag"] == "SIN_MAPEO"] if len(comp_all) else comp_all
    fc_names = sorted(set(forecast["subbrand"]) - {s for s in set(forecast["subbrand"]) if s.startswith("Not Set")})
    if len(unm):
        import difflib
        rows = []
        for sb, grp in unm.groupby("subbrand"):
            sug = difflib.get_close_matches(sb.replace("_", " ").upper(), [n.replace("-", " ") for n in fc_names], n=1, cutoff=0.5)
            rows.append({"Order SubBrand": sb, "Rows": len(grp), "SKUs": ", ".join(sorted(set(grp["sku"]))[:4]),
                         "Suggested forecast SubBrand": (fc_names[[n.replace("-", " ") for n in fc_names].index(sug[0])] if sug else "")})
        st.markdown(f"**Unmapped in this cycle — {len(rows)} order sub-brand{'s' if len(rows) != 1 else ''}**")
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.success("Every order sub-brand of this cycle resolves to a forecast sub-brand.")
    st.markdown("**Add / fix an equivalence**")
    a1, a2, a3 = st.columns([1.5, 1.5, 1.5])
    o_sb = a1.text_input("SubBrand in Order History", value=(sorted(set(unm["subbrand"]))[0] if len(unm) else ""), key="ovf_map_o")
    f_sb = a2.selectbox("SubBrand in Forecast", [""] + fc_names, key="ovf_map_f")
    notes = a3.text_input("Notes", key="ovf_map_n")
    if st.button("Save equivalence", disabled=not (o_sb.strip() and f_sb)):
        if not st.session_state.get("ovf_author"):
            st.warning("Type your name at the top first.")
        else:
            D.save_mapping(o_sb, f_sb, notes, st.session_state["ovf_author"])
            _after_write(); st.toast("Equivalence saved."); st.rerun()
    st.markdown(f"**Manual equivalences — {len(man)}** (the seed holds {len(D.seed_pairs())} more)")
    if len(man):
        mshow = man.rename(columns={"order_subbrand": "SubBrand — Order History", "forecast_subbrand": "SubBrand — Forecast",
                                    "notes": "Notes", "event_by": "By", "event_ts": "When"}).drop(columns=["pair_id"])
        ev = st.dataframe(mshow, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row", key="ovf_tbl_map")
        sel = list(ev.selection.rows)
        if sel and st.button("Delete selected equivalence"):
            cur = man.iloc[sel[0]]
            D.save_mapping(cur["order_subbrand"], cur["forecast_subbrand"], cur["notes"], st.session_state.get("ovf_author") or "page",
                           pair_id=cur["pair_id"], deleted=True)
            _after_write(); st.toast("Equivalence deleted."); st.rerun()
