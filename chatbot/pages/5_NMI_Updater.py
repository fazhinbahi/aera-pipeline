"""NMI Updater — Enrique's local tool, hosted, with his UI.

The list of NMIs (New Market Inputs) per group, their 24-month vectors (closed
months from Order History, the rest from Adj Forecast or a manual plan while
pending), the alerts, and the VP-format Excel per group. One shared registry in
BigQuery (nmi_data.py); numbers from the nightly pipeline tables or an on-demand
Aera pull. Screens follow his ui/index.html: teal header with cycle / data chips,
the action bar, one tab per group plus Alerts and Excluded, country chips,
sectioned table with subtotals, dialogs for add / edit / remove / cycle.
"""
import datetime as dt
import hashlib
import html as _html
import importlib
import os
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nmi_data as N
import nmi_excel as X
importlib.reload(N)
importlib.reload(X)

st.set_page_config(page_title="NMI Updater", page_icon="🧪", layout="wide", initial_sidebar_state="collapsed")

# ── his theme (teal, light), for this page only ──────────────────────────────
st.markdown("""
<style>
:root{--t900:#065D63;--t700:#0a7c82;--t500:#08A0A7;--t50:#ecf6f6;--yel:#FDD140;--yel-l:#fde9a3;--ink:#2c3d40;--mut:#6c7f82;
  --line:#d8e2e3;--bg:#f7fafa;--card:#fff;--err:#b3261e;--warn:#8a5a00;--ok:#1b7a43}
.stApp{background:var(--bg);color:var(--ink);font-family:Calibri,"Segoe UI",system-ui,sans-serif}
.stApp [data-testid="stHeader"]{background:transparent}
.block-container{padding-top:.6rem;padding-bottom:3rem;max-width:1600px}
.stApp p,.stApp li,.stApp label,.stApp .stMarkdown{color:var(--ink)}
.stApp [data-testid="stWidgetLabel"] p{font-size:12px;color:var(--mut)}
.nmi-head{background:var(--t900);color:#fff;padding:12px 20px;display:flex;align-items:center;gap:16px;flex-wrap:wrap;margin:0 0 12px;border-radius:0}
.nmi-head .h1{font-size:18px;margin:0;font-weight:700;color:#fff}
.nmi-head .chip{background:rgba(255,255,255,.15);border-radius:12px;padding:3px 10px;font-size:12px;color:#fff}
.hint{color:var(--mut);font-size:12px}
.badge{display:inline-block;min-width:18px;text-align:center;border-radius:9px;padding:0 6px;font-size:11px;background:var(--yel);color:#0d2023;margin-left:6px;font-weight:700}
.badge.red{background:var(--err);color:#fff}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
table.nmi{border-collapse:collapse;width:100%;font-size:13px}
table.nmi td{padding:5px 8px;border-bottom:1px solid var(--line)}
table.nmi td.n{text-align:right;font-variant-numeric:tabular-nums}
table.nmi tr.sub td{background:var(--t50);font-weight:700;color:var(--t900)}
table.nmi tr.tot td{background:var(--t700);color:#fff;font-weight:700}
table.nmi th{background:var(--t50);color:var(--mut);font-size:12px;padding:5px 8px;text-align:left;border-bottom:1px solid var(--line)}
table.nmi th.n{text-align:right}
.mini{border-collapse:collapse;width:100%;margin-top:6px}
.mini td{padding:2px 5px;font-size:11px;text-align:right;border:1px solid var(--line);font-variant-numeric:tabular-nums}
.mini td.act{background:var(--yel-l)}.mini th{font-size:10px;text-align:center;padding:2px 4px;color:var(--mut);border:1px solid var(--line);background:var(--t50)}
.aviso{display:flex;gap:10px;align-items:flex-start;padding:8px 10px;border-left:4px solid var(--line);background:#fafcfc;margin-bottom:6px;border-radius:0 6px 6px 0;font-size:13px}
.aviso.aviso{border-color:var(--yel)}.aviso.info{border-color:var(--t500)}.aviso.error{border-color:var(--err);background:#fdf1f0}
.aviso code{background:#eef3f3;padding:0 4px;border-radius:3px;font-size:12px}
.stpill{font-size:11px;border-radius:4px;padding:1px 6px;background:var(--yel-l);color:#5b4300;white-space:nowrap}
.stpill.ok{background:#dff3e7;color:var(--ok)}
.sku{font-family:Consolas,ui-monospace,monospace;font-size:12px}
.pend{font-style:italic;color:var(--t900)}
/* buttons: his outlined teal, primary filled */
.stApp .stButton button,.stApp .stDownloadButton button,.stApp .stFormSubmitButton button,.stApp [data-testid="stBaseButton-secondary"]{border-radius:6px;border:1px solid var(--t700);background:#fff;color:var(--t900);font-weight:500;min-height:34px}
.stApp .stButton button:hover,.stApp .stDownloadButton button:hover,.stApp .stFormSubmitButton button:hover{background:var(--t50);border-color:var(--t900);color:var(--t900)}
.stApp .stButton button[kind="primary"],.stApp [data-testid="stBaseButton-primary"],.stApp .stFormSubmitButton button[kind="primaryFormSubmit"]{background:var(--t700)!important;border-color:var(--t700)!important}
.stApp .stButton button[kind="primary"] *,.stApp [data-testid="stBaseButton-primary"] *,.stApp .stFormSubmitButton button[kind="primaryFormSubmit"] *{color:#fff!important}
.stApp .stButton button[kind="primary"]:hover,.stApp [data-testid="stBaseButton-primary"]:hover,.stApp .stFormSubmitButton button[kind="primaryFormSubmit"]:hover{background:var(--t900)!important;border-color:var(--t900)!important}
.stApp .stButton>button:disabled{opacity:.5}
/* tabs like his .tab */
[data-testid="stTabs"] [role="tablist"]{gap:4px;border-bottom:1px solid var(--line)}
[data-testid="stTab"]{padding:8px 16px;border:1px solid var(--line);border-bottom:none;border-radius:8px 8px 0 0;background:#e9f1f1;color:var(--mut)}
[data-testid="stTab"] p{color:var(--mut);font-size:14px}
[data-testid="stTab"][aria-selected="true"]{background:#fff}
[data-testid="stTab"][aria-selected="true"] p{color:var(--t900);font-weight:700}
.react-aria-SelectionIndicator{display:none}
[data-testid="stTabs"] [role="tabpanel"]{background:#fff;border:1px solid var(--line);border-top:none;border-radius:0 8px 8px 8px;padding:12px}
/* country chips (st.pills) like his .chip2 */
[data-testid="stButtonGroup"] button{border-radius:14px!important;border:1px solid var(--line)!important;background:#fff!important;font-size:12px!important;padding:2px 10px!important;min-height:26px!important}
[data-testid="stButtonGroup"] button *{color:var(--ink)!important;font-size:12px!important}
[data-testid="stButtonGroup"] button[aria-pressed="true"]{background:var(--t700)!important;border-color:var(--t700)!important}
[data-testid="stButtonGroup"] button[aria-pressed="true"] *{color:#fff!important}
/* inputs */
.stApp [data-baseweb="input"]>div,.stApp [data-baseweb="select"]>div,.stApp .stTextInput input,.stApp .stNumberInput input{border-radius:6px;border-color:var(--line)}
.st-key-nmi_bar{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 12px 0;margin-bottom:12px}
.st-key-nmi_aera_login{background:var(--t50);border:1px dashed var(--t500);border-radius:8px;padding:10px 14px 4px;margin-bottom:12px}
.st-key-nmi_detail{background:#fbfdfd;border:1px solid var(--line);border-radius:8px;padding:10px 12px 4px;margin-top:8px}
.pendbox{border:1px dashed var(--t500);border-radius:8px;padding:8px 10px;margin:8px 0}
</style>""", unsafe_allow_html=True)


