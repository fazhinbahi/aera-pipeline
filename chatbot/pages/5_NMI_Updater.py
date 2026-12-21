"""NMI Updater — Enrique's local tool, hosted, with his UI (ui/index.html).

The list of NMIs (New Market Inputs) per group, their 24-month vectors (closed
months from Order History, the rest from Adj Forecast or a manual plan while
pending), the alerts, and the VP-format Excel per group. One shared registry in
BigQuery (nmi_data.py); numbers from the nightly pipeline tables or an on-demand
Aera pull. Screens follow his page: teal header with the cycle and data chips
(the cycle chip opens the cycle dialog), the white action bar (Update from Aera,
+ Add NMI, one "Generate Excel <group>" button per group), tabs with count
badges (groups, Alerts, Excluded), country chips, the sectioned table (NMIs /
CAL26 section rows, subtotals, total, status pills, pending rows in italic teal),
the 24-month mini table, and his dialogs (add in two modes, edit, remove, cycle).
"""
import datetime as dt
import hashlib
import html as _html
import importlib
import math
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

T900, T700, T500, T50, YEL, YEL_L, INK, MUT, LINE = "#065D63", "#0a7c82", "#08A0A7", "#ecf6f6", "#FDD140", "#fde9a3", "#2c3d40", "#6c7f82", "#d8e2e3"

