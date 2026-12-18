"""Order vs Forecast — Enrique's "Complete Dashboard", hosted, with his UI.

Orders already booked for the next five months against the adjusted forecast,
per sub-segment, country (+ customer for EMEA Enterprise), sub-brand/size and
month: flags, a shared action log, the evolution of an item across cycles and
the sub-brand equivalences. The screens follow his landing.html / dashboard.html
(navy + gold VP header, market cards, cycle strip with gold counters, KPI cards,
country leaderboard, square chips, dark tables with status pills). Data from
BigQuery, see ovf_data.py.
"""
import base64
import datetime as dt
import html as _html
import importlib
import os
import re
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ovf_data as D
importlib.reload(D)           # pushes are live, as on the deck page

st.set_page_config(page_title="Order vs Forecast · Complete Dashboard", page_icon="🧾", layout="wide",
                   initial_sidebar_state="collapsed")

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
DIRECTION_LABEL = {"C": "Order → Forecast", "F": "Forecast → Order"}
FLAG_CLS = {"REVISAR": "crit", "SIN_FORECAST": "warn", "SIN_ORDEN": "warn", "SIN_MAPEO": "mute", "OK": "ok",
            "SKU_DISTINTO": "crit", "SKU_OK": "ok", "VACIO": "mute"}
STATUS_CLS = {c: ("ok" if c in D.CLOSING else ("warn" if c in ("revisar", "esperar") else "mute")) for c, _, _ in D.STATUSES}
GOLD, NAVY = "#FFD040", "#003057"
CLS_COLORS = {"crit": ("#ff6b5e", (255, 82, 82, .16)), "warn": ("#ff9f4a", (255, 138, 61, .16)),
              "ok": ("#4fd6a0", (65, 201, 139, .15)), "mute": ("#bdbdbd", (189, 189, 189, .14))}


# ── the dark theme of his screens, for this page only ────────────────────────
# Streamlit's data grid is a canvas painted in the app's (light) theme, so the
# grid is inverted with a CSS filter (invert + hue-rotate 180°: lightness flips,
# hues stay) and the colours fed to it are pre-inverted with _inv() so they come
# out as his pills. Everything else is plain CSS on the page's widgets.
_H180 = ((-0.574, 1.430, 0.144), (0.426, 0.430, 0.144), (0.426, 1.430, -0.856))


def _inv(color) -> str:
    """The colour to paint so that invert(1) hue-rotate(180deg) shows `color`.
    `color` = '#rrggbb' or (r, g, b, alpha) blended over black."""
    if isinstance(color, str):
        r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    else:
        r, g, b, a = color
        r, g, b = r / 255 * a, g / 255 * a, b / 255 * a
    out = [min(1.0, max(0.0, 1 - (m[0] * r + m[1] * g + m[2] * b))) for m in _H180]
    return "#%02x%02x%02x" % tuple(int(round(v * 255)) for v in out)


def _css() -> str:
    gold_inv = _inv(GOLD)
    return f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:ital,wght@0,400;0,500;0,600;0,700;0,800;1,800&family=Roboto:wght@300;400;500;700&family=Roboto+Mono:wght@400;500&display=swap');
:root{{--navy:#003057;--gold:#FFD040;--g900:#121212;--g850:#151515;--g800:#212121;--g700:#424242;--g600:#616161;--g500:#9e9e9e;--g400:#bdbdbd;
  --line:rgba(255,255,255,.10);--line-2:rgba(255,255,255,.22);--hover:rgba(255,255,255,.05);--text2:#e0e0e0;
  --crit:#ff6b5e;--crit-bg:rgba(255,82,82,.16);--warn:#ff9f4a;--warn-bg:rgba(255,138,61,.16);--ok:#4fd6a0;--ok-bg:rgba(65,201,139,.15);
  --mute:#bdbdbd;--mute-bg:rgba(189,189,189,.14);--head:'Figtree','Geogrotesque',Roboto,system-ui,sans-serif;--font:Roboto,system-ui,sans-serif;
  --mono:'Roboto Mono',ui-monospace,Consolas,monospace}}