# ── helpers ──────────────────────────────────────────────────────────────────
def h(s) -> str:
    return _html.escape("" if s is None else str(s))


def fmt(v, d=1) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = f"{float(v):,.{d}f}"
    return s[:-2] if d == 1 and s.endswith(".0") else s


def fmt_tam(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else (f"{float(v):g}")


def _secret(name: str) -> str:
    v = os.environ.get(name, "")
    if not v:
        try:
            v = st.secrets.get(name, "")
        except Exception:
            v = ""
    return str(v or "")


def _author() -> str:
    return st.session_state.get("nmi_author", "").strip()


def _need_author(where=st) -> bool:
    if not _author():
        where.warning("Type your name (Author) in the bar at the top first — every change to the list carries its author.")
        return True
    return False


@st.cache_data(ttl=60, show_spinner=False)
def _registry() -> dict:
    return N.load_registry()


@st.cache_data(ttl=120, show_spinner=False)
def _source() -> dict:
    return N.data_source()


@st.cache_data(ttl=3600, show_spinner="Loading the numbers…")
def _data(src_key: str, mats_key: str) -> dict:
    reg = N.load_registry()
    return N.load_data(reg, N.data_source())


def _after_write():
    _registry.clear(); _source.clear()


def _data_key(reg, src) -> tuple:
    subs, mats = N.materiales_de_registro(reg)
    return f"{src['source']}|{src['at']}", hashlib.md5("|".join(subs + mats).encode()).hexdigest()


def refresh_all():
    _after_write(); _data.clear()


# ── load ─────────────────────────────────────────────────────────────────────
reg = _registry()
if not reg["nmis"] and N.registry_count() == 0:
    with st.spinner("First start: loading Enrique's NMI list (17 Dec 2026) into the shared registry…"):
        N.seed_registry("seed")
    refresh_all()
    st.rerun()
src = _source()
datos = _data(*_data_key(reg, src))
cyc = N.ciclo(reg)

# pending NMIs that already have Adj Forecast switch to normal by themselves, once per data version (his rule)
if datos["existe"] and (reg.get("auto_check") or {}).get("data_at") != datos["meta"].get("actualizado"):
    hechos = N.auto_normalize(reg, datos, by="auto (new data)")
    N.save_setting("auto_check", {"data_at": datos["meta"].get("actualizado"), "at": dt.datetime.utcnow().isoformat(timespec="seconds"),
                                  "switched": len(hechos)}, "auto")
    if hechos:
        st.session_state["nmi_toast"] = "%d pending NMI(s) are now in Adj Forecast and were switched to normal — see Alerts." % len(hechos)
    _after_write()
    st.rerun()

filas, avisos = N.calcular(reg, datos, cyc)
groups = list(reg["grupos"].keys())
M = cyc["meses"]
na, y0 = cyc["n_actual"], cyc["y0"]
if st.session_state.pop("nmi_toast", ""):
    st.toast(st.session_state.get("_last_toast", ""))

# ── header (his teal bar with the two chips) ─────────────────────────────────
chip_cycle = "Orders through %s · forecast from %s%s" % (M[na - 1]["label"] if na else "—", M[na]["label"] if na < 12 else M[12]["label"],
                                                          " (automatic)" if cyc["auto"] else " (fixed)")
src_at = src["at"].strftime("%Y-%m-%d %H:%M UTC") if src["at"] else "—"
chip_data = ("Aera data: %s · %s" % (src_at, "nightly pipeline" if src["source"] == "pipeline" else "Aera pull by " + (src["by"] or "page"))) if datos["existe"] else "No Aera data yet"
st.markdown(f'<div class="nmi-head"><div class="h1">NMI Updater</div><span class="chip">{h(chip_cycle)}</span><span class="chip">{h(chip_data)}</span></div>',
            unsafe_allow_html=True)


# ── dialogs ──────────────────────────────────────────────────────────────────
def _nmi_form(n: dict, new: bool, pfx: str, where):
    """His single form (quick add / add with reason / edit). Returns the dict to save when the person presses Add/Save."""
    fut = [dict(m, i=i) for i, m in enumerate(M) if i >= na]
    hist = n.get("_hist")
    if hist and hist.get("od"):
        before = [(y, q) for y, q in hist["od"].items() if int(y) < y0 and q > 0]
        if before:
            where.markdown('<div class="aviso aviso"><div>Orders before %d (%s cases): check that it is a real NMI and not a SKU update or a core product.</div></div>'
                           % (y0, " · ".join("%s: %s" % (y, fmt(q)) for y, q in sorted(before))), unsafe_allow_html=True)
    if n.get("_excl"):
        where.markdown('<div class="aviso aviso"><div>This SKU was in the excluded list: %s.</div></div>' % h(n["_excl"]), unsafe_allow_html=True)
    c1, c2, c3, c4 = where.columns(4)
    grupo = c1.selectbox("Group", groups, index=groups.index(n.get("grupo")) if n.get("grupo") in groups else 0, key=f"{pfx}_grupo", disabled=not new)
    paises = sorted({p for g in groups for p in (N.catalogo_paises(reg, datos, g) + [x["pais"] for x in reg["nmis"] if x["grupo"] == g])})
    pais_opts = ([n["pais"]] if n.get("pais") and n["pais"] not in paises else []) + paises
    pais = c2.selectbox("Country (name as in Aera)", pais_opts, index=pais_opts.index(n["pais"]) if n.get("pais") in pais_opts else None,
                        key=f"{pfx}_pais", accept_new_options=True, placeholder="Choose or type")
    sku = c3.text_input("SKU" + (" (optional)" if n.get("estado") == "pendiente" else ""), value=n.get("sku", ""), key=f"{pfx}_sku")
    alias = c4.text_input("Alternate codes (comma-separated)", value=", ".join(n.get("alias") or []), key=f"{pfx}_alias", placeholder="e.g. PRUKRSLKCOLAEU")
    d1, d2, d3, d4 = where.columns([2, 1, 1, 1.4])
    nombre = d1.text_input("Sub brand (as it will appear in the Excel)", value=n.get("nombre", ""), key=f"{pfx}_nombre")
    tam = d2.text_input("Size (L)", value="" if n.get("tamano") is None else f"{n['tamano']:g}", key=f"{pfx}_tam", placeholder="0.7")
    tipo = d3.selectbox("Type", N.TIPOS, index=N.TIPOS.index(n.get("tipo", "NMI")) if n.get("tipo") in N.TIPOS else 0, key=f"{pfx}_tipo")
    estado = d4.selectbox("Is it already in Adj Forecast?", N.ESTADOS, index=N.ESTADOS.index(n.get("estado", "en_forecast")),
                          format_func=lambda v: "Yes, read from Aera" if v == "en_forecast" else "Not yet (manual volume)", key=f"{pfx}_estado")
    manual, motivo, motivo_txt, tbd = {}, "", "", False
    if estado == "pendiente":
        where.markdown('<div class="pendbox"><span class="hint">Not in Adj Forecast yet: reason and, if you have it, the manual plan.</span></div>', unsafe_allow_html=True)
        e1, e2 = where.columns([1, 2])
        motivo = e1.selectbox("Reason (required)", [""] + N.MOTIVOS, index=([""] + N.MOTIVOS).index(n.get("motivo", "")) if n.get("motivo") in N.MOTIVOS else 0,
                              key=f"{pfx}_motivo", format_func=lambda v: v or "— choose —")
        motivo_txt = e2.text_input("Explanation (required if the reason is “Other”)", value=n.get("motivo_texto", ""), key=f"{pfx}_mtxt")
        tbd = where.checkbox("Launch expected Apr-%d (TBD) when there is no volume" % (y0 + 1), value=bool(n.get("lanz_tbd")), key=f"{pfx}_tbd")
        q1, q2, q3, q4 = where.columns([1, 1, 1, 1])
        qvol = q1.number_input("Monthly volume (9L cases)", min_value=0.0, step=10.0, value=0.0, key=f"{pfx}_qvol")
        qfrom = q2.selectbox("From", [m["i"] for m in fut], format_func=lambda i: M[i]["label"], key=f"{pfx}_qfrom")
        qto = q3.selectbox("To", [m["i"] for m in fut], index=len(fut) - 1, format_func=lambda i: M[i]["label"], key=f"{pfx}_qto")
        q4.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
        if q4.button("Fill months", key=f"{pfx}_qfill", use_container_width=True):
            for m in fut:
                st.session_state[f"{pfx}_m_{m['y']}-{m['m']:02d}"] = float(qvol) if qfrom <= m["i"] <= qto else 0.0
            st.rerun(scope="fragment")
        where.markdown('<span class="hint">Volume by month (editable):</span>', unsafe_allow_html=True)
        cols = where.columns(7)
        for j, m in enumerate(fut):
            ym = f"{m['y']}-{m['m']:02d}"
            key = f"{pfx}_m_{ym}"
            if key not in st.session_state:
                st.session_state[key] = float((n.get("manual") or {}).get(ym, 0.0) or 0.0)
            v = cols[j % 7].number_input(m["label"], min_value=0.0, step=1.0, key=key)
            if v:
                manual[ym] = v
    nota = where.text_input("Internal note (not shown in the Excel)", value=n.get("nota", ""), key=f"{pfx}_nota")
    return {"grupo": grupo, "pais": pais or "", "sku": sku, "alias": [a.strip() for a in alias.split(",") if a.strip()], "nombre": nombre,
            "tamano": tam.replace(",", "."), "tipo": tipo, "estado": estado, "motivo": motivo, "motivo_texto": motivo_txt,
            "lanz_tbd": tbd, "manual": manual, "nota": nota, **({"pais_aera": n["pais_aera"]} if n.get("pais_aera") else {})}


def _search_ui(default_group: str, pfx: str):
    s1, s2, s3 = st.columns([1, 1, 2])
    g = s1.selectbox("Group", groups, index=groups.index(default_group) if default_group in groups else 0, key=f"{pfx}_sg")
    paises = N.catalogo_paises(reg, datos, g)
    p = s2.selectbox("Country", [""] + paises, format_func=lambda v: v or "All countries", key=f"{pfx}_sp")
    q = s3.text_input("Search by SKU, description or brand", key=f"{pfx}_sq", placeholder="e.g. Bushmills 12 · XGN358ORG")
    if not q and not p:
        st.markdown('<p class="hint">Type something or choose a country.</p>', unsafe_allow_html=True)
        return
    r = N.buscar(reg, datos, g, p, q)
    if r["sin_catalogo"]:
        st.markdown('<div class="aviso aviso"><div>There is no SKU catalogue yet. Click <b>Update from Aera</b> or add the NMI by typing the SKU.</div></div>', unsafe_allow_html=True)
        return
    res = r["resultados"]
    if not res:
        st.markdown('<p class="hint">No results.</p>', unsafe_allow_html=True)
        return
    df = pd.DataFrame([{"Country": a["pais"], "SKU": a["sku"], "Description": a["desc"] or a["subbrand"], "Sub brand": a["subbrand"], "L": a["tamano"],
                        f"Forecast {y0}": round(a["fc"].get(str(y0), 0.0), 1), f"Forecast {y0 + 1}": round(a["fc"].get(str(y0 + 1), 0.0), 1),
                        f"Orders {y0 - 1}": round(a["od"].get(str(y0 - 1), 0.0), 1), f"Orders {y0}": round(a["od"].get(str(y0), 0.0), 1),
                        "In list": "already in the list" if a["registrado"] else ("excluded · " + a["excluido"] if a["excluido"] else "")} for a in res])
    ev = st.dataframe(df, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row", key=f"{pfx}_sres",
                      height=min(380, 38 + 35 * len(df)),
                      column_config={c: st.column_config.NumberColumn(c, format="localized") for c in df.columns if c.startswith(("Forecast", "Orders"))})
    if r["total"] > len(res):
        st.markdown(f'<p class="hint">Showing {len(res)} of {r["total"]}: refine your search.</p>', unsafe_allow_html=True)
    rows = [i for i in ev.selection.rows if i < len(res)]
    if rows:
        a = res[rows[0]]
        if a["registrado"]:
            st.info("%s is already in the list for %s." % (a["sku"], a["pais"]))
        elif st.button("Add %s · %s…" % (a["sku"], a["pais"]), type="primary", key=f"{pfx}_sadd"):
            tc = lambda s: " ".join(w.capitalize() for w in str(s or "").lower().split())
            st.session_state["nmi_add_prefill"] = {"estado": "en_forecast", "grupo": g, "pais": a["pais"], "sku": a["sku"], "nombre": tc(a["desc"] or a["subbrand"]),
                                                   "tamano": a["tamano"], "tipo": "CAL26" if "CAL" in a["sku"].upper() and any(ch.isdigit() for ch in a["sku"]) and "CAL2" in a["sku"].upper() else "NMI",
                                                   "alias": [], "manual": {}, "_hist": a, "_excl": a["excluido"]}
            st.rerun(scope="fragment")


@st.dialog("Add NMI", width="large")
def dlg_add(default_group: str):
    pfx = "nmi_add_%s" % st.session_state.get("nmi_add_nonce", 0)
    pre = st.session_state.get("nmi_add_prefill")
    if pre is None:
        mode = st.radio("mode", ["The SKU already exists in Adj Forecast — search for it and add it in two clicks.",
                                 "It is not in Adj Forecast yet — missing SKU, RunStat pending or another reason (required)."],
                        key=f"{pfx}_mode", label_visibility="collapsed")
        if mode.startswith("The SKU"):
            _search_ui(default_group, pfx)
            if st.button("Cannot find it: add it by typing the SKU", key=f"{pfx}_manual"):
                st.session_state["nmi_add_prefill"] = {"estado": "en_forecast", "grupo": default_group, "tipo": "NMI", "alias": [], "manual": {}}
                st.rerun(scope="fragment")
            return
        pre = {"estado": "pendiente", "grupo": default_group, "tipo": "NMI", "alias": [], "manual": {}}
    else:
        if st.button("← Back to search", key=f"{pfx}_back"):
            st.session_state.pop("nmi_add_prefill", None)
            st.session_state["nmi_add_nonce"] = st.session_state.get("nmi_add_nonce", 0) + 1
            st.rerun(scope="fragment")
    d = _nmi_form(pre, True, pfx + "_f", st)
    err = st.empty()
    b1, b2 = st.columns([1, 5])
    if b1.button("Add", type="primary", key=f"{pfx}_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            r2 = _registry()
            n = N.add_nmi(r2, d, _author())
            st.session_state.pop("nmi_add_prefill", None)
            st.session_state["nmi_add_nonce"] = st.session_state.get("nmi_add_nonce", 0) + 1
            st.session_state["nmi_toast_msg"] = "NMI added: %s (%s). Its numbers come from the next data load." % (n["nombre"], n["pais"])
            refresh_all()
            st.rerun()
        except ValueError as e:
            err.error(str(e))
    if b2.button("Cancel", key=f"{pfx}_cancel"):
        st.session_state.pop("nmi_add_prefill", None)
        st.rerun()


@st.dialog("Edit NMI", width="large")
def dlg_edit(nid: str):
    n = next((x for x in reg["nmis"] if x["id"] == nid), None)
    if n is None:
        st.error("That NMI does not exist any more."); return
    pfx = f"nmi_edit_{nid}_{st.session_state.get('nmi_edit_nonce', 0)}"
    d = _nmi_form(n, False, pfx, st)
    err = st.empty()
    b1, b2, b3 = st.columns([1, 2.4, 3])
    if b1.button("Save", type="primary", key=f"{pfx}_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.update_nmi(_registry(), nid, d, _author())
            st.session_state["nmi_edit_nonce"] = st.session_state.get("nmi_edit_nonce", 0) + 1
            st.session_state["nmi_toast_msg"] = "Saved."
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))
    if n["estado"] == "pendiente" and n["sku"] and b2.button("It is now in Adj Forecast: switch to normal", key=f"{pfx}_norm", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.normalize_nmi(_registry(), nid, _author())
            st.session_state["nmi_toast_msg"] = "Switched to normal: it now reads from Adj Forecast."
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))
    if b3.button("Cancel", key=f"{pfx}_cancel"):
        st.session_state["nmi_edit_nonce"] = st.session_state.get("nmi_edit_nonce", 0) + 1
        st.rerun()