# ── his stylesheet (index.html), mapped onto Streamlit's widgets ─────────────
st.markdown(f"""
<style>
:root{{--t900:{T900};--t700:{T700};--t500:{T500};--t50:{T50};--yel:{YEL};--yel-l:{YEL_L};--ink:{INK};--mut:{MUT};
  --line:{LINE};--bg:#f7fafa;--card:#fff;--err:#b3261e;--warn:#8a5a00;--ok:#1b7a43}}
.stApp{{background:var(--bg);color:var(--ink)}}
.stApp p,.stApp label,.stApp input,.stApp td,.stApp th,.stApp li,.stApp h2,.stApp .stMarkdown,.stApp [data-testid="stWidgetLabel"]{{font-family:Calibri,"Segoe UI",system-ui,sans-serif}}
.stApp [data-testid="stHeader"]{{background:transparent}}
.block-container{{padding-top:.4rem;padding-bottom:3rem;max-width:1760px}}
.stApp p,.stApp li,.stApp label,.stApp .stMarkdown{{color:var(--ink);font-size:14px}}
.stApp [data-testid="stWidgetLabel"] p{{font-size:12px;color:var(--mut);margin-bottom:2px}}
.hint{{color:var(--mut);font-size:12px}}
/* header */
.st-key-nmi_head{{background:var(--t900);padding:10px 20px 2px;margin:0 0 12px;border-radius:0}}
.st-key-nmi_head .h1{{font-size:18px;font-weight:700;color:#fff;margin:0;line-height:34px}}
.st-key-nmi_head .chip{{display:inline-block;background:rgba(255,255,255,.15);border-radius:12px;padding:3px 10px;font-size:12px;color:#fff;line-height:20px;margin-top:4px}}
.st-key-nmi_head .stButton button{{background:rgba(255,255,255,.15)!important;border:none!important;border-radius:12px!important;min-height:26px!important;padding:3px 10px!important;margin-top:4px}}
.st-key-nmi_head .stButton button *{{color:#fff!important;font-size:12px!important}}
.st-key-nmi_head .stButton button:hover{{background:rgba(255,255,255,.28)!important}}
/* bar */
.st-key-nmi_bar{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px 0;margin-bottom:12px}}
.st-key-nmi_bar .stTextInput input{{padding:5px 7px}}
.st-key-nmi_bar .stButton button,.st-key-nmi_bar .stDownloadButton button{{padding:4px 8px;white-space:nowrap}}
.st-key-nmi_bar .stButton button p,.st-key-nmi_bar .stDownloadButton button p{{font-size:13.5px;white-space:nowrap}}
/* buttons: his outlined teal, primary filled */
.stApp .stButton button,.stApp .stDownloadButton button,.stApp .stFormSubmitButton button,.stApp [data-testid="stBaseButton-secondary"]{{border-radius:6px;border:1px solid var(--t700);background:#fff;color:var(--t900);font-weight:400;min-height:32px;padding:4px 12px}}
.stApp .stButton button *,.stApp .stDownloadButton button *{{color:var(--t900);font-size:14px}}
.stApp .stButton button:hover,.stApp .stDownloadButton button:hover,.stApp .stFormSubmitButton button:hover{{background:var(--t50);border-color:var(--t700)}}
.stApp .stButton button[kind="primary"],.stApp [data-testid="stBaseButton-primary"],.stApp .stFormSubmitButton button[kind="primaryFormSubmit"]{{background:var(--t700)!important;border-color:var(--t700)!important}}
.stApp .stButton button[kind="primary"] *,.stApp [data-testid="stBaseButton-primary"] *,.stApp .stFormSubmitButton button[kind="primaryFormSubmit"] *{{color:#fff!important}}
.stApp .stButton button[kind="primary"]:hover,.stApp [data-testid="stBaseButton-primary"]:hover,.stApp .stFormSubmitButton button[kind="primaryFormSubmit"]:hover{{background:var(--t900)!important;border-color:var(--t900)!important}}
.stApp .stButton button:disabled{{opacity:.5}}
.stApp .stDownloadButton button{{border-color:var(--ok);background:#dff3e7}} .stApp .stDownloadButton button *{{color:var(--ok)}}
/* tabs (st.pills in nmi_tabs) like his .tab + .badge */
.st-key-nmi_tabs [data-testid="stButtonGroup"]{{gap:4px;flex-wrap:wrap}}
.st-key-nmi_tabs [data-testid="stButtonGroup"] button{{border-radius:8px 8px 0 0!important;border:1px solid var(--line)!important;border-bottom:none!important;background:#e9f1f1!important;padding:8px 16px!important;min-height:38px!important;margin:0!important}}
.st-key-nmi_tabs [data-testid="stButtonGroup"] button *{{color:var(--mut)!important;font-size:14px!important;font-weight:400}}
.st-key-nmi_tabs [data-testid="stButtonGroup"] button[aria-pressed="true"]{{background:#fff!important}}
.st-key-nmi_tabs [data-testid="stButtonGroup"] button[aria-pressed="true"] *{{color:var(--t900)!important;font-weight:700}}
.st-key-nmi_tabs [data-testid="stButtonGroup"] button code{{background:var(--yel);color:#0d2023!important;border-radius:9px;padding:0 6px;font-size:11px!important;font-weight:700;font-family:Calibri,"Segoe UI",system-ui,sans-serif;margin-left:4px}}
.st-key-nmi_tabs [data-testid="stButtonGroup"] button code.red{{background:var(--err);color:#fff!important}}
.st-key-nmi_tabs{{margin-bottom:-14px}}
/* panel */
.st-key-nmi_panel{{background:var(--card);border:1px solid var(--line);border-radius:0 8px 8px 8px;padding:12px 12px 4px}}
/* country chips like his .chip2 */
.st-key-nmi_panel [data-testid="stButtonGroup"] button{{border-radius:14px!important;border:1px solid var(--line)!important;background:#fff!important;padding:2px 10px!important;min-height:24px!important}}
.st-key-nmi_panel [data-testid="stButtonGroup"] button *{{color:var(--ink)!important;font-size:12px!important;font-weight:400}}
.st-key-nmi_panel [data-testid="stButtonGroup"] button[aria-pressed="true"]{{background:var(--t700)!important;border-color:var(--t700)!important}}
.st-key-nmi_panel [data-testid="stButtonGroup"] button[aria-pressed="true"] *{{color:#fff!important}}
/* the mini months table (his .mini) and the expanded row */
.st-key-nmi_detail{{background:#fbfdfd;border:1px solid var(--line);border-radius:6px;padding:8px 10px 2px;margin-top:6px}}
.mini{{border-collapse:collapse;width:100%;margin-top:6px}}
.mini td{{padding:2px 5px;font-size:11px;text-align:right;border:1px solid var(--line);font-variant-numeric:tabular-nums}}
.mini td.act{{background:var(--yel-l)}} .mini th{{font-size:10px;text-align:center;padding:2px 4px;color:var(--mut);border:1px solid var(--line);background:var(--t50);font-weight:400}}
.stpill{{font-size:11px;border-radius:4px;padding:1px 6px;background:var(--yel-l);color:#5b4300;white-space:nowrap}} .stpill.ok{{background:#dff3e7;color:var(--ok)}}
.sku{{font-family:Consolas,ui-monospace,monospace;font-size:12px}} .pend{{font-style:italic;color:var(--t900)}}
/* alerts (his .aviso) */
.aviso{{display:flex;gap:10px;align-items:flex-start;padding:8px 10px;border-left:4px solid var(--line);background:#fafcfc;margin-bottom:6px;border-radius:0 6px 6px 0;font-size:14px}}
.aviso.aviso{{border-color:var(--yel)}} .aviso.info{{border-color:var(--t500)}} .aviso.error{{border-color:var(--err);background:#fdf1f0}}
.aviso code{{background:#eef3f3;padding:0 4px;border-radius:3px;font-size:12px;font-family:Consolas,ui-monospace,monospace}}
/* excluded table rows */
.xh{{font-size:12px;color:var(--mut);background:var(--t50);padding:5px 8px;border-bottom:1px solid var(--line)}}
.xc{{padding:7px 8px;border-bottom:1px solid var(--line);font-size:14px}}
/* dialogs: his .dh teal title bar, .seg mode cards, dashed pending box */
[data-testid="stDialog"] [role="dialog"]{{border:1px solid var(--line);border-radius:10px;padding:0!important;overflow:hidden}}
[data-testid="stDialog"] [role="dialog"]>h2{{background:var(--t900);color:#fff;font-size:15px;font-weight:700;padding:11px 16px;margin:0;line-height:20px}}
[data-testid="stDialog"] [role="dialog"]>button{{top:8px;right:10px}} [data-testid="stDialog"] [role="dialog"]>button *{{color:#fff!important}}
[data-testid="stDialog"] [role="dialog"]>div{{padding:14px 16px 12px}}
.st-key-nmi_addmode .stRadio [role="radiogroup"]{{display:flex;gap:8px;flex-direction:row}}
.st-key-nmi_addmode .stRadio [role="radiogroup"] label{{flex:1;border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:0;cursor:pointer}}
.st-key-nmi_addmode .stRadio [role="radiogroup"] label:has(input:checked){{border-color:var(--t700);background:var(--t50)}}
.st-key-nmi_addmode .stRadio label p{{font-size:14px;color:var(--ink)}}
.st-key-nmi_addmode .stRadio label:has(input:checked)>div:first-child{{background-color:var(--t700)!important;border-color:var(--t700)!important}}
.stApp .stCheckbox label:has(input:checked)>span:first-child{{background-color:var(--t700)!important;border-color:var(--t700)!important}}
.pendbox{{border:1px dashed var(--t500);border-radius:8px;padding:6px 10px;margin:8px 0 4px;color:var(--mut);font-size:12px}}
.st-key-nmi_aera_login{{background:var(--t50);border:1px dashed var(--t500);border-radius:8px;padding:10px 14px 4px;margin-bottom:12px}}
/* inputs */
.stApp [data-baseweb="input"]>div,.stApp [data-baseweb="select"]>div,.stApp .stTextInput input,.stApp .stNumberInput input{{border-radius:6px;border-color:var(--line)}}
.stApp [data-testid="stToast"]{{background:var(--t900);color:#fff;border-radius:8px}} .stApp [data-testid="stToast"] *{{color:#fff}}
</style>""", unsafe_allow_html=True)