.stApp{{background:#000;color:var(--text2);font-family:var(--font)}}
.stApp [data-testid="stHeader"]{{background:transparent}}
[data-testid="stSidebar"]{{background:#0b0b0b;border-right:1px solid var(--line)}} [data-testid="stSidebar"] *{{color:var(--text2)}}
.block-container{{padding-top:.6rem;padding-bottom:3rem;max-width:1760px}}
.stApp p,.stApp li,.stApp label,.stApp .stMarkdown,.stApp [data-testid="stText"]{{color:var(--text2)}}
.stApp [data-testid="stWidgetLabel"] p{{font-family:var(--head);font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--g400)}}
.stApp [data-baseweb="select"]>div,.stApp [data-baseweb="base-input"],.stApp [data-baseweb="input"]>div,.stApp .stTextInput input,.stApp .stNumberInput input,
.stApp .stDateInput input,.stApp textarea,.stApp [data-baseweb="textarea"]{{background:var(--g850)!important;border-color:var(--g600)!important;border-radius:0!important;color:#fff!important}}
.stApp [data-baseweb="select"] *,.stApp .stNumberInput button{{color:#fff}} .stApp .stNumberInput button{{background:var(--g800);border-radius:0}}
.stApp [data-baseweb="popover"] *,.stApp [data-baseweb="menu"]{{background:var(--g800);color:#fff}}
.stApp input::placeholder,.stApp textarea::placeholder{{color:var(--g500)!important}}
.stApp .stButton>button,.stApp .stDownloadButton>button,.stApp .stFormSubmitButton>button,.stApp [data-testid="stBaseButton-secondary"]{{border-radius:0;border:1px solid var(--line-2);background:transparent;color:#fff;font-family:var(--head);font-weight:600;min-height:34px}}
.stApp .stButton>button:hover,.stApp .stDownloadButton>button:hover,.stApp .stFormSubmitButton>button:hover{{border-color:#fff;background:var(--hover);color:#fff}}
.stApp .stFormSubmitButton>button *{{color:#fff}}
.stApp .stButton>button[kind="primary"],.stApp .stFormSubmitButton>button[kind="primaryFormSubmit"],.stApp [data-testid="stBaseButton-primary"]{{background:var(--gold)!important;border-color:var(--gold)!important;color:#000!important;font-weight:700;text-transform:uppercase;letter-spacing:.04em;font-size:13px}}
.stApp .stButton>button[kind="primary"]:hover,.stApp .stFormSubmitButton>button[kind="primaryFormSubmit"]:hover,.stApp [data-testid="stBaseButton-primary"]:hover{{background:#ffe07a!important;border-color:#ffe07a!important}}
.stApp .stButton>button[kind="primary"] *,.stApp .stFormSubmitButton>button[kind="primaryFormSubmit"] *,.stApp [data-testid="stBaseButton-primary"] *,.stApp .stDownloadButton>button[kind="primary"] *{{color:#000!important}}
.stApp .stDownloadButton>button[kind="primary"]{{background:var(--gold)!important;border-color:var(--gold)!important;color:#000!important;font-weight:700;text-transform:uppercase;letter-spacing:.04em;font-size:13px}}
.stApp .stButton>button:disabled{{opacity:.4}}
/* tabs (react-aria in Streamlit 1.59): navy band, white underline */
.stApp [data-testid="stTabs"] [role="tablist"]{{background:var(--navy);gap:2px;padding:0 10px;border-bottom:4px solid var(--gold)}}
.stApp [data-testid="stTab"]{{opacity:.82;font-family:var(--head);padding:10px 14px}}
.stApp [data-testid="stTab"] p{{color:#fff!important;font-family:var(--head);font-weight:500;font-size:16px}}
.stApp [data-testid="stTab"][aria-selected="true"]{{opacity:1}} .stApp [data-testid="stTab"][aria-selected="true"] p{{font-weight:700}}
.stApp [data-testid="stTabs"] .react-aria-SelectionIndicator{{background:#fff;height:4px;bottom:0}}
/* pills / segmented control: his square chips, gold when on */
.stApp [data-testid="stButtonGroup"] button{{border-radius:0!important;border:1px solid var(--line-2)!important;background:transparent!important;font-family:var(--head);padding:3px 11px;min-height:28px}}
.stApp [data-testid="stButtonGroup"] button *{{color:#fff!important;font-family:var(--head);font-weight:500;font-size:12.5px}}
.stApp [data-testid="stButtonGroup"] button:hover{{border-color:#fff!important}}
.stApp [data-testid="stButtonGroup"] button[aria-pressed="true"],.stApp [data-testid="stButtonGroup"] button[aria-checked="true"]{{background:var(--gold)!important;border-color:var(--gold)!important}}
.stApp [data-testid="stButtonGroup"] button[aria-pressed="true"] *,.stApp [data-testid="stButtonGroup"] button[aria-checked="true"] *{{color:#000!important;font-weight:700}}
.stApp .stRadio label p,.stApp .stCheckbox label p{{color:var(--text2);font-size:13px}} .stApp input[type=checkbox]{{accent-color:var(--gold)}}
.stApp [data-testid="stDataFrame"]{{filter:invert(1) hue-rotate(180deg);border-top:3px solid {gold_inv}}}
.stApp [data-testid="stExpander"]{{background:var(--g850);border:1px solid var(--line);border-radius:0}} .stApp [data-testid="stExpander"] summary *{{color:#fff}}
.stApp [data-testid="stCaptionContainer"] p{{color:var(--g500)}} .stApp [data-testid="stAlert"]{{border-radius:0}} .stApp hr{{border-color:var(--line)}}
.stApp [data-testid="stStatusWidget"]{{color:var(--g400)}}
/* ── his components ── */
.vp-top{{background:var(--navy);border-bottom:4px solid var(--gold);display:flex;align-items:center;gap:26px;padding:10px 24px;margin:0 0 14px}}
.vp-top img{{height:34px;width:auto}} .vp-top .brand{{display:flex;align-items:center;gap:12px}}
.wordmark{{font-family:var(--head);font-weight:800;font-size:22px;letter-spacing:-.01em;color:#fff;text-transform:uppercase;line-height:1;font-style:italic}}
.wordmark small{{display:block;font-weight:600;font-size:10.5px;letter-spacing:.2em;color:var(--gold);font-style:normal;margin-top:4px}}
.mkt{{display:inline-flex;align-items:center;gap:10px;padding:5px 12px;border:1px solid rgba(255,255,255,.28);color:#fff;font-family:var(--head);font-weight:700;font-size:13px;text-transform:uppercase;letter-spacing:.05em}}
.mkt b{{color:var(--gold);font-weight:800}} .mkt .arrow{{color:var(--gold)}}
.eyebrow{{font-family:var(--head);font-size:11px;font-weight:700;letter-spacing:.2em;text-transform:uppercase;color:var(--gold)}}
.vp-h1{{margin:6px 0 8px;font-family:var(--head);font-weight:800;font-size:40px;color:#fff;line-height:1.05;text-transform:uppercase}}
.lede{{max-width:720px;color:var(--g400);font-size:15px;margin:0 0 20px}}
.card{{position:relative;display:flex;flex-direction:column;gap:10px;background:var(--g850);border:1px solid var(--line);border-top:4px solid var(--gold);padding:22px 22px 20px;min-height:230px}}
.card .h2{{display:block;margin:0;font-family:var(--head);font-weight:800;font-size:30px;line-height:1.05;text-transform:uppercase;color:#fff}}
.card .desc{{color:var(--g400);font-size:13px}} .card .go{{position:absolute;right:18px;top:18px;font-family:var(--head);font-weight:800;font-size:22px;color:var(--gold)}}
.chips{{display:flex;flex-wrap:wrap;gap:6px}}
.chip{{display:inline-flex;padding:2px 10px;border:1px solid var(--line-2);font-family:var(--head);font-weight:600;font-size:11.5px;color:#fff;text-transform:uppercase;letter-spacing:.04em}}
.chip.gold{{background:var(--gold);border-color:var(--gold);color:#000;font-weight:700}}
.stats{{margin-top:auto;display:flex;gap:22px;padding-top:14px;border-top:1px solid var(--line)}}
.stats .v{{font-family:var(--head);font-weight:800;font-size:26px;color:var(--gold);line-height:1}}
.stats .l{{font-family:var(--head);font-size:10px;font-weight:600;letter-spacing:.14em;color:var(--g500);text-transform:uppercase;margin-top:3px}}
.strip{{background:var(--g850);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:30px;padding:12px 24px;flex-wrap:wrap;margin:8px 0 14px}}
.strip .d{{font-family:var(--head);font-weight:700;font-size:13px;color:var(--g400);text-transform:uppercase;letter-spacing:.04em}}
.strip .t{{font-family:var(--head);font-weight:800;font-size:22px;color:#fff;text-transform:uppercase;line-height:1.1}} .strip .s{{font-size:12.5px;color:var(--g400)}}
.cd{{display:flex;gap:16px;margin-left:auto}} .cd>div{{text-align:center;position:relative;padding:0 4px}}
.cd>div+div::before{{content:'';position:absolute;left:-9px;top:4px;bottom:4px;width:1px;background:var(--g600)}}
.cd .v{{font-family:var(--head);font-weight:800;font-size:26px;color:var(--gold);line-height:1}}
.cd .l{{font-family:var(--head);font-size:10px;font-weight:600;letter-spacing:.14em;color:var(--g500);text-transform:uppercase;margin-top:3px}}
.catbar{{background:var(--g850);border-bottom:1px solid var(--line);padding:6px 24px 2px;margin-top:-10px}}
.catbar .cl{{font-family:var(--head);font-weight:700;font-size:12px;color:var(--g400);text-transform:uppercase;letter-spacing:.06em}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:18px}}
.kcard{{background:var(--g850);border:1px solid var(--line);padding:18px 20px}}
.kcard .h3{{display:block;margin:0 0 14px;font-family:var(--head);font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.14em;color:var(--g400);padding-left:10px;border-left:4px solid var(--gold);line-height:1.1}}
.kcard .v{{font-family:var(--head);font-size:42px;font-weight:800;letter-spacing:-.02em;color:#fff;line-height:1}} .kcard .l{{font-size:12.5px;color:var(--g400);margin-top:6px}}
.kcard.hero{{background:var(--navy);border:none;border-bottom:4px solid var(--gold)}} .kcard.hero .h3{{color:#cfe0f0}} .kcard.hero .v{{color:var(--gold)}} .kcard.hero .l{{color:#cfe0f0}}
.pcard{{background:var(--g850);border:1px solid var(--line);padding:18px 20px;height:100%}}
.pcard .h3{{display:block;margin:0 0 14px;font-family:var(--head);font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.14em;color:var(--g400);padding-left:10px;border-left:4px solid var(--gold);line-height:1.1}}
.bar-row{{display:grid;grid-template-columns:34px 150px 1fr 44px;gap:10px;align-items:center;font-size:13.5px;padding:7px 0;border-bottom:1px solid var(--line)}}
.bar-row .rk{{font-family:var(--head);font-weight:800;font-size:20px;color:var(--gold);text-align:center}}
.bar-row .name{{font-family:var(--head);font-weight:600;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.bar{{display:flex;gap:2px;height:20px}} .seg{{height:100%;min-width:3px;font-family:var(--head);font-weight:700;font-size:11px;color:#000;display:flex;align-items:center;justify-content:center;overflow:hidden}}
.seg.crit{{background:#ff6b5e}} .seg.warn{{background:#ff9f4a}} .seg.mute{{background:#9e9e9e}} .seg.ok{{background:#4fd6a0}}
.bar-row .tot{{font-family:var(--head);font-weight:700;color:var(--g400);text-align:right}}
.legend{{display:flex;gap:16px;flex-wrap:wrap;margin-top:14px;font-size:12.5px;color:var(--text2)}} .legend i{{display:inline-block;width:10px;height:10px;margin-right:6px;vertical-align:-1px}}
table.vp{{width:100%;border-collapse:separate;border-spacing:0;font-size:13.5px}}
table.vp th{{background:#1b1b1b;font-family:var(--head);font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#fff;padding:10px 10px;text-align:left;border-bottom:1px solid var(--line-2);white-space:nowrap}}
table.vp td{{padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top;color:var(--text2)}} table.vp tr:hover td{{background:var(--hover)}}
td.num,th.num{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}} td.num{{font-weight:500;color:#fff}} td.mono{{font-family:var(--mono);font-size:12.5px}}
.sub{{display:block;font-size:11.5px;color:var(--g500);font-family:var(--mono);max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.strong{{color:#fff;font-family:var(--head);font-weight:600;font-size:14.5px}} .empty{{padding:28px;text-align:center;color:var(--g500)}}
.twrap{{background:#000;border:1px solid var(--line);border-top:3px solid var(--gold);overflow:auto;max-height:560px}}
.pill{{display:inline-flex;align-items:center;padding:2px 9px;font-family:var(--head);font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;white-space:nowrap;border-left:3px solid currentColor}}
.pill.crit{{background:var(--crit-bg);color:var(--crit)}} .pill.warn{{background:var(--warn-bg);color:var(--warn)}} .pill.ok{{background:var(--ok-bg);color:var(--ok)}} .pill.mute{{background:var(--mute-bg);color:var(--mute)}}
.hint{{font-size:12.5px;color:var(--g500)}} .flabel{{font-family:var(--head);font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.16em;color:var(--g500)}}
.note{{border-left:3px solid var(--gold);background:rgba(255,208,64,.07);padding:6px 10px;margin:4px 0 2px;color:#fff;font-size:13px;white-space:pre-wrap}} .note.imp{{background:rgba(255,208,64,.16);border-left-width:5px}}
.st-key-ovf_bulk_c,.st-key-ovf_bulk_f,.st-key-ovf_edit,.st-key-ovf_mapform,.st-key-ovf_aera_login{{background:var(--navy);border-top:3px solid var(--gold);padding:12px 16px 6px;margin-top:10px}}
.st-key-ovf_bulk_c [data-testid="stWidgetLabel"] p,.st-key-ovf_bulk_f [data-testid="stWidgetLabel"] p,.st-key-ovf_edit [data-testid="stWidgetLabel"] p,.st-key-ovf_aera_login [data-testid="stWidgetLabel"] p{{color:#cfe0f0}}
.bulkn{{font-family:var(--head);font-weight:700;font-size:15px;color:#fff;margin:0 0 6px}}
.evh{{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;margin:0 0 8px}} .evh .h2{{display:block;margin:0;font-family:var(--head);font-weight:800;font-size:20px;text-transform:uppercase;color:#fff}} .evh .sub{{display:inline;max-width:none}}
.evm{{overflow:auto;border-top:3px solid var(--gold);background:var(--g850);max-height:520px}}
.evm table{{border-collapse:separate;border-spacing:0;font-size:12px;min-width:100%}}
.evm th{{position:sticky;top:0;background:var(--g900);font-family:var(--head);font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--g400);padding:6px 8px;text-align:center;white-space:nowrap;border-bottom:1px solid var(--line)}}
.evm th.l,.evm td.l{{text-align:left;position:sticky;left:0;background:var(--g900);white-space:nowrap}}
.evm td{{padding:0;border-bottom:1px solid var(--line);border-left:1px solid var(--line);text-align:center;min-width:92px}}
.evm td.l{{padding:6px 10px;border-left:0;font-family:var(--head);font-weight:600;color:#fff}} .evm td.l small{{display:block;font-weight:500;color:var(--g500);font-size:10.5px}}
.evc{{display:block;padding:5px 6px;line-height:1.25;position:relative;color:var(--text2)}} .evc b{{font-family:var(--head);color:#fff;font-size:12.5px}}
.evc.crit{{background:var(--crit-bg)}} .evc.warn{{background:var(--warn-bg)}} .evc.ok{{background:var(--ok-bg)}} .evc.mute{{background:var(--mute-bg)}}
.evc .dot{{position:absolute;top:3px;right:4px;width:8px;height:8px;background:var(--gold);border-radius:50%}} .evc .dot.n{{background:#fff}}
.evleg{{display:flex;gap:14px;flex-wrap:wrap;font-size:11.5px;color:var(--g400);margin:6px 0 10px}} .evleg i{{display:inline-block;width:10px;height:10px;margin-right:5px;vertical-align:-1px}}
.vp-footer{{margin:30px 0 0;display:flex;align-items:center;gap:8px;font-family:var(--head);font-weight:600;font-size:12px;color:var(--g500);letter-spacing:.06em;text-transform:uppercase}}
.vp-footer::before{{content:'';width:8px;height:8px;background:var(--gold)}}
</style>"""


st.markdown(_css(), unsafe_allow_html=True)


def h(s) -> str:
    return _html.escape("" if s is None or (isinstance(s, float) and pd.isna(s)) else str(s))


def fmt_n(v, d: int = 0) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else f"{float(v):,.{d}f}"


def fmt_p(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else f"{float(v) * 100:,.0f}%"


def fmt_d(d) -> str:
    return "" if d is None or pd.isna(d) else f"{pd.to_datetime(d):%d/%m/%Y}"


def fmt_ds(d) -> str:
    return "" if d is None or pd.isna(d) else f"{pd.to_datetime(d):%d/%m}"


def pill(label: str, cls: str) -> str:
    return f'<span class="pill {cls}">{h(label)}</span>' if label else ""


def flag_pill(code: str) -> str:
    return pill(D.FLAG_LABEL.get(code, code), FLAG_CLS.get(code, "mute")) if code and code != "VACIO" else ""


def st_pill(code: str) -> str:
    return pill(D.STATUS_LABEL.get(code, code), STATUS_CLS.get(code, "mute"))


@st.cache_data(show_spinner=False)
def _logo() -> str:
    p = os.path.join(ASSETS, "vp-logo-white.png")
    return base64.b64encode(open(p, "rb").read()).decode() if os.path.exists(p) else ""


def header(mk: dict | None):
    logo = f'<img src="data:image/png;base64,{_logo()}" alt="VP Consulting">' if _logo() else ""
    mkt = f'<span class="mkt"><span class="arrow">←</span> Markets · <b>{h(mk["name"])}</b></span>' if mk else ""
    st.markdown(f'<div class="vp-top"><div class="brand">{logo}<div class="wordmark">Order vs Forecast'
                f'<small>Complete Dashboard · Aera</small></div></div>{mkt}</div>', unsafe_allow_html=True)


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


def _need_author() -> bool:
    if not st.session_state.get("ovf_author"):
        st.warning("Type your name (Author) in the bar at the top first — every action carries its author.")
        return True
    return False


# ── grid helpers (st.dataframe, inverted — see _inv) ─────────────────────────
def _cell_css(cls: str) -> str:
    fg, bg = CLS_COLORS[cls]
    return f"background-color: {_inv(bg)}; color: {_inv(fg)}; font-weight: 700"


def _grid(show: pd.DataFrame, pills: dict, numbers: dict, pct: list = (), key: str = "", select: str = "multi-row",
          height: int | None = None):
    """A dark table with his pills: `pills` = {column: {label: css-class}}; numbers formatted with thousands."""
    sty = show.style
    paint = sty.map if hasattr(sty, "map") else sty.applymap        # pandas < 2.1 on the host
    for col, mapping in pills.items():
        if col in show.columns:
            sty = paint(lambda v, m=mapping: _cell_css(m[v]) if v in m else "", subset=[col])
            paint = sty.map if hasattr(sty, "map") else sty.applymap
    cfg = {c: st.column_config.NumberColumn(c, format="localized") for c in numbers if c in show.columns}
    cfg.update({c: st.column_config.NumberColumn(c, format="%.0f%%") for c in pct if c in show.columns})
    ev = st.dataframe(sty, use_container_width=True, hide_index=True, on_select="rerun", selection_mode=select,
                      height=height or min(600, 38 + 35 * len(show)), key=key, column_config=cfg)
    return list(ev.selection.rows)


FLAG_PILLS_C = {D.FLAG_LABEL[k]: FLAG_CLS[k] for k in ("REVISAR", "SIN_FORECAST", "SIN_MAPEO", "OK")}
FLAG_PILLS_SKU = {D.FLAG_LABEL[k]: FLAG_CLS[k] for k in ("SKU_DISTINTO", "SIN_FORECAST", "SIN_MAPEO", "SKU_OK")}
FLAG_PILLS_F = {D.FLAG_LABEL[k]: FLAG_CLS[k] for k in ("REVISAR", "SIN_ORDEN", "SIN_MAPEO", "OK")}
STATUS_PILLS = {D.STATUS_LABEL[c]: STATUS_CLS[c] for c in STATUS_CLS}


# ── market chooser (his landing.html) ────────────────────────────────────────
if "ovf_market_code" not in st.session_state:
    st.session_state["ovf_market_code"] = None
if st.session_state["ovf_market_code"] is None:
    header(None)
    st.markdown('<div class="eyebrow">Step 1 · Choose a market</div><div class="vp-h1">Which market do you want to work on?</div>'
                '<p class="lede">Each market has its own cycles, flags and action log. The SubBrand equivalences (mapping) are '
                'shared by all of them.</p>', unsafe_allow_html=True)
    cols = st.columns(len(D.MARKETS))
    for col, mk in zip(cols, D.MARKETS):
        cyc = _cycles(mk["code"])
        acts = _acts(mk["code"])
        n_act = int((acts["voided"] == 0).sum()) if len(acts) else 0
        last = fmt_ds(cyc.iloc[0]["cycle_date"]) if len(cyc) else "—"
        chips = "".join(f'<span class="chip">{h(D.subseg_label(s))}</span>' for s in mk["subsegments"])
        chips += '<span class="chip gold">+ customer</span>' if mk["customer"] else ""
        with col:
            st.markdown(f'<div class="card"><span class="go">→</span><div class="h2">{h(mk["name"])}</div><div class="desc">{h(mk["desc"])}</div>'
                        f'<div class="chips">{chips}</div><div class="stats"><div><div class="v">{len(cyc)}</div><div class="l">Cycles</div></div>'
                        f'<div><div class="v">{last}</div><div class="l">Last day</div></div><div><div class="v">{n_act}</div><div class="l">Actions</div></div></div></div>',
                        unsafe_allow_html=True)
            if st.button(f"Open {mk['name']} →", key=f"ovf_open_{mk['code']}", type="primary", use_container_width=True):
                st.session_state["ovf_market_code"] = mk["code"]
                st.rerun()
    st.markdown('<p class="hint" style="margin-top:24px">Tip: inside a market, the «← Markets» button at the top-left brings you back here. '
                'Cycles come from the nightly pipeline (or an Aera pull); the action log is shared by everyone.</p>'
                '<div class="vp-footer">VP Consulting &amp; Proximo</div>', unsafe_allow_html=True)
    st.stop()

mk = D.market(st.session_state["ovf_market_code"])
header(mk)

# ── top controls (his header row) ────────────────────────────────────────────
cycles = _cycles(mk["code"])
c0, c1, c2, c3, c4, c5 = st.columns([0.9, 1.6, 0.8, 1.3, 1.2, 1.1])
with c0:
    st.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
    if st.button("← Markets", key="ovf_back"):
        st.session_state["ovf_market_code"] = None
        st.rerun()
with c1:
    if len(cycles):
        labels = [f"{pd.to_datetime(d):%b %Y} · day {fmt_ds(d)} · {s}" for d, s in zip(cycles["cycle_date"], cycles["source"])]
        want = st.session_state.pop("ovf_select_cycle", None)
        idx = next((i for i, c in enumerate(cycles["cycle_id"]) if str(c) == str(want)), 0) if want else 0
        # the key carries the newest cycle id: when a pull adds a cycle the widget is rebuilt, so the
        # dropdown shows the new label instead of keeping the old one (Streamlit keeps a keyed widget's state)
        pick = st.selectbox("Cycle", range(len(labels)), index=idx, format_func=lambda i: labels[i],
                            key=f"ovf_cycle_{mk['code']}_{cycles['cycle_id'].iloc[0]}")
        cycle = cycles.iloc[pick].to_dict()
    else:
        cycle = None
        st.selectbox("Cycle", ["— no cycle yet —"], disabled=True)
with c2:
    thr_default = float(cycle["threshold"]) if cycle and cycle.get("threshold") else D.DEFAULT_THRESHOLD
    threshold = st.number_input("Threshold %", min_value=0.5, max_value=500.0, value=round(thr_default * 100, 1), step=0.5) / 100.0
with c3:
    author = st.text_input("Author", value=st.session_state.get("ovf_author", ""), placeholder="Your name")
    st.session_state["ovf_author"] = author.strip()
with c4:
    st.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
    user, pwd = _secret("AERA_USERNAME"), _secret("AERA_PASSWORD")
    app_creds = bool(user and pwd)
    if not app_creds:   # no app secret → the person's own Aera login, kept in this browser session only
        user, pwd = st.session_state.get("ovf_aera_user", ""), st.session_state.get("ovf_aera_pwd", "")
    go_flag = st.session_state.pop("ovf_aera_go", False)
    go_aera = st.button("⟳ Update from Aera", type="primary", use_container_width=True,
                        help="Downloads the two Aera reports for this market and creates today's cycle (read only, ~1 min)."
                             + ("" if app_creds else " Asks for your Aera login the first time in a session.")) or go_flag
with c5:
    st.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
    go_snap = st.button("⟳ Snapshot (pipeline)", use_container_width=True,
                        help="Creates today's cycle from the tables the nightly pipeline loads into BigQuery.")

if go_snap:
    with st.spinner("Building the cycle from BigQuery…"):
        months = D.target_months()
        o, f = D.build_cycle_from_bq(mk, months)
        try:
            snap = D._client().get_table(f"{D.GCP_PROJECT}.{D.DATASET}.adjfc_raw").modified.replace(tzinfo=None)
        except Exception:
            snap = None
        cid, created = D.add_cycle(mk, o, f, "pipeline", months, snapshot_at=snap, cycle_date=dt.date.today(), created_by=author or "page")
    _after_write()
    st.session_state["ovf_select_cycle"] = cid
    st.toast("New cycle created." if created else "The tables have not changed since the last cycle — nothing new.")
    st.rerun()
if go_aera and not (user and pwd):      # nothing to log in with yet → ask (panel below)
    st.session_state["ovf_aera_prompt"] = True
    go_aera = False
if go_aera:
    months = D.target_months()
    try:
        with st.status(f"⟳ Aera · {', '.join(months)}", expanded=True) as status:
            o, f = D.fetch_from_aera(mk, months, user, pwd, progress=lambda m: status.write(m))
            cid, created = D.add_cycle(mk, o, f, "aera", months, snapshot_at=dt.datetime.utcnow(), cycle_date=dt.date.today(),
                                       created_by=author or (user if not app_creds else "page"))
            status.update(label="Done", state="complete")
        _after_write()
        st.session_state["ovf_select_cycle"] = cid
        st.toast("New cycle created from Aera." if created else "Aera has not changed since the last cycle.")
        st.rerun()
    except D.AeraError as e:
        if app_creds:
            st.error(f"Aera download failed: {e}")
        else:                               # a personal login that Aera refused → ask again
            st.session_state.pop("ovf_aera_pwd", None)
            st.session_state["ovf_aera_prompt"] = True
            st.session_state["ovf_aera_err"] = str(e)
    except Exception as e:
        st.error(f"Aera download failed: {e}")
if st.session_state.get("ovf_aera_prompt"):
    with st.container(key="ovf_aera_login"):
        st.markdown('<p class="bulkn">Aera login</p><div class="hint">Your own Aera user. It is kept in this browser session '
                    'only and never stored; the pull is read only.</div>', unsafe_allow_html=True)
        err = st.session_state.pop("ovf_aera_err", "")
        if err:
            st.error(err)
        with st.form("ovf_aera_form", border=False):
            l1, l2, l3, l4 = st.columns([1.6, 1.6, 1.1, 0.8])
            u_in = l1.text_input("Aera user", value=st.session_state.get("ovf_aera_user", ""), placeholder="name@company.com")
            p_in = l2.text_input("Aera password", type="password")
            l3.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
            ok = l3.form_submit_button("Log in & update", type="primary", use_container_width=True)
            l4.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
            cancel = l4.form_submit_button("Cancel", use_container_width=True)
        if cancel:
            st.session_state["ovf_aera_prompt"] = False
            st.rerun()
        if ok:
            if not (u_in.strip() and p_in):
                st.warning("Both the user and the password are needed.")
            else:
                st.session_state["ovf_aera_user"], st.session_state["ovf_aera_pwd"] = u_in.strip(), p_in
                st.session_state["ovf_aera_prompt"] = False
                st.session_state["ovf_aera_go"] = True
                st.rerun()

if cycle is None:
    st.markdown(f'<div class="pcard empty">No cycle has been loaded for {h(mk["name"])} yet.<br><br>Use «Snapshot (pipeline)» or '
                f'«Update from Aera» above.</div>', unsafe_allow_html=True)
    st.stop()

# ── sub-segment / category chip bars (his catbars) ──────────────────────────
subsegs = None
if len(mk["subsegments"]) > 1:
    st.markdown('<div class="catbar"><span class="cl">Sub-segment</span></div>', unsafe_allow_html=True)
    chosen = st.pills("Sub-segment", mk["subsegments"], selection_mode="multi", default=None, format_func=D.subseg_label,
                      key=f"ovf_ss_{mk['code']}", label_visibility="collapsed")
    subsegs = chosen or None

with st.spinner("Matching orders and forecast…"):
    orders, forecast = _rows(str(cycle["cycle_id"]))
    acts = _acts(mk["code"])
    man = _manual_pairs()
    pairs = [(o, f) for o, f in zip(man["order_subbrand"], man["forecast_subbrand"])] + [(o, f) for o, f, _ in D.seed_pairs()]
    mp = D.MappingIndex(pairs, _mat_map(), forecast)
    view = D.build_view(mk, cycle, orders, forecast, acts, mp, threshold, subsegs=subsegs)
comp_all, fvo_all, k = view["comparison"], view["fvo"], view["kpis"]

cat_rows = view["cat_summary"].to_dict("records") if len(view["cat_summary"]) else []
cat_codes = [c for c in D.CAT_ORDER + sorted({*(comp_all["cat"] if len(comp_all) else []), *(fvo_all["cat"] if len(fvo_all) else [])} - set(D.CAT_ORDER))
             if (len(comp_all) and (comp_all["cat"] == c).any()) or (len(fvo_all) and (fvo_all["cat"] == c).any())]
pend_by_cat = {r["Category"]: r["Pending"] for r in cat_rows}
st.markdown('<div class="catbar"><span class="cl">Category</span></div>', unsafe_allow_html=True)
cats = st.pills("Category", cat_codes, selection_mode="multi", default=None, key=f"ovf_cat_{mk['code']}", label_visibility="collapsed",
                format_func=lambda c: f"{D.cat_label(c)}  {pend_by_cat.get(D.cat_label(c), 0)}")
comp = comp_all[comp_all["cat"].isin(cats)] if (cats and len(comp_all)) else comp_all
fvo = fvo_all[fvo_all["cat"].isin(cats)] if (cats and len(fvo_all)) else fvo_all

# ── the strip ────────────────────────────────────────────────────────────────
snap_txt = (f"Aera snapshot {pd.to_datetime(cycle['snapshot_at']):%Y-%m-%d %H:%M} UTC" if pd.notna(cycle.get("snapshot_at")) else "")
scope_txt = (" + ".join(D.subseg_label(s) for s in mk["subsegments"]) + " · " if len(mk["subsegments"]) > 1 else "") + \
            ("country + customer level · " if mk["customer"] else "") + f"threshold {threshold:.0%}"
st.markdown(f'''<div class="strip"><div><div class="d">{h(scope_txt)}</div>
<div class="t">{h(mk["name"])} · {pd.to_datetime(cycle["cycle_date"]):%B %Y} cycle</div>
<div class="s">Day {fmt_d(cycle["cycle_date"])} · {h(snap_txt)} · {h(cycle["source"])} · months {h(cycle["months"])}</div></div>
<div class="cd"><div><div class="v">{k["c_pending"]}</div><div class="l">Pending</div></div><div><div class="v">{k["c_revisar"]}</div><div class="l">Review</div></div>
<div><div class="v">{k["c_sin_forecast"]}</div><div class="l">No forecast</div></div><div><div class="v">{k["c_sin_mapeo"]}</div><div class="l">Unmapped</div></div>
<div><div class="v">{k["f_sin_orden"]}</div><div class="l">Fc no order</div></div></div></div>''', unsafe_allow_html=True)

# stable labels: Streamlit keeps the selected tab across reruns only while the labels do not change
tab_sum, tab_c, tab_f, tab_log, tab_evo, tab_map = st.tabs(
    ["Summary", "Orders → Forecast", "Forecast → Orders", "Action log", "Evolution", "Mapping"])


# ── shared pieces of the two review tabs ─────────────────────────────────────
def _cust_txt(r) -> str:
    c, n = r.get("customer", ""), r.get("customer_name", "")
    return f"{c}{' · ' if c and n else ''}{n}" if (c or n) else ""


def _last_text(r) -> str:
    if not r.get("last_status"):
        return "—"
    s = f"{r['last_status']} · {fmt_ds(r.get('last_date'))}"
    if r.get("last_cycle") is not None and str(r.get("last_cycle")) != str(pd.to_datetime(cycle["cycle_date"]).date()):
        s += f" · cycle {fmt_ds(r.get('last_cycle'))}"
    if r.get("last_author"):
        s += f" · {r['last_author']}"
    if r.get("last_important"):
        s = "★ " + s
    if r.get("last_comment"):
        s += f" — {r['last_comment']}"
    if r.get("verif") == "persists":
        s += "  [Still flagged]"
    elif r.get("verif") == "verified":
        s += "  [Verified]"
    return s


def _filters(df: pd.DataFrame, direction: str, key: str) -> pd.DataFrame:
    """His filter rows: search · scope · status · flag chips · month chips · country chips."""
    f1, f2, f3 = st.columns([2, 2.2, 1.4])
    q = f1.text_input("Search", placeholder=f"Search country{', customer' if mk['customer'] else ''}, subbrand, SKU, comment…",
                      key=f"{key}_q", label_visibility="collapsed")
    scope = f2.segmented_control("Scope", ["Pending", "Flagged", "All", "With action this cycle"], default="Pending",
                                 key=f"{key}_scope", label_visibility="collapsed") or "Pending"
    st_opts = ["", "_none", "_persists"] + [c for c, _, _ in D.STATUSES]
    st_lbl = {"": "Any status", "_none": "No action logged", "_persists": "Persist after «Done»", **D.STATUS_LABEL}
    status = f3.selectbox("Status", st_opts, format_func=lambda c: st_lbl[c], key=f"{key}_status", label_visibility="collapsed")
    if not len(df):
        return df
    flags = ["REVISAR", "SIN_FORECAST", "SIN_MAPEO", "OK"] if direction == "C" else ["SIN_ORDEN", "REVISAR", "SIN_MAPEO", "OK"]
    cnt = df["flag"].value_counts().to_dict()
    r1, r2 = st.columns([1.6, 2.4])
    with r1:
        st.markdown('<span class="flabel">Flag</span>', unsafe_allow_html=True)
        sel_flags = st.pills("Flag", flags, selection_mode="multi", format_func=lambda f: f"{D.FLAG_LABEL[f]}  {cnt.get(f, 0)}",
                             key=f"{key}_flags", label_visibility="collapsed")
    with r2:
        st.markdown('<span class="flabel">Month</span>', unsafe_allow_html=True)
        months = sorted(set(df["month"]), key=D.month_sort)
        sel_months = st.pills("Month", months, selection_mode="multi", key=f"{key}_months", label_visibility="collapsed")
    st.markdown('<span class="flabel">Country</span>', unsafe_allow_html=True)
    countries = sorted(set(df["country"]))
    sel_c = st.pills("Country", countries, selection_mode="multi", key=f"{key}_countries", label_visibility="collapsed")
    out = df
    if scope == "Pending":
        out = out[out["pending"]]
    elif scope == "Flagged":
        out = out[out["flag"] != "OK"]
    elif scope == "With action this cycle":
        out = out[out["acted_month"]]
    if status == "_none":
        out = out[out["n_actions"] == 0]
    elif status == "_persists":
        out = out[out["verif"] == "persists"]
    elif status:
        out = out[out["last_status"] == D.STATUS_LABEL[status]]
    if sel_flags:
        out = out[out["flag"].isin(sel_flags)]
    if sel_months:
        out = out[out["month"].isin(sel_months)]
    if sel_c:
        out = out[out["country"].isin(sel_c)]
    if q.strip():
        hay = (out["country"].astype(str) + " " + out["customer"].astype(str) + " " + out["customer_name"].astype(str) + " "
               + out["subbrand"].astype(str) + " " + out.get("fc_subbrand", pd.Series("", index=out.index)).fillna("").astype(str)
               + " " + out.get("sku", pd.Series("", index=out.index)).astype(str) + " " + out["month"].astype(str)
               + " " + out["last_comment"].astype(str)).str.casefold()
        for t in q.casefold().split():
            out = out[hay.str.contains(t, regex=False)]
            hay = hay[out.index]
    return out


def _bulk(direction: str, rows: pd.DataFrame, selected: list[int], key: str):
    """His bulk bar + action dialog, inline: n selected · Mark Done · Log action…"""
    n = len(selected)
    with st.container(key=f"ovf_bulk_{key}"):
        if not n:
            st.markdown('<p class="bulkn" style="color:#cfe0f0;font-weight:500">Tick rows in the table to mark them Done or log an action.</p>',
                        unsafe_allow_html=True)
            return
        items = rows.iloc[selected].to_dict("records")
        lst = "<br>".join(f"{h(r['country'])}{' · ' + h(r['customer_name']) if r.get('customer_name') else ''} · {h(r['subbrand'])}"
                          f"{' ' + h(r['sku']) if r.get('sku') else ''} · {h(r['month'])}" for r in items[:6])
        if n > 6:
            lst += f"<br>… and {n - 6} more"
        st.markdown(f'<p class="bulkn">{n} selected</p><div style="border-left:3px solid var(--gold);padding:6px 12px;font-family:var(--mono);'
                    f'font-size:12.5px;color:#fff;background:rgba(0,0,0,.25);margin-bottom:8px">{lst}</div>', unsafe_allow_html=True)
        f1, f2 = st.columns([1.1, 2])
        status = f1.radio("Status", [c for c, _, _ in D.STATUSES], format_func=lambda c: D.STATUS_LABEL[c], key=f"{key}_status")
        with f2:
            comment = st.text_area("Comment (optional)", placeholder="What was done, why, what is missing…", key=f"{key}_comment", height=90)
            d1, d2 = st.columns([1, 1])
            when = d1.date_input("Date the action was taken", value=dt.date.today(), key=f"{key}_date")
            important = d2.checkbox("★ Mark as important note", key=f"{key}_imp")
            b1, b2, _ = st.columns([1, 1, 2])
            go_done = b1.button("Mark Done", key=f"{key}_done", type="primary", use_container_width=True)
            go_log = b2.button("Log action", key=f"{key}_log", use_container_width=True)
        if go_done or go_log:
            if _need_author():
                return
            D.add_actions(mk["code"], items, direction, "hecho" if go_done else status, comment, when, important,
                          st.session_state["ovf_author"], str(cycle["cycle_id"]), pd.to_datetime(cycle["cycle_date"]).date())
            _after_write()
            st.toast(f"Action saved on {n} row{'s' if n != 1 else ''}.")
            st.rerun()


# ── Summary (his renderResumen) ──────────────────────────────────────────────
with tab_sum:
    thr_txt = f"{threshold:.0%}"
    st.markdown(f'''<div class="kpis">
<div class="kcard hero"><div class="h3">Pending orders</div><div class="v">{k["c_pending"]}</div><div class="l">of {k["orders"]} orders in the cycle</div></div>
<div class="kcard"><div class="h3">Review</div><div class="v">{k["c_revisar"]}</div><div class="l">|dif| &gt; {thr_txt}</div></div>
<div class="kcard"><div class="h3">No forecast</div><div class="v">{k["c_sin_forecast"]}</div><div class="l">forecast = 0</div></div>
<div class="kcard"><div class="h3">Unmapped</div><div class="v">{k["c_sin_mapeo"]}</div><div class="l">equivalence missing</div></div>
<div class="kcard"><div class="h3">Different SKU</div><div class="v">{k["c_sku_distinto"]}</div><div class="l">SKU without forecast</div></div>
<div class="kcard"><div class="h3">Forecast without order</div><div class="v">{k["f_sin_orden"]}</div><div class="l">{k["f_pending"]} pending in total (incl. review and unmapped)</div></div>
<div class="kcard"><div class="h3">Actions this cycle (month)</div><div class="v">{k["actions_cycle"]}</div><div class="l">{k["verified"]} verified · {k["persists"]} persist</div></div>
</div>''', unsafe_allow_html=True)
    g1, g2 = st.columns([1.25, 1])
    with g1:
        multi = len(mk["subsegments"]) > 1
        by = {}
        for r in (comp.to_dict("records") if len(comp) else []):
            key_ = (D.subseg_label(r["subsegment"]) + " · " + r["country"]) if multi else r["country"]
            d = by.setdefault(key_, {"REVISAR": 0, "SIN_FORECAST": 0, "SIN_MAPEO": 0, "OK": 0})
            d[r["flag"]] = d.get(r["flag"], 0) + 1
        order = sorted(by, key=lambda c: (-(by[c]["REVISAR"] + by[c]["SIN_FORECAST"] + by[c]["SIN_MAPEO"]), c))
        mx = max([sum(by[c].values()) for c in order] or [1])
        rows_html = ""
        for i, c in enumerate(order, 1):
            o = by[c]
            t = sum(o.values())
            segs = "".join(f'<div class="seg {cls}" style="flex:{o[f]} 0 0" title="{lab}: {o[f]}">{o[f]}</div>'
                           for f, cls, lab in (("REVISAR", "crit", "Review"), ("SIN_FORECAST", "warn", "No forecast"),
                                               ("SIN_MAPEO", "mute", "Unmapped"), ("OK", "ok", "OK")) if o[f])
            rows_html += (f'<div class="bar-row"><div class="rk">{i}</div><div class="name" title="{h(c)}">{h(c)}</div>'
                          f'<div class="bar" style="width:{t / mx * 100:.1f}%">{segs}</div><div class="tot">{t}</div></div>')
        st.markdown(f'<div class="pcard"><div class="h3">Orders by {"sub-segment, country" if multi else "country"} and flag</div>'
                    f'{rows_html or "<div class=empty>No order rows.</div>"}'
                    '<div class="legend"><span><i style="background:#ff6b5e"></i>Review</span><span><i style="background:#ff9f4a"></i>No forecast</span>'
                    '<span><i style="background:#9e9e9e"></i>Unmapped</span><span><i style="background:#4fd6a0"></i>OK</span></div></div>',
                    unsafe_allow_html=True)
    with g2:
        pers = pd.concat([x[x["verif"] == "persists"] for x in (comp, fvo) if len(x)], ignore_index=True) if (len(comp) or len(fvo)) else pd.DataFrame()
        trs = ""
        for r in (pers.head(8).to_dict("records") if len(pers) else []):
            ct = _cust_txt(r)
            trs += (f'<tr><td>{h(r["country"])}{"<span class=sub>" + h(ct) + "</span>" if ct else ""}</td>'
                    f'<td class="strong">{h(r["subbrand"])}<span class="sub">{h(r.get("sku", ""))} · {h(r["month"])}</span></td>'
                    f'<td>{st_pill(next((c for c, l, _ in D.STATUSES if l == r["last_status"]), "otro"))}<span class="sub">{fmt_d(r.get("last_date"))}</span></td>'
                    f'<td>{flag_pill(r["flag"])}</td></tr>')
        if not trs:
            trs = '<tr><td colspan="4" class="empty" style="padding:18px">Nothing to watch: no action from previous cycles still has a flag.</td></tr>'
        st.markdown('<div class="pcard"><div class="h3">Follow-up across cycles</div><p class="hint" style="margin-top:0">«Done» actions (or NMI / phasing / '
                    'removed) from previous cycles whose flag is <b>still open</b> in this cycle.</p>'
                    f'<table class="vp"><tbody>{trs}</tbody></table></div>', unsafe_allow_html=True)

# ── Orders → Forecast ────────────────────────────────────────────────────────
with tab_c:
    dfc = _filters(comp, "C", "ovf_c")
    st.markdown(f'<div class="hint" style="margin:2px 0 8px">{len(dfc)} of {len(comp)} rows</div>', unsafe_allow_html=True)
    if not len(dfc):
        st.markdown('<div class="pcard empty">Nothing to show with these filters.</div>', unsafe_allow_html=True)
    else:
        dfc = dfc.reset_index(drop=True)
        show = pd.DataFrame({
            **({"Sub-segment": dfc["subsegment"].map(D.subseg_label)} if len(mk["subsegments"]) > 1 else {}),
            "Country": dfc["country"],
            **({"Customer": [_cust_txt(r) or "—" for r in dfc.to_dict("records")]} if mk["customer"] else {}),
            "SubBrand (order)": dfc["subbrand"], "→ Forecast SubBrand": dfc["fc_subbrand"].fillna("no equivalence"),
            "SKU": dfc["sku"], "fc SKUs": dfc["fc_skus"].replace("", "—"), "Month": dfc["month"],
            "Orders 9LC": dfc["order_qty"].round(0), "Forecast": dfc["fc_qty"].round(0), "Diff": dfc["diff"].round(0),
            "Diff %": dfc["diff_pct"].map(fmt_p),
            "Flag": dfc["flag_label"], "SKU flag": dfc["flag_sku_label"],
            "Last action": [_last_text(r) for r in dfc.to_dict("records")],
        })
        sel = _grid(show, {"Flag": FLAG_PILLS_C, "SKU flag": FLAG_PILLS_SKU},
                    {"Orders 9LC": 0, "Forecast": 0, "Diff": 0}, ["Diff %"], key=f"ovf_tbl_c_{cycle['cycle_id']}")
        _bulk("C", dfc, sel, "c")

# ── Forecast → Orders ────────────────────────────────────────────────────────
with tab_f:
    base_f = fvo[fvo["flag"] != "VACIO"] if len(fvo) else fvo
    dff = _filters(base_f, "F", "ovf_f")
    hidden = int((fvo["flag"] == "VACIO").sum()) if len(fvo) else 0
    st.markdown(f'<div class="hint" style="margin:2px 0 8px">{len(dff)} of {len(base_f)} rows'
                f'{" · " + str(hidden) + " combinations with forecast = 0 hidden" if hidden else ""}</div>', unsafe_allow_html=True)
    if not len(dff):
        st.markdown('<div class="pcard empty">Nothing to show with these filters.</div>', unsafe_allow_html=True)
    else:
        dff = dff.reset_index(drop=True)
        show = pd.DataFrame({
            **({"Sub-segment": dff["subsegment"].map(D.subseg_label)} if len(mk["subsegments"]) > 1 else {}),
            "Country": dff["country"],
            **({"Customer": [_cust_txt(r) or "—" for r in dff.to_dict("records")]} if mk["customer"] else {}),
            "SubBrand (forecast)": dff["subbrand"], "← Order SubBrand(s)": dff["order_subbrands"].replace("", "no equivalence"),
            "SKUs": dff["fc_skus"].replace("", "—"), "Month": dff["month"],
            "Forecast": dff["fc_qty"].round(0), "Orders 9LC": dff["order_qty"].round(0), "Diff": dff["diff"].round(0),
            "Diff %": dff["diff_pct"].map(fmt_p),
            "Flag": dff["flag_label"], "Last action": [_last_text(r) for r in dff.to_dict("records")],
        })
        sel = _grid(show, {"Flag": FLAG_PILLS_F}, {"Orders 9LC": 0, "Forecast": 0, "Diff": 0}, ["Diff %"],
                    key=f"ovf_tbl_f_{cycle['cycle_id']}")
        _bulk("F", dff, sel, "f")

# ── Action log (his renderRegistro) ──────────────────────────────────────────
with tab_log:
    l1, l2, l3, l4, l5 = st.columns([2.2, 1.2, 1.2, 1.3, 1.3])
    f_q = l1.text_input("Search log", placeholder=f"Search the whole log: country{', customer' if mk['customer'] else ''}, subbrand, SKU, comment, status…",
                        key="ovf_log_q", label_visibility="collapsed")
    f_status = l2.selectbox("Status", [""] + [c for c, _, _ in D.STATUSES], format_func=lambda c: D.STATUS_LABEL.get(c, "Any status"),
                            key="ovf_log_st", label_visibility="collapsed")
    f_country = l3.selectbox("Country", [""] + (sorted(set(acts["country"])) if len(acts) else []), format_func=lambda c: c or "All countries",
                             key="ovf_log_co", label_visibility="collapsed")
    cyc_opts = [""] + [str(c) for c in cycles["cycle_id"]]
    cyc_lbl = {str(c): f"day {fmt_ds(d)} · {s}" for c, d, s in zip(cycles["cycle_id"], cycles["cycle_date"], cycles["source"])}
    f_cycle = l4.selectbox("Cycle", cyc_opts, format_func=lambda c: cyc_lbl.get(c, "All cycles"), key="ovf_log_cy", label_visibility="collapsed")
    f_dir = l5.selectbox("Type", ["", "C", "F"], format_func=lambda d: {"": "Order and Forecast", "C": "Order → Forecast", "F": "Forecast → Order"}[d],
                         key="ovf_log_dir", label_visibility="collapsed")
    m1, m2, m3, m4, m5, m6 = st.columns([1, 1, 1, 1, 1, 1.4])
    f_from = m1.date_input("From", value=None, key="ovf_log_from")
    f_to = m2.date_input("To", value=None, key="ovf_log_to")
    f_void = m3.checkbox("include voided", key="ovf_log_void")
    f_imp = m4.checkbox("★ important only", key="ovf_log_imp")
    f_note = m5.checkbox("with note only", key="ovf_log_note")
    lg = acts.copy()
    if len(lg):
        if not f_void:
            lg = lg[lg["voided"] == 0]
        if f_status:
            lg = lg[lg["status"] == f_status]
        if f_country:
            lg = lg[lg["country"] == f_country]
        if f_cycle:
            lg = lg[lg["cycle_id"] == f_cycle]
        if f_dir:
            lg = lg[lg["direction"] == f_dir]
        if f_from:
            lg = lg[lg["action_date"] >= f_from]
        if f_to:
            lg = lg[lg["action_date"] <= f_to]
        if f_imp:
            lg = lg[lg["important"] == 1]
        if f_note:
            lg = lg[lg["comment"].astype(str).str.strip() != ""]
        if subsegs:
            lg = lg[lg["subsegment"].map(D.cf).isin({D.cf(x) for x in subsegs})]
        if f_q.strip():
            hay = lg.astype(str).agg(" ".join, axis=1).str.casefold()
            for t in f_q.casefold().split():
                lg = lg[hay.str.contains(t, regex=False)]
                hay = hay[lg.index]
    latest = cycles.iloc[0]
    _, latest_f = _rows(str(latest["cycle_id"]))
    exp = D.attach_current_forecast(lg, latest_f, fmt_d(latest["cycle_date"])) if len(lg) else lg
    meta = {"Market": mk["name"], "From": fmt_d(f_from) if f_from else "", "To": fmt_d(f_to) if f_to else "",
            "Status": D.STATUS_LABEL.get(f_status, "any") if f_status else "any", "Exported": f"{dt.datetime.now():%d/%m/%Y %H:%M}",
            "Current forecast from cycle": fmt_d(latest["cycle_date"])}
    m6.download_button("⤓ Export Excel", D.log_xlsx(exp, meta), file_name=f"action_log_{mk['code']}_{dt.date.today():%Y%m%d}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary", use_container_width=True)
    if not len(lg):
        st.markdown('<div class="pcard empty">No results.</div>', unsafe_allow_html=True)
    else:
        lg = lg.sort_values(["action_date", "event_ts"], ascending=False).reset_index(drop=True)
        cnt = lg["status"].value_counts().to_dict()
        st.markdown(f'<div class="hint" style="margin-bottom:8px">{len(lg)} actions · '
                    + " · ".join(f"{h(D.STATUS_LABEL.get(s, s))}: {n}" for s, n in sorted(cnt.items(), key=lambda kv: -kv[1])) + "</div>",
                    unsafe_allow_html=True)
        show = pd.DataFrame({
            "Action date": lg["action_date"].map(fmt_d),
            "Cycle · type": [f"{fmt_ds(d)} · {'Order' if x == 'C' else 'Forecast'}" for d, x in zip(lg["cycle_date"], lg["direction"])],
            **({"Sub-segment": lg["subsegment"].map(D.subseg_label)} if len(mk["subsegments"]) > 1 else {}),
            "Country": lg["country"], **({"Customer": [_cust_txt(r) for r in lg.to_dict("records")]} if mk["customer"] else {}),
            "SubBrand": lg["subbrand"], "SKU · month": [f"{s + ' · ' if s else ''}{m}" for s, m in zip(lg["sku"], lg["month"])],
            "Flag then": lg["flag_at_time"].map(lambda f: D.FLAG_LABEL.get(f, f)),
            "Status": lg["status"].map(lambda s: D.STATUS_LABEL.get(s, s)), "Note": lg["comment"],
            "★": lg["important"].map(lambda v: "★" if v else ""), "Author": lg["author"],
            "Voided": lg["voided"].map(lambda v: "voided" if v else ""),
        })
        sel = _grid(show, {"Flag then": {**FLAG_PILLS_C, **FLAG_PILLS_F}, "Status": STATUS_PILLS}, {}, [], key="ovf_tbl_log", select="single-row",
                    height=min(520, 38 + 35 * len(show)))
        st.markdown('<div class="hint">Select an action to edit it, mark it important, void or restore it.</div>', unsafe_allow_html=True)
        if sel:
            cur = lg.iloc[sel[0]]
            with st.container(key="ovf_edit"):
                st.markdown(f'<p class="bulkn">Edit action — {h(DIRECTION_LABEL.get(cur["direction"], cur["direction"]))} · {h(cur["country"])} · '
                            f'{h(cur["subbrand"])} · {h(cur["month"])} · logged by {h(cur["author"] or "—")}</p>'
                            '<p class="hint" style="color:#cfe0f0">Changes are audited (every edit is a new event).</p>', unsafe_allow_html=True)
                e1, e2 = st.columns([1.1, 2])
                codes = [c for c, _, _ in D.STATUSES]
                n_status = e1.radio("Status", codes, index=codes.index(cur["status"]) if cur["status"] in codes else 0,
                                    format_func=lambda c: D.STATUS_LABEL[c], key="ovf_edit_status")
                with e2:
                    n_comment = st.text_area("Comment", value=cur["comment"], key="ovf_edit_comment", height=90)
                    d1, d2 = st.columns(2)
                    n_date = d1.date_input("Date the action was taken", value=cur["action_date"], key="ovf_edit_date")
                    n_imp = d2.checkbox("★ Mark as important note", value=bool(cur["important"]), key="ovf_edit_imp")
                    b1, b2, b3, _ = st.columns([1, 1, 1, 1.5])
                    if b1.button("Save", type="primary", use_container_width=True):
                        if not _need_author():
                            D.amend_action(cur, {"status": n_status, "comment": n_comment, "action_date": n_date, "important": 1 if n_imp else 0},
                                           st.session_state["ovf_author"])
                            _after_write(); st.toast("Action saved."); st.rerun()
                    label = "Restore" if cur["voided"] else "Void"
                    if b2.button(label, use_container_width=True):
                        if not _need_author():
                            D.amend_action(cur, {"voided": 0 if cur["voided"] else 1}, st.session_state["ovf_author"])
                            _after_write(); st.toast(f"Action {label.lower()}d."); st.rerun()
                    if b3.button("⤳ Evolution", use_container_width=True, help="See this subbrand's evolution"):
                        st.session_state["ovf_evo_country"] = cur["country"]
                        st.session_state["ovf_evo_q"] = cur["subbrand"]
                        st.toast("Open the Evolution tab — the search is filled in.")

# ── Evolution (his renderEvolucion) ──────────────────────────────────────────
with tab_evo:
    e1, e2, e3, e4 = st.columns([1.2, 2.2, 1, 1])
    countries = sorted(set(orders["country"]) | set(forecast["country"]))
    pre_c = st.session_state.pop("ovf_evo_country", None)
    pre_q = st.session_state.pop("ovf_evo_q", None)
    if pre_c is not None:
        st.session_state["ovf_evo_country_sel"] = pre_c if pre_c in countries else ""
        st.session_state["ovf_evo_q_in"] = pre_q or ""
    e_country = e1.selectbox("Country", [""] + countries, format_func=lambda c: c or "All countries", key="ovf_evo_country_sel")
    e_q = e2.text_input("SubBrand or SKU", placeholder=f"SubBrand{', customer' if mk['customer'] else ''} or SKU (e.g. Bushmills 10YO, 740043)…",
                        key="ovf_evo_q_in")
    e_note = e3.checkbox("only actions with a note", key="ovf_evo_note")
    e_n = e4.number_input("Cycles back", min_value=2, max_value=24, value=8, key="ovf_evo_n")
    st.markdown('<div class="hint" style="margin:2px 0 14px">All the cycles loaded for this market + all the actions and notes of the subbrand/SKU. '
                'Cells: orders / forecast (Order → Fc) or forecast / orders (Fc → Order) and the difference; a gold dot = an action in that cycle.</div>',
                unsafe_allow_html=True)
    if not e_q.strip() and not e_country:
        st.markdown('<div class="pcard empty">Pick a country and/or type a subbrand or SKU to see its evolution.</div>', unsafe_allow_html=True)
    else:
        with st.spinner("Computing the evolution across the cycles…"):
            groups = D.evolution(mk, cycles.to_dict("records"), _rows, acts, mp, e_country, e_q, subsegs, max_cycles=int(e_n))
        if not groups:
            st.markdown('<div class="pcard empty">No results for that search.</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="evleg"><span><i style="background:#ff6b5e"></i>Review</span><span><i style="background:#ff9f4a"></i>No forecast / no order</span>'
                        '<span><i style="background:#9e9e9e"></i>Unmapped</span><span><i style="background:#4fd6a0"></i>OK</span>'
                        '<span><i style="background:#FFD040;border-radius:50%"></i>action in that cycle</span><span><i style="background:#fff;border-radius:50%"></i>action with a note</span></div>',
                        unsafe_allow_html=True)
            if len(groups) > 25:
                st.markdown(f'<div class="hint">Showing 25 of {len(groups)} subbrands: narrow the search.</div>', unsafe_allow_html=True)
            for g in groups[:25]:
                acts_g = [a for a in g["actions"] if not e_note or a.get("comment")]
                by_cell = {}
                for a in g["actions"]:
                    by_cell.setdefault((a["direction"], a["month"], a["sku"] or "", str(a["cycle_id"])), []).append(a)
                ths = "".join(f'<th>{fmt_ds(c["cycle_date"])}</th>' for c in g["cycles"])
                trs = ""
                for r in g["rows"]:
                    tds = ""
                    for c in g["cycles"]:
                        v = r["cells"].get(c["cycle_id"])
                        if not v:
                            tds += "<td></td>"
                            continue
                        al = by_cell.get((r["direction"], r["month"], r["sku"] or "", c["cycle_id"]), [])
                        dot = f'<span class="dot {"n" if any(a.get("comment") for a in al) else ""}" title="{h(" | ".join(D.STATUS_LABEL.get(a["status"], a["status"]) + (": " + a["comment"] if a.get("comment") else "") for a in al))}"></span>' if al else ""
                        txt = (f"{fmt_n(v['order_qty'])} / {fmt_n(v['fc_qty'])}" if r["direction"] == "C"
                               else f"{fmt_n(v['fc_qty'])} / {fmt_n(v['order_qty'])}")
                        tds += (f'<td><span class="evc {FLAG_CLS.get(v["flag"], "")}" title="{h(D.FLAG_LABEL.get(v["flag"], v["flag"]))}">{dot}<b>{txt}</b>'
                                f'<br><span class="hint">{fmt_p(v["diff_pct"])}</span></span></td>')
                    trs += (f'<tr><td class="l">{h(r["month"])}<small>{"Order → Fc" + (" · " + h(r["sku"]) if r["sku"] else "") if r["direction"] == "C" else "Fc → Order"}</small></td>{tds}</tr>')
                tra = ""
                for a in sorted(acts_g, key=lambda a: (str(a["action_date"]), str(a["event_ts"])), reverse=True):
                    note = f'<div class="note {"imp" if a.get("important") else ""}">{h(a["comment"])}</div>' if a.get("comment") else ""
                    tra += (f'<tr><td class="mono">{fmt_d(a["action_date"])}</td><td class="mono">{fmt_ds(a["cycle_date"])}</td>'
                            f'<td>{"Order" if a["direction"] == "C" else "Forecast"}</td><td class="mono">{h(a["month"])}</td><td class="mono">{h(a["sku"])}</td>'
                            f'<td>{st_pill(a["status"])}</td><td style="min-width:260px">{note}</td><td>{h(a["author"] or "")}</td>'
                            f'<td>{"★" if a.get("important") else ""}</td></tr>')
                who = f' · {h(g["customer_name"] or g["customer"])}' if g["customer"] else ""
                st.markdown(f'''<div class="pcard" style="margin-bottom:22px"><div class="evh"><div class="h2">{h(D.subseg_label(g["subsegment"])) + " · " if len(mk["subsegments"]) > 1 else ""}{h(g["country"])}{who} · {h(g["subbrand"])}</div>
{"<span class=sub>customer no. " + h(g["customer"]) + "</span>" if g["customer"] and g["customer_name"] else ""}<span class="sub">{"→ " + h(g["fc_subbrand"]) if g["fc_subbrand"] else ""}</span>
<span style="flex:1"></span>{pill(f"{g['n_actions']} action{'s' if g['n_actions'] != 1 else ''}", "mute")} {pill(f"{g['n_notes']} with note", "mute")} {pill("★ " + str(g["n_important"]), "ok") if g["n_important"] else ""}</div>
{"<div class=evm><table><thead><tr><th class=l>Month</th>" + ths + "</tr></thead><tbody>" + trs + "</tbody></table></div>" if g["rows"] else "<div class=hint>This subbrand does not appear in any loaded cycle (only actions exist).</div>"}
<div class="h3" style="margin:18px 0 6px">Actions and original notes (most recent first)</div>
{"<div class=twrap><table class=vp><thead><tr><th>Action date</th><th>Cycle</th><th>Type</th><th>Month</th><th>SKU</th><th>Status</th><th>Original note</th><th>Author</th><th></th></tr></thead><tbody>" + tra + "</tbody></table></div>" if tra else "<div class=hint>No actions logged.</div>"}
</div>''', unsafe_allow_html=True)

# ── Mapping (his renderMapping) ──────────────────────────────────────────────
with tab_map:
    st.markdown('<p class="hint">Order sub-brands are matched to forecast sub-brands <b>by SKU first</b> (the material master), then by these '
                'equivalences (Enrique\'s seed plus the pairs added here). Only what neither resolves shows as <i>Unmapped</i>.</p>', unsafe_allow_html=True)
    unm = comp_all[comp_all["flag"] == "SIN_MAPEO"] if len(comp_all) else comp_all
    fc_names = sorted(s for s in set(forecast["subbrand"]) if not s.startswith("Not Set"))
    if len(unm):
        import difflib
        trs = ""
        norm = [n.replace("-", " ") for n in fc_names]
        for sb, grp in unm.groupby("subbrand"):
            sug = difflib.get_close_matches(sb.replace("_", " ").upper(), norm, n=1, cutoff=0.5)
            prop = fc_names[norm.index(sug[0])] if sug else ""
            trs += (f'<tr><td class="strong">{h(sb)}</td><td class="num">{len(grp)}</td><td class="mono">{h(", ".join(sorted(set(grp["sku"]))[:4]))}</td>'
                    f'<td>{h(prop) or "—"}</td><td>{pill("name", "mute") if prop else ""}</td></tr>')
        body = (f'<div class="twrap"><table class="vp"><thead><tr><th>Order SubBrand</th><th class="num">Rows</th><th>SKUs</th>'
                f'<th>Proposed forecast SubBrand</th><th>Via</th></tr></thead><tbody>{trs}</tbody></table></div>')
    else:
        body = '<div class="hint">Every order sub-brand of this cycle resolves to a forecast sub-brand.</div>'
    st.markdown(f'<div class="pcard"><div class="h3">Missing equivalences · match by SKU / UPC</div>{body}</div>', unsafe_allow_html=True)
    with st.container(key="ovf_mapform"):
        st.markdown('<p class="bulkn">Add / fix equivalence</p>', unsafe_allow_html=True)
        a1, a2, a3, a4 = st.columns([1.5, 1.5, 1.2, 0.8])
        o_sb = a1.text_input("SubBrand in Order History", value=(sorted(set(unm["subbrand"]))[0] if len(unm) else ""), key="ovf_map_o")
        f_sb = a2.selectbox("SubBrand in Forecast", [""] + fc_names, key="ovf_map_f")
        notes = a3.text_input("Notes", key="ovf_map_n")
        a4.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
        if a4.button("Save", type="primary", disabled=not (o_sb.strip() and f_sb), use_container_width=True, key="ovf_map_save"):
            if not _need_author():
                D.save_mapping(o_sb, f_sb, notes, st.session_state["ovf_author"])
                _after_write(); st.toast("Equivalence saved."); st.rerun()
    st.markdown(f'<div class="h3" style="margin:18px 0 6px;font-size:13px;letter-spacing:.14em;color:var(--g400)">Manual equivalences — {len(man)} '
                f'<span class="hint">(the seed holds {len(D.seed_pairs())} more)</span></div>', unsafe_allow_html=True)
    if len(man):
        mshow = man.rename(columns={"order_subbrand": "SubBrand — Order History", "forecast_subbrand": "SubBrand — Forecast",
                                    "notes": "Notes", "event_by": "By", "event_ts": "When"}).drop(columns=["pair_id"])
        mshow["When"] = pd.to_datetime(mshow["When"]).dt.strftime("%d/%m/%Y %H:%M")
        sel = _grid(mshow, {}, {}, [], key="ovf_tbl_map", select="single-row")
        if sel and st.button("Delete selected equivalence"):
            cur = man.iloc[sel[0]]
            D.save_mapping(cur["order_subbrand"], cur["forecast_subbrand"], cur["notes"], st.session_state.get("ovf_author") or "page",
                           pair_id=cur["pair_id"], deleted=True)
            _after_write(); st.toast("Equivalence deleted."); st.rerun()

st.markdown(f'<div class="vp-footer">VP Consulting &amp; Proximo · {int((acts["voided"] == 0).sum()) if len(acts) else 0} actions logged</div>',
            unsafe_allow_html=True)