@st.dialog("Remove NMI")
def dlg_remove(nid: str):
    n = next((x for x in reg["nmis"] if x["id"] == nid), None)
    if n is None:
        st.error("That NMI does not exist any more."); return
    st.markdown("You are about to remove <b>%s</b> (%s · <span class='sku'>%s</span>) from the NMI list." % (h(n["nombre"]), h(n["pais"]), h(n["sku"] or "no SKU")),
                unsafe_allow_html=True)
    motivo = st.selectbox("Why?", N.MOTIVOS_QUITAR, key=f"nmi_rm_{nid}_m")
    texto = st.text_input("Explanation (required if “Other”)", key=f"nmi_rm_{nid}_t")
    st.markdown('<p class="hint">If it has a SKU, it is saved in “Excluded” so that the decision that it is not an NMI is remembered.</p>', unsafe_allow_html=True)
    err = st.empty()
    b1, b2 = st.columns([1, 4])
    if b1.button("Remove", type="primary", key=f"nmi_rm_{nid}_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.remove_nmi(_registry(), nid, motivo, texto, _author())
            st.session_state["nmi_toast_msg"] = "Removed."
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))
    if b2.button("Cancel", key=f"nmi_rm_{nid}_c"):
        st.rerun()


@st.dialog("Cycle")
def dlg_cycle():
    st.markdown("The last closed month is calculated automatically (the month before the current one). Orders up to that month, forecast from the next.")
    v = st.text_input("Fix the last closed month (YYYY-MM). Empty = automatic", value="" if cyc["auto"] else cyc["ultimo_cerrado"],
                      placeholder=cyc["ultimo_cerrado"], key="nmi_cyc_in")
    err = st.empty()
    b1, b2 = st.columns([1, 4])
    if b1.button("Save", type="primary", key="nmi_cyc_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.set_cycle(_registry(), v, _author())
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))
    if b2.button("Cancel", key="nmi_cyc_c"):
        st.rerun()