# ── helpers ──────────────────────────────────────────────────────────────────
def h(s) -> str:
    return _html.escape("" if s is None else str(s))


def fmt(v, d=1) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    s = f"{float(v):,.{d}f}"
    return s[:-2] if d == 1 and s.endswith(".0") else s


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
        st.session_state["nmi_toast_msg"] = "%d pending NMI(s) are now in Adj Forecast and were switched to normal — see Alerts." % len(hechos)
    _after_write()
    st.rerun()

filas, avisos = N.calcular(reg, datos, cyc)
groups = list(reg["grupos"].keys())
M = cyc["meses"]
na, y0 = cyc["n_actual"], cyc["y0"]
y1 = y0 + 1
n_err = sum(1 for a in avisos if a["nivel"] == "error")


# ── dialogs (his <dialog>) ───────────────────────────────────────────────────
def _nmi_form(n: dict, new: bool, pfx: str, where):
    """His single form (quick add, add with reason, edit) → the dict to save."""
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
        where.markdown('<div class="pendbox">Not in Adj Forecast yet: the reason is required; the manual plan is optional.</div>', unsafe_allow_html=True)
        e1, e2 = where.columns([1, 2])
        motivo = e1.selectbox("Reason (required)", [""] + N.MOTIVOS, index=([""] + N.MOTIVOS).index(n.get("motivo", "")) if n.get("motivo") in N.MOTIVOS else 0,
                              key=f"{pfx}_motivo", format_func=lambda v: v or "— choose —")
        motivo_txt = e2.text_input("Explanation (required if the reason is “Other”)", value=n.get("motivo_texto", ""), key=f"{pfx}_mtxt")
        tbd = where.checkbox("Launch expected Apr-%d (TBD) when there is no volume" % y1, value=bool(n.get("lanz_tbd")), key=f"{pfx}_tbd")
        q1, q2, q3, q4 = where.columns([1, 1, 1, 1])
        qvol = q1.number_input("Monthly volume (9L cases)", min_value=0.0, step=10.0, value=0.0, key=f"{pfx}_qvol")
        qfrom = q2.selectbox("From", [m["i"] for m in fut], format_func=lambda i: M[i]["label"], key=f"{pfx}_qfrom")
        qto = q3.selectbox("To", [m["i"] for m in fut], index=len(fut) - 1, format_func=lambda i: M[i]["label"], key=f"{pfx}_qto")
        q4.markdown('<div style="height:26px"></div>', unsafe_allow_html=True)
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
                        f"Forecast {y0}": round(a["fc"].get(str(y0), 0.0), 1), f"Forecast {y1}": round(a["fc"].get(str(y1), 0.0), 1),
                        f"Orders {y0 - 1}": round(a["od"].get(str(y0 - 1), 0.0), 1), f"Orders {y0}": round(a["od"].get(str(y0), 0.0), 1),
                        "": "already in the list" if a["registrado"] else ("excluded · " + a["excluido"] if a["excluido"] else "")} for a in res])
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
                                                   "tamano": a["tamano"], "tipo": "CAL26" if "CAL2" in a["sku"].upper() else "NMI",
                                                   "alias": [], "manual": {}, "_hist": a, "_excl": a["excluido"]}
            st.rerun(scope="fragment")