# ── the action bar (his .bar) ────────────────────────────────────────────────
if st.session_state.get("nmi_toast_msg"):
    st.toast(st.session_state.pop("nmi_toast_msg"))
with st.container(key="nmi_bar"):
    b0, b1, b2, b3, b4 = st.columns([1.3, 1.1, 0.9, 1.4, 3.3])
    user, pwd = _secret("AERA_USERNAME"), _secret("AERA_PASSWORD")
    app_creds = bool(user and pwd)
    if not app_creds:
        user, pwd = st.session_state.get("nmi_aera_user", ""), st.session_state.get("nmi_aera_pwd", "")
    go_flag = st.session_state.pop("nmi_aera_go", False)
    go_aera = b0.button("⟳ Update from Aera", type="primary", use_container_width=True,
                        help="Downloads Adj Forecast and Order History for the registry SKUs plus the SKU catalogue (his two ZZZZZ reports, read only, 1–2 min)."
                             + ("" if app_creds else " Asks for your Aera login the first time in a session.")) or go_flag
    if b1.button("+ Add NMI", use_container_width=True):
        st.session_state.pop("nmi_add_prefill", None)
        st.session_state["nmi_add_nonce"] = st.session_state.get("nmi_add_nonce", 0) + 1
        dlg_add(st.session_state.get("nmi_last_group", groups[0]))
    if b2.button("Cycle…", use_container_width=True, help="Fix or release the last closed month"):
        dlg_cycle()
    st.session_state["nmi_author"] = b3.text_input("Author", value=st.session_state.get("nmi_author", ""), placeholder="Your name",
                                                   label_visibility="collapsed").strip()
    b4.markdown('<div class="hint" style="padding-top:8px">%s · %d NMIs · %d alerts%s · 9L cases</div>'
                % (h(chip_data), len(filas), len(avisos), (" (%d errors)" % sum(1 for a in avisos if a["nivel"] == "error")) if any(a["nivel"] == "error" for a in avisos) else ""),
                unsafe_allow_html=True)