@st.dialog("Add NMI", width="large")
def dlg_add(default_group: str):
    pfx = "nmi_add_%s" % st.session_state.get("nmi_add_nonce", 0)
    pre = st.session_state.get("nmi_add_prefill")
    if pre is None:
        with st.container(key="nmi_addmode"):
            mode = st.radio("mode", ["**The SKU already exists in Adj Forecast**  \nSearch for it and add it in two clicks.",
                                     "**It is not in Adj Forecast yet**  \nMissing SKU, RunStat pending or another reason (required)."],
                            key=f"{pfx}_mode", label_visibility="collapsed")
        if mode.startswith("**The SKU"):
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
    b1, b2, b3 = st.columns([4, 1, 1])
    if b3.button("Add", type="primary", key=f"{pfx}_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            n = N.add_nmi(_registry(), d, _author())
            st.session_state.pop("nmi_add_prefill", None)
            st.session_state["nmi_add_nonce"] = st.session_state.get("nmi_add_nonce", 0) + 1
            st.session_state["nmi_toast_msg"] = "NMI added: %s (%s). Its numbers come from the next data load." % (n["nombre"], n["pais"])
            st.session_state["nmi_tab"] = d["grupo"]
            refresh_all()
            st.rerun()
        except ValueError as e:
            err.error(str(e))
    if b2.button("Cancel", key=f"{pfx}_cancel", use_container_width=True):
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
    b0, b1, b2, b3 = st.columns([2.2, 2.4, 1, 1])
    if n["estado"] == "pendiente" and n["sku"] and b1.button("It is now in Adj Forecast: switch to normal", key=f"{pfx}_norm", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.normalize_nmi(_registry(), nid, _author())
            st.session_state["nmi_toast_msg"] = "Switched to normal: it now reads from Adj Forecast."
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))
    if b2.button("Cancel", key=f"{pfx}_cancel", use_container_width=True):
        st.session_state["nmi_edit_nonce"] = st.session_state.get("nmi_edit_nonce", 0) + 1
        st.rerun()
    if b3.button("Save", type="primary", key=f"{pfx}_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.update_nmi(_registry(), nid, d, _author())
            st.session_state["nmi_edit_nonce"] = st.session_state.get("nmi_edit_nonce", 0) + 1
            st.session_state["nmi_toast_msg"] = "Saved."
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))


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
    b0, b1, b2 = st.columns([3, 1, 1])
    if b1.button("Cancel", key=f"nmi_rm_{nid}_c", use_container_width=True):
        st.rerun()
    if b2.button("Remove", type="primary", key=f"nmi_rm_{nid}_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.remove_nmi(_registry(), nid, motivo, texto, _author())
            st.session_state["nmi_toast_msg"] = "Removed."
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))