# ── Update from Aera (app secret, or the person's own login kept in this session) ──
if go_aera and not (user and pwd):
    st.session_state["nmi_aera_prompt"] = True
    go_aera = False
if go_aera:
    try:
        with st.status("⟳ Aera · Adj Forecast + Order History for %d SKUs" % len(N.materiales_de_registro(reg)[1]), expanded=True) as status:
            meta = N.update_from_aera(_registry(), user, pwd, by=_author() or (user if not app_creds else "page"),
                                      progress=lambda f, t: status.write(f"{f:.0%} · {t}"), log=lambda m: status.write(m))
            fresh = N.load_data(_registry(), N.data_source())
            hechos = N.auto_normalize(_registry(), fresh, by="auto after Aera pull")
            status.update(label="Done", state="complete")
        refresh_all()
        msg = "Aera data updated."
        if hechos:
            msg += " %d pending NMI(s) are now in Adj Forecast and were switched to normal: %s — see Alerts." % (
                len(hechos), ", ".join("%s (%s)" % (x["sku"], x["pais"]) for x in hechos[:6]) + ("…" if len(hechos) > 6 else ""))
        st.session_state["nmi_toast_msg"] = msg
        st.rerun()
    except N.AeraError as e:
        if app_creds:
            st.error(f"Update failed: {e}")
        else:
            st.session_state.pop("nmi_aera_pwd", None)
            st.session_state["nmi_aera_prompt"] = True
            st.session_state["nmi_aera_err"] = str(e)
    except Exception as e:
        st.error(f"Update failed: {e}")