@st.dialog("Cycle")
def dlg_cycle():
    st.markdown("The last closed month is calculated automatically (the month before the current one). Orders up to that month, forecast from the next.")
    v = st.text_input("Fix the last closed month (YYYY-MM). Empty = automatic", value="" if cyc["auto"] else cyc["ultimo_cerrado"],
                      placeholder=cyc["ultimo_cerrado"], key="nmi_cyc_in")
    err = st.empty()
    b0, b1, b2 = st.columns([3, 1, 1])
    if b1.button("Cancel", key="nmi_cyc_c", use_container_width=True):
        st.rerun()
    if b2.button("Save", type="primary", key="nmi_cyc_ok", use_container_width=True):
        if _need_author(err):
            return
        try:
            N.set_cycle(_registry(), v, _author())
            refresh_all(); st.rerun()
        except ValueError as e:
            err.error(str(e))


# ── header (his <header>: title + cycle chip (clickable) + data chip) ────────
chip_cycle = "Orders through %s · forecast from %s%s" % (M[na - 1]["label"] if na else "—", M[na]["label"] if na < 12 else M[12]["label"],
                                                          " (automatic)" if cyc["auto"] else " (fixed)")
src_at = src["at"].strftime("%Y-%m-%d %H:%M") if src["at"] else "—"
chip_data = ("Aera data: %s UTC · %s" % (src_at, "nightly pipeline" if src["source"] == "pipeline" else "Aera pull by " + (src["by"] or "page"))) if datos["existe"] else "No Aera data yet"
if st.session_state.get("nmi_toast_msg"):
    st.toast(st.session_state.pop("nmi_toast_msg"))
with st.container(key="nmi_head"):
    h0, h1, h2, h3 = st.columns([1.0, 3.1, 4.2, 3.6])
    h0.markdown('<div class="h1">NMI Updater</div>', unsafe_allow_html=True)
    if h1.button(chip_cycle, key="nmi_chip_cycle", help="Change the last closed month"):
        dlg_cycle()
    h2.markdown('<span class="chip">%s</span>' % h(chip_data), unsafe_allow_html=True)