if st.session_state.get("nmi_aera_prompt"):
    with st.container(key="nmi_aera_login"):
        st.markdown('<b>Aera login</b> <span class="hint">· your own Aera user, kept in this browser session only and never stored; the pull is read only.</span>',
                    unsafe_allow_html=True)
        err = st.session_state.pop("nmi_aera_err", "")
        if err:
            st.error(err)
        with st.form("nmi_aera_form", border=False):
            l1, l2, l3, l4 = st.columns([1.6, 1.6, 1.1, 0.8])
            u_in = l1.text_input("Aera user", value=st.session_state.get("nmi_aera_user", ""), placeholder="name@company.com")
            p_in = l2.text_input("Aera password", type="password")
            l3.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
            ok = l3.form_submit_button("Log in & update", type="primary", use_container_width=True)
            l4.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
            cancel = l4.form_submit_button("Cancel", use_container_width=True)
        if cancel:
            st.session_state["nmi_aera_prompt"] = False
            st.rerun()
        if ok:
            if not (u_in.strip() and p_in):
                st.warning("Both the user and the password are needed.")
            else:
                st.session_state["nmi_aera_user"], st.session_state["nmi_aera_pwd"] = u_in.strip(), p_in
                st.session_state["nmi_aera_prompt"] = False
                st.session_state["nmi_aera_go"] = True
                st.rerun()


# ── panels ───────────────────────────────────────────────────────────────────
def _months_table(f: dict) -> str:
    head = "".join(f"<th>{m['label']}</th>" for m in M)
    body = "".join(f"<td class=\"{'act' if i < na else ''}\">{fmt(x) or '-'}</td>" for i, x in enumerate(f["v"]))
    return f'<table class="mini"><tr>{head}</tr><tr>{body}</tr></table>'