# ── action bar (his .bar) ────────────────────────────────────────────────────
with st.container(key="nmi_bar"):
    b0, b1, b2, b3, b4 = st.columns([1.3, 2.6, 0.9, 1.4, 0.2])
    user, pwd = _secret("AERA_USERNAME"), _secret("AERA_PASSWORD")
    app_creds = bool(user and pwd)
    if not app_creds:
        user, pwd = st.session_state.get("nmi_aera_user", ""), st.session_state.get("nmi_aera_pwd", "")
    go_flag = st.session_state.pop("nmi_aera_go", False)
    go_aera = b0.button("Update from Aera", type="primary", use_container_width=True,
                        help="Downloads Adj Forecast and Order History for the registry SKUs plus the SKU catalogue (his two ZZZZZ reports, read only, 1–2 min)."
                             + ("" if app_creds else " Asks for your Aera login the first time in a session.")) or go_flag
    b1.markdown('<div class="hint" style="padding-top:7px">%d NMIs · %d alert%s%s · 9L cases · %s</div>'
                % (len(filas), len(avisos), "" if len(avisos) == 1 else "s", (" (%d errors)" % n_err) if n_err else "",
                   "numbers from the nightly pipeline" if src["source"] == "pipeline" else "numbers from the last Aera pull"), unsafe_allow_html=True)
    if b2.button("+ Add NMI", type="primary", use_container_width=True):
        st.session_state.pop("nmi_add_prefill", None)
        st.session_state["nmi_add_nonce"] = st.session_state.get("nmi_add_nonce", 0) + 1
        dlg_add(st.session_state.get("nmi_tab") if st.session_state.get("nmi_tab") in groups else groups[0])
    st.session_state["nmi_author"] = b3.text_input("Author", value=st.session_state.get("nmi_author", ""), placeholder="Author (your name)",
                                                   label_visibility="collapsed").strip()
    xcols = st.columns(len(groups) + 1)
    for col, g in zip(xcols, groups):
        done = st.session_state.get(f"nmi_xlsx_{g}")
        if done:
            fn, data, when = done
            col.download_button("⬇ %s" % g, data=data, file_name=fn, key=f"nmi_dl_{g}", use_container_width=True,
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", help="%s · generated %s" % (fn, when))
        elif col.button("Generate Excel %s" % g, key=f"nmi_xls_{g}", use_container_width=True, disabled=not datos["existe"]):
            fn, data = X.build(reg, filas, avisos, datos["meta"], cyc, g)
            st.session_state[f"nmi_xlsx_{g}"] = (fn, data, dt.datetime.now().strftime("%H:%M"))
            st.rerun()
    if any(st.session_state.get(f"nmi_xlsx_{g}") for g in groups):
        if xcols[-1].button("↺ reset", key="nmi_xls_reset", use_container_width=True, help="Hide the downloads and show the Generate buttons again"):
            for g in groups:
                st.session_state.pop(f"nmi_xlsx_{g}", None)
            st.rerun()

# ── Update from Aera (app secret, or the person's own login kept in this session) ──
if go_aera and not (user and pwd):
    st.session_state["nmi_aera_prompt"] = True
    go_aera = False
if go_aera:
    try:
        with st.status("Aera · Adj Forecast + Order History for %d SKUs" % len(N.materiales_de_registro(reg)[1]), expanded=True) as status:
            N.update_from_aera(_registry(), user, pwd, by=_author() or (user if not app_creds else "page"),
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
            l3.markdown('<div style="height:26px"></div>', unsafe_allow_html=True)
            ok = l3.form_submit_button("Log in & update", type="primary", use_container_width=True)
            l4.markdown('<div style="height:26px"></div>', unsafe_allow_html=True)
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


# ── tabs with his count badges (st.pills styled as his .tab) ─────────────────
def _tab_label(k: str) -> str:
    if k == "avisos":
        return "Alerts `%d`" % len(avisos)
    if k == "excl":
        return "Excluded `%d`" % len(reg.get("excluidos", []))
    return "%s `%d`" % (k, sum(1 for f in filas if f["grupo"] == k))


tab_keys = groups + ["avisos", "excl"]
if st.session_state.get("nmi_tab") not in tab_keys:
    st.session_state["nmi_tab"] = groups[0]
if n_err:   # his .badge.red on the Alerts tab (second-to-last pill) when there are errors
    st.markdown('<style>.st-key-nmi_tabs [data-testid="stButtonGroup"]>div>button:nth-last-child(2) code{background:var(--err)!important;color:#fff!important}</style>',
                unsafe_allow_html=True)
with st.container(key="nmi_tabs"):
    tab = st.pills("tabs", tab_keys, format_func=_tab_label, key="nmi_tab", label_visibility="collapsed") or groups[0]


# ── panels ───────────────────────────────────────────────────────────────────
def _months_table(f: dict) -> str:
    head = "".join(f"<th>{m['label']}</th>" for m in M)
    body = "".join(f"<td class=\"{'act' if i < na else ''}\">{fmt(x) or '-'}</td>" for i, x in enumerate(f["v"]))
    return f'<table class="mini"><tr>{head}</tr><tr>{body}</tr></table>'


def _detail(f: dict, where):
    st_txt = ("Pending · %s%s" % (f["motivo"], ": " + f["motivo_texto"] if f["motivo"] == "Other" else "")) if f["estado"] == "pendiente" else "In forecast"
    where.markdown('<span class="%s"><b>%s</b></span> · %s · <span class="sku">%s</span>%s · <span class="stpill %s">%s</span> · %s%s'
                   % ("pend" if f["estado"] == "pendiente" else "", h(f["nombre"]), h(f["pais"]), h(f["sku"] or "(no SKU)"),
                      (' <span class="hint">+ %s</span>' % h(", ".join(f["alias"]))) if f.get("alias") else "",
                      "ok" if f["estado"] == "en_forecast" else "", h(st_txt), h(f["tipo"]),
                      (' · <span class="hint">%s</span>' % h(f["nota"])) if f.get("nota") else ""), unsafe_allow_html=True)
    where.markdown(_months_table(f), unsafe_allow_html=True)
    where.markdown('<p class="hint" style="margin:4px 0 0">Yellow = orders (closed months). %s</p>' % h(f["nota2027"]), unsafe_allow_html=True)
    c1, c2, c3, c4 = where.columns([0.9, 0.9, 2.4, 4])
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


SEC_TITLES = {"NMI": "NMIs — New Market Inputs", "CAL26": "CAL26 — Calavera (one-shot NMIs)"}


def group_panel(g: str):
    G = reg["grupos"][g]
    mine = [f for f in filas if f["grupo"] == g]
    st.markdown('<div class="hint">File: <b>%s</b> · %sSub-segment %s</div>'
                % (h(X.filename(reg, cyc, g)), ("BU %s · Region %s · " % (h(G["bu"]), h(G["region"]))) if G.get("bu") else "", h(", ".join(G["subsegmentos"]))),
                unsafe_allow_html=True)
    countries = []
    for f in mine:
        if f["pais"] not in countries:
            countries.append(f["pais"])
    pf = st.pills("Country", ["All"] + countries, default="All", key=f"nmi_pf_{g}", label_visibility="collapsed") or "All"
    shown = [f for f in mine if pf == "All" or f["pais"] == pf]
    if not shown:
        st.markdown('<p class="hint">No NMIs registered for this group.</p>', unsafe_allow_html=True)
        return
    # his table: section rows, data rows, subtotal rows, total row — in one grid
    C_YTD, C_YTG, C_Y0, C_Y1, C_NOTE = "YTD", "YTG", str(y0), str(y1), "Note %d" % y1
    cols = ["Country", "Sub brand", "Size (L)", "SKU", "Status", C_YTD, C_YTG, C_Y0, C_Y1, C_NOTE]
    recs, kinds, refs = [], [], []
    for tipo in ("NMI", "CAL26"):
        rows = [f for f in shown if f["tipo"] == tipo]
        if not rows:
            continue
        recs.append({c: "" for c in cols} | {"Country": SEC_TITLES[tipo]}); kinds.append("sec"); refs.append(None)
        for f in rows:
            recs.append({"Country": f["pais"], "Sub brand": f["nombre"], "Size (L)": "" if f["tamano"] is None else f"{f['tamano']:g}",
                         "SKU": (f["sku"] or "(no SKU)") + (" +" + ", ".join(f["alias"]) if f.get("alias") else ""),
                         "Status": ("Pending · %s" % f["motivo"]) if f["estado"] == "pendiente" else "In forecast",
                         C_YTD: fmt(f["ytd"]) or "0", C_YTG: fmt(f["ytg"]) or "0", C_Y0: fmt(f["y1"]) or "0", C_Y1: fmt(f["y2"]) or "0", C_NOTE: f["nota2027"]})
            kinds.append("pend" if f["estado"] == "pendiente" else "row"); refs.append(f)
        t = {k: sum(f[k] for f in rows) for k in ("ytd", "ytg", "y1", "y2")}
        recs.append({c: "" for c in cols} | {"Country": "Subtotal %s" % ("NMIs" if tipo == "NMI" else "CAL26"), C_YTD: fmt(t["ytd"]) or "0",
                                              C_YTG: fmt(t["ytg"]) or "0", C_Y0: fmt(t["y1"]) or "0", C_Y1: fmt(t["y2"]) or "0"})
        kinds.append("sub"); refs.append(None)
    T = N.totales(filas, g)
    recs.append({c: "" for c in cols} | {"Country": "TOTAL %s (all countries)" % G["titulo"], C_YTD: fmt(T["ytd"]) or "0", C_YTG: fmt(T["ytg"]) or "0",
                                          C_Y0: fmt(T["y1"]) or "0", C_Y1: fmt(T["y2"]) or "0"})
    kinds.append("tot"); refs.append(None)
    df = pd.DataFrame(recs, columns=cols)

    def row_style(row):
        k = kinds[row.name]
        if k == "sec":
            return [f"background-color: {T900}; color: #ffffff; font-weight: 700"] * len(row)
        if k == "sub":
            return [f"background-color: {T50}; color: {T900}; font-weight: 700"] * len(row)
        if k == "tot":
            return [f"background-color: {T700}; color: #ffffff; font-weight: 700"] * len(row)
        out = []
        for c in row.index:
            if c == "Status":
                out.append(f"background-color: {YEL_L}; color: #5b4300" if k == "pend" else "background-color: #dff3e7; color: {OK}".replace("{OK}", "#1b7a43"))
            elif k == "pend" and c in ("Sub brand", "SKU"):
                out.append(f"color: {T900}; font-style: italic")
            elif c in (C_Y0, C_Y1):
                out.append("font-weight: 700")
            else:
                out.append("")
        return out

    sty = df.style.apply(row_style, axis=1)
    cfg = {"Country": st.column_config.TextColumn("Country", width="medium"), "Sub brand": st.column_config.TextColumn("Sub brand", width="large"),
           "Size (L)": st.column_config.TextColumn("Size (L)", width="small", alignment="right"), "Status": st.column_config.TextColumn("Status", width="medium"),
           C_YTD: st.column_config.TextColumn(C_YTD, width="small", alignment="right"), C_YTG: st.column_config.TextColumn(C_YTG, width="small", alignment="right"),
           C_Y0: st.column_config.TextColumn(C_Y0, width="small", alignment="right"), C_Y1: st.column_config.TextColumn(C_Y1, width="small", alignment="right"),
           C_NOTE: st.column_config.TextColumn(C_NOTE, width="large")}
    ev = st.dataframe(sty, use_container_width=True, hide_index=True, on_select="rerun", selection_mode="single-row", key=f"nmi_tbl_{g}_{pf}",
                      height=min(620, 38 + 35 * len(df)), column_config=cfg)
    st.markdown('<p class="hint">9L cases. YTD = orders from January to the last closed month · YTG = forecast from the current month to December. '
                'Select an NMI row to see its 24 months (yellow = orders), edit it or remove it.</p>', unsafe_allow_html=True)
    sel = [i for i in ev.selection.rows if i < len(refs) and refs[i] is not None]
    if sel:
        with st.container(key="nmi_detail"):
            _detail(refs[sel[0]], st)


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
    widths = [1.2, 1.2, 1.3, 2.6, 2.8, 1, 1.2]
    hd = st.columns(widths)
    for col, t in zip(hd, ["Group", "Country", "SKU", "Description", "Reason", "Date", ""]):
        col.markdown('<div class="xh">%s</div>' % t, unsafe_allow_html=True)
    for i, e in enumerate(ex):
        cs = st.columns(widths)
        vals = [e["grupo"], e["pais"], '<span class="sku">%s</span>' % h(e["sku"]), e.get("nombre", ""),
                e["motivo"] + (" — " + e["texto"] if e.get("texto") else ""), e.get("fecha", "")]
        for col, v, raw in zip(cs, vals, [False, False, True, False, False, False]):
            col.markdown('<div class="xc">%s</div>' % (v if raw else h(v)), unsafe_allow_html=True)
        if cs[6].button("Back to NMI", key=f"nmi_excl_{i}", use_container_width=True):
            if not _need_author():
                try:
                    N.restore_excluded(_registry(), e["grupo"], e["pais"], e["sku"], _author())
                    st.session_state["nmi_toast_msg"] = "Added back as an NMI."
                    refresh_all(); st.rerun()
                except ValueError as e2:
                    st.error(str(e2))


with st.container(key="nmi_panel"):
    if tab == "avisos":
        alerts_panel()
    elif tab == "excl":
        excluded_panel()
    else:
        group_panel(tab)

st.markdown('<p class="hint" style="margin-top:14px">Closed months come from Order History; the current month onwards from Adj Forecast. '
            'Pending NMIs (not yet in Adj Forecast) use the manual volume and need a reason. The list is shared by everyone who uses this page; '
            'every change carries its author.</p>', unsafe_allow_html=True)