def _detail(f: dict, where):
    st_txt = ("Pending · %s%s" % (f["motivo"], ": " + f["motivo_texto"] if f["motivo"] == "Other" else "")) if f["estado"] == "pendiente" else "In forecast"
    where.markdown('<b>%s</b> · %s · <span class="sku">%s</span>%s · <span class="stpill %s">%s</span> · %s%s'
                   % (h(f["nombre"]), h(f["pais"]), h(f["sku"] or "(no SKU)"),
                      (' <span class="hint">+ %s</span>' % h(", ".join(f["alias"]))) if f.get("alias") else "",
                      "ok" if f["estado"] == "en_forecast" else "", h(st_txt), h(f["tipo"]),
                      (' · <span class="hint">%s</span>' % h(f["nota"])) if f.get("nota") else ""), unsafe_allow_html=True)
    where.markdown(_months_table(f), unsafe_allow_html=True)
    where.markdown('<p class="hint" style="margin:4px 0 0">Yellow = orders (closed months). %s</p>' % h(f["nota2027"]), unsafe_allow_html=True)
    c1, c2, c3, c4 = where.columns([1, 1, 2.2, 4])
    if c1.button("✎ Edit", key=f"nmi_ed_{f['id']}", use_container_width=True):
        st.session_state["nmi_edit_nonce"] = st.session_state.get("nmi_edit_nonce", 0) + 1
        dlg_edit(f["id"])
    if c2.button("✕ Remove", key=f"nmi_rm_{f['id']}", use_container_width=True):
        dlg_remove(f["id"])
    if f["estado"] == "pendiente" and f["sku"] and c3.button("Switch to normal (it is in Adj Forecast)", key=f"nmi_nm_{f['id']}", use_container_width=True):
        if not _need_author(where):
            try:
                N.normalize_nmi(_registry(), f["id"], _author())
                st.session_state["nmi_toast_msg"] = "Switched to normal: it now reads from Adj Forecast."
                refresh_all(); st.rerun()
            except ValueError as e:
                where.error(str(e))


def group_panel(g: str):
    G = reg["grupos"][g]
    mine = [f for f in filas if f["grupo"] == g]
    n_err = sum(1 for a in avisos if a.get("grupo") == g and a["nivel"] == "error")
    n_al = sum(1 for a in avisos if a.get("grupo") == g)
    t1, t2, t3 = st.columns([4, 1.1, 1.1])
    t1.markdown('<div class="hint" style="padding-top:8px">File: <b>%s</b> · %sSub-segment %s · <b>%d</b> NMIs%s</div>'
                % (h(X.filename(reg, cyc, g)), ("BU %s · Region %s · " % (h(G["bu"]), h(G["region"]))) if G.get("bu") else "",
                   h(", ".join(G["subsegmentos"])), len(mine),
                   (' · <span class="badge %s">%d alert%s</span>' % ("red" if n_err else "", n_al, "s" if n_al != 1 else "")) if n_al else ""),
                unsafe_allow_html=True)
    if t2.button("Generate Excel", key=f"nmi_xls_{g}", use_container_width=True, disabled=not datos["existe"]):
        fn, data = X.build(reg, filas, avisos, datos["meta"], cyc, g)
        st.session_state[f"nmi_xlsx_{g}"] = (fn, data, dt.datetime.now().strftime("%H:%M"))
    if st.session_state.get(f"nmi_xlsx_{g}"):
        fn, data, when = st.session_state[f"nmi_xlsx_{g}"]
        t3.download_button("⬇ Download .xlsx", data=data, file_name=fn, key=f"nmi_dl_{g}", use_container_width=True,
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", help="%s · generated %s" % (fn, when))
    countries = []
    for f in mine:
        if f["pais"] not in countries:
            countries.append(f["pais"])
    pf = st.pills("Country", ["All"] + countries, default="All", key=f"nmi_pf_{g}", label_visibility="collapsed") or "All"
    shown = [f for f in mine if pf == "All" or f["pais"] == pf]
    if not shown:
        st.markdown('<p class="hint">No NMIs registered for this group.</p>', unsafe_allow_html=True)
        return
    y1 = y0 + 1
    df = pd.DataFrame([{"Country": f["pais"], "Sub brand": f["nombre"], "Size (L)": f["tamano"], "SKU": (f["sku"] or "(no SKU)") + (" +" + ", ".join(f["alias"]) if f.get("alias") else ""),
                        "Type": f["tipo"], "Status": ("Pending · %s" % f["motivo"]) if f["estado"] == "pendiente" else "In forecast",
                        "YTD": round(f["ytd"], 1), "YTG": round(f["ytg"], 1), str(y0): round(f["y1"], 1), str(y1): round(f["y2"], 1), "Note %d" % y1: f["nota2027"]}
                       for f in shown])
    pend_idx = [i for i, f in enumerate(shown) if f["estado"] == "pendiente"]
    sty = df.style.apply(lambda row: ["color: #065D63; font-weight: 600" if row.name in pend_idx else "" for _ in row], axis=1)
    cfg = {c: st.column_config.NumberColumn(c, format="localized") for c in ("YTD", "YTG", str(y0), str(y1))}
    cfg["Size (L)"] = st.column_config.NumberColumn("Size (L)", format="%g")
    cfg["Note %d" % y1] = st.column_config.TextColumn("Note %d" % y1, width="large")
    ev = st.dataframe(sty, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row", key=f"nmi_tbl_{g}_{pf}",
                      height=min(560, 38 + 35 * len(df)), column_config=cfg)
    # his subtotal / total rows
    strip = '<table class="nmi"><tr><th style="width:46%%">&nbsp;</th><th class="n">YTD</th><th class="n">YTG</th><th class="n">%d</th><th class="n">%d</th></tr>' % (y0, y1)
    for tipo, label in (("NMI", "Subtotal NMIs"), ("CAL26", "Subtotal CAL26")):
        rows = [f for f in shown if f["tipo"] == tipo]
        if rows:
            t = {k: sum(f[k] for f in rows) for k in ("ytd", "ytg", "y1", "y2")}
            strip += '<tr class="sub"><td>%s%s</td><td class="n">%s</td><td class="n">%s</td><td class="n">%s</td><td class="n">%s</td></tr>' % (
                label, "" if pf == "All" else " · " + h(pf), fmt(t["ytd"]), fmt(t["ytg"]), fmt(t["y1"]), fmt(t["y2"]))
    T = N.totales(filas, g)
    strip += '<tr class="tot"><td>TOTAL %s (all countries)</td><td class="n">%s</td><td class="n">%s</td><td class="n">%s</td><td class="n">%s</td></tr></table>' % (
        h(G["titulo"]), fmt(T["ytd"]), fmt(T["ytg"]), fmt(T["y1"]), fmt(T["y2"]))
    st.markdown(strip, unsafe_allow_html=True)
    st.markdown('<p class="hint">9L cases. YTD = orders from January to the last closed month · YTG = forecast from the current month to December. '
                'Select a row to see its 24 months, edit or remove it.</p>', unsafe_allow_html=True)
    rows = [i for i in ev.selection.rows if i < len(shown)]      # a remembered selection may outlive a removed row
    if rows:
        with st.container(key="nmi_detail"):
            _detail(shown[rows[0]], st)


def alerts_panel():
    if not avisos:
        st.markdown('<p class="hint">No alerts. Everything matches the current Aera data.</p>', unsafe_allow_html=True)
        return
    ic = {"error": "ERROR", "aviso": "Warning", "info": "Info"}
    for i, a in enumerate(avisos):
        c1, c2 = st.columns([5.2, 1.6])
        c1.markdown('<div class="aviso %s"><div><b>%s</b>%s%s%s<br>%s</div></div>' % (
            a["nivel"], ic.get(a["nivel"], a["nivel"]), (" · %s / %s" % (h(a["grupo"]), h(a["pais"]))) if a.get("grupo") else "",
            (" · <code>%s</code>" % h(a["sku"])) if a.get("sku") else "", (" · %s" % h(a["nombre"])) if a.get("nombre") else "", h(a["texto"])), unsafe_allow_html=True)
        if a.get("id"):
            with c2:
                if a["tipo"] == "ya_en_forecast" and st.button("Switch to normal", key=f"nmi_al_norm_{i}", use_container_width=True):
                    if not _need_author():
                        try:
                            N.normalize_nmi(_registry(), a["id"], _author())
                            st.session_state["nmi_toast_msg"] = "Switched to normal: it now reads from Adj Forecast."
                            refresh_all(); st.rerun()
                        except ValueError as e:
                            st.error(str(e))
                k1, k2 = st.columns(2)
                if k1.button("Edit", key=f"nmi_al_ed_{i}", use_container_width=True):
                    st.session_state["nmi_edit_nonce"] = st.session_state.get("nmi_edit_nonce", 0) + 1
                    dlg_edit(a["id"])
                if a["tipo"] in ("historico", "sin_datos") and k2.button("Remove…", key=f"nmi_al_rm_{i}", use_container_width=True):
                    dlg_remove(a["id"])


def excluded_panel():
    ex = reg.get("excluidos", [])
    if not ex:
        st.markdown('<p class="hint">No excluded SKUs.</p>', unsafe_allow_html=True)
        return
    st.markdown('<p class="hint">SKUs that were decided are NOT NMIs (SKU updates, core products…). They are remembered so they are not suggested again.</p>', unsafe_allow_html=True)
    df = pd.DataFrame([{"Group": e["grupo"], "Country": e["pais"], "SKU": e["sku"], "Description": e.get("nombre", ""),
                        "Reason": e["motivo"] + (" — " + e["texto"] if e.get("texto") else ""), "Date": e.get("fecha", "")} for e in ex])
    ev = st.dataframe(df, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row", key="nmi_tbl_excl",
                      height=min(500, 38 + 35 * len(df)))
    rows = [i for i in ev.selection.rows if i < len(ex)]
    if rows:
        e = ex[rows[0]]
        if st.button("Back to NMI: %s · %s" % (e["sku"], e["pais"]), key="nmi_excl_restore"):
            if not _need_author():
                try:
                    N.restore_excluded(_registry(), e["grupo"], e["pais"], e["sku"], _author())
                    st.session_state["nmi_toast_msg"] = "Added back as an NMI."
                    refresh_all(); st.rerun()
                except ValueError as e2:
                    st.error(str(e2))


tabs = st.tabs(groups + ["Alerts", "Excluded"])
for tab, g in zip(tabs[:len(groups)], groups):
    with tab:
        group_panel(g)
with tabs[len(groups)]:
    alerts_panel()
with tabs[len(groups) + 1]:
    excluded_panel()

st.markdown('<p class="hint" style="margin-top:18px">Closed months come from Order History; the current month onwards from Adj Forecast. '
            'Pending NMIs (not yet in Adj Forecast) use the manual volume and need a reason. Numbers: %s. '
            'The list is shared by everyone who uses this page; every change carries its author.</p>'
            % h(chip_data), unsafe_allow_html=True)
