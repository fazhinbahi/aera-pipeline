"""
Order vs Forecast — data layer and matching engine for the Streamlit page
(pages/4_Order_vs_Forecast.py). A port of Enrique's local "Order vs Forecast ·
Complete Dashboard" (dashboard_core.py / aera_dashboard.py, Dec 2026) onto
BigQuery, so every planner sees the same live cycles and one shared action log
instead of a registry on each PC.

Sources
  * Cycles: `ovf_cycles` + `ovf_rows` — one snapshot per market per pipeline run
    (build_ovf_cycles.py, right after load_to_bq) or per "Update from Aera"
    click. A cycle holds the next five months' adjusted forecast (adjfc_raw:
    customer x sub-brand/size x SKU x month, 9LC) and the orders already booked
    for those months (order_history_raw, sold-to customer, 9LC) — the same two
    reports Enrique's tool downloads, verified row for row on his 10 Dec 2026
    EMEA ENTERP cycle (221/221 order rows, 7,660/7,738 forecast keys; the rest
    moved in Aera between his morning pull and the pipeline's evening one).
  * Actions: `ovf_actions`, append-only events (the sandbox refuses DML); the
    current state of an action is its latest event. Manual sub-brand
    equivalences likewise in `ovf_mapping`.

Matching is per sub-segment + country (+ customer for EMEA Enterprise) +
forecast sub-brand/size + month, exactly as the Excel formulas Enrique
replicated. The order sub-brand ("1800 Reposado_0.7") is resolved to the
forecast one ("RESERVA 1800 REPOSADO-0.7") by SKU first (adjfc_raw is the
material master), then by the equivalence table (his seed + manual pairs).
"""
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import time
import uuid
from typing import Callable, Optional

import numpy as np
import pandas as pd

sys_dir = os.path.dirname(os.path.abspath(__file__))
import sys
if sys_dir not in sys.path:
    sys.path.insert(0, sys_dir)
from prework_queries import _client, GCP_PROJECT, DATASET  # noqa: E402

T_CYCLES, T_ROWS, T_ACTIONS, T_MAPPING = "ovf_cycles", "ovf_rows", "ovf_actions", "ovf_mapping"
SEED_CSV = os.path.join(sys_dir, "assets", "ovf_mapping_seed.csv")
DEFAULT_THRESHOLD = 0.07
MONTHS_AHEAD = 5
_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# ── markets, statuses, flags (Enrique's catalogue, unchanged) ────────────────
MARKETS = [
    {"code": "emea-develop", "name": "EMEA Develop", "subsegments": ["EMEA DEVELOP"], "customer": False, "desc": "Country level"},
    {"code": "emea-enterprise", "name": "EMEA Enterprise", "subsegments": ["EMEA ENTERP"], "customer": True, "desc": "Country + customer level"},
    {"code": "apac", "name": "APAC", "subsegments": ["APAC DEVELOP", "APAC ENTERP"], "customer": False, "desc": "APAC Develop + APAC Enterprise"},
    {"code": "gtr", "name": "GTR", "subsegments": ["EMEA GTR", "APAC GTR", "US GTR"], "customer": False, "desc": "EMEA GTR + APAC GTR + US GTR"},
]
SUBSEG_LABEL = {"EMEA DEVELOP": "EMEA Develop", "EMEA ENTERP": "EMEA Enterprise", "APAC DEVELOP": "APAC Develop",
                "APAC ENTERP": "APAC Enterprise", "APAC GTR": "APAC GTR", "EMEA GTR": "EMEA GTR", "US GTR": "US GTR"}
STATUSES = [  # (code, label, closes the pending item in the cycle)
    ("hecho", "Done", True), ("nmi", "Done as NMI", True), ("fase", "Phasing corrected", True),
    ("eliminado", "Forecast removed", True), ("mantener", "Kept (no change)", True),
    ("tarde", "Too late / left as is", True), ("sin_accion", "OK, no action", True),
    ("revisar", "Pending review", False), ("esperar", "Wait (next cycle / more orders)", False), ("otro", "Other", True),
]
STATUS_LABEL = {c: l for c, l, _ in STATUSES}
STATUS_CLOSES = {c: k for c, _, k in STATUSES}
CLOSING = ("hecho", "nmi", "fase", "eliminado")
OPEN_FLAGS_C = ("REVISAR", "SIN_FORECAST", "SIN_MAPEO")
OPEN_FLAGS_F = ("REVISAR", "SIN_ORDEN", "SIN_MAPEO")
FLAG_LABEL = {"REVISAR": "Review", "SIN_FORECAST": "No forecast", "SIN_MAPEO": "Unmapped", "SIN_ORDEN": "No order",
              "OK": "OK", "SKU_DISTINTO": "Different SKU", "SKU_OK": "SKU OK", "VACIO": "Empty", "": ""}
CAT_SIN = "SIN CATEGORIA"
CAT_LABELS = {"TEQUILA": "Tequila", "WHISKEY/SCOTCH": "Whiskey / Scotch", "RUM": "Rum", "MEZCAL/RAICILLA": "Mezcal / Raicilla",
              "RTDS": "RTDs", "NON ALCOHOLIC": "Non alcoholic", CAT_SIN: "No category"}
CAT_ORDER = ["TEQUILA", "WHISKEY/SCOTCH", "RUM", "MEZCAL/RAICILLA", "RTDS", "NON ALCOHOLIC", CAT_SIN]


def market(code: str) -> dict:
    for m in MARKETS:
        if m["code"] == code:
            return m
    raise KeyError(code)


def subseg_label(code) -> str:
    return SUBSEG_LABEL.get(str(code or "").strip().upper(), str(code or ""))


def cf(s) -> str:
    """Excel-style comparison: case-insensitive, spaces kept."""
    return "" if s is None or (isinstance(s, float) and np.isnan(s)) else str(s).casefold()


def norm_cat(raw) -> str:
    t = re.sub(r"\s+", " ", str(raw or "")).strip().upper()
    if not t or t in ("NOT SET", "NONE", "N/A", "NULL", "NAN"):
        return ""
    if t.startswith("NON ALCH") or t.startswith("NON-ALCH"):
        return "NON ALCOHOLIC"
    return "RTDS" if t in ("RTD", "RTDS") else t


def cat_label(code: str) -> str:
    return CAT_LABELS.get(code) or str(code).title()


def month_sort(m) -> tuple:
    mm = re.match(r"^([A-Za-z]{3})\w*\s+(\d{4})$", str(m or "").strip())
    if mm and mm.group(1).title() in _MON:
        return (int(mm.group(2)), _MON.index(mm.group(1).title()) + 1)
    return (9999, 99)


def target_months(today: Optional[dt.date] = None, ahead: int = MONTHS_AHEAD) -> list[str]:
    """The `ahead` months after the current one, e.g. in December: Jan .. May of next year."""
    today = today or dt.date.today()
    y, m, out = today.year, today.month, []
    for _ in range(ahead):
        m += 1
        if m > 12:
            m, y = 1, y + 1
        out.append(f"{_MON[m - 1]} {y}")
    return out


def today_iso() -> str:
    return dt.date.today().isoformat()


# ── BigQuery helpers ─────────────────────────────────────────────────────────
def _t(name: str) -> str:
    return f"`{GCP_PROJECT}.{DATASET}.{name}`"


def _params(params: Optional[dict]):
    from google.cloud import bigquery
    out = []
    for k, v in (params or {}).items():
        if isinstance(v, (list, tuple, set)):
            out.append(bigquery.ArrayQueryParameter(k, "STRING", [str(x) for x in v]))
        elif isinstance(v, bool):
            out.append(bigquery.ScalarQueryParameter(k, "BOOL", v))
        elif isinstance(v, (int, float)):
            out.append(bigquery.ScalarQueryParameter(k, "FLOAT64", float(v)))
        else:
            out.append(bigquery.ScalarQueryParameter(k, "STRING", str(v)))
    return out


def _run(q: str, params: Optional[dict] = None) -> pd.DataFrame:
    from google.cloud import bigquery
    job = _client().query(q, job_config=bigquery.QueryJobConfig(query_parameters=_params(params)))
    return job.result().to_dataframe(create_bqstorage_client=False)


_EXISTS: dict[str, bool] = {}


def table_exists(name: str) -> bool:
    if name not in _EXISTS:
        from google.api_core.exceptions import NotFound
        try:
            _client().get_table(f"{GCP_PROJECT}.{DATASET}.{name}")
            _EXISTS[name] = True
        except NotFound:
            _EXISTS[name] = False
    return _EXISTS[name]


ROW_TYPES = {"cycle_id": str, "kind": str, "subsegment": str, "country": str, "customer": str, "customer_name": str,
             "category": str, "subbrand": str, "month": str, "qty": float, "sku": str, "upc": str}
CYCLE_TYPES = {"cycle_id": str, "market": str, "cycle_date": "date", "snapshot_at": "ts", "source": str, "months": str,
               "n_orders": int, "n_forecast": int, "threshold": float, "note": str, "content_hash": str, "created_by": str}
ACTION_TYPES = {"action_id": str, "event_ts": "ts", "event_by": str, "market": str, "direction": str, "item_key": str,
                "cycle_id": str, "cycle_date": "date", "subsegment": str, "country": str, "customer": str, "customer_name": str,
                "subbrand": str, "fc_subbrand": str, "sku": str, "month": str, "status": str, "comment": str, "action_date": "date",
                "important": int, "order_qty": float, "fcst_qty": float, "diff_pct": float, "flag_at_time": str,
                "flag_sku_at_time": str, "author": str, "origin": str, "voided": int}
MAPPING_TYPES = {"pair_id": str, "event_ts": "ts", "event_by": str, "order_subbrand": str, "forecast_subbrand": str,
                 "notes": str, "deleted": int}


def _cast(df: pd.DataFrame, types: dict) -> pd.DataFrame:
    out = pd.DataFrame()
    for col, t in types.items():
        s = df[col] if col in df.columns else pd.Series([None] * len(df))
        if t is str:
            out[col] = s.map(lambda v: "" if v is None or (isinstance(v, float) and np.isnan(v)) else str(v)).astype(str)
        elif t is float:
            out[col] = pd.to_numeric(s, errors="coerce").astype(float)
        elif t is int:
            out[col] = pd.to_numeric(s, errors="coerce").fillna(0).astype(int)
        elif t == "date":
            out[col] = pd.to_datetime(s, errors="coerce").dt.date
        elif t == "ts":
            out[col] = pd.to_datetime(s, errors="coerce")
    return out


def _append(df: pd.DataFrame, name: str, types: dict):
    """Load job with WRITE_APPEND (the only write the free-tier sandbox accepts)."""
    from google.cloud import bigquery
    if df.empty:
        return
    df = _cast(df, types)
    schema = []
    for col, t in types.items():
        bq = {str: "STRING", float: "FLOAT64", int: "INT64", "date": "DATE", "ts": "TIMESTAMP"}[t]
        schema.append(bigquery.SchemaField(col, bq))
    cfg = bigquery.LoadJobConfig(write_disposition=bigquery.WriteDisposition.WRITE_APPEND, schema=schema)
    job = _client().load_table_from_dataframe(df, f"{GCP_PROJECT}.{DATASET}.{name}", job_config=cfg)
    job.result()
    _EXISTS[name] = True


# ── cycles ───────────────────────────────────────────────────────────────────
ROW_COLS = ["subsegment", "country", "customer", "customer_name", "category", "subbrand", "month", "qty", "sku", "upc"]


def build_cycle_from_bq(mk: dict, months: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(orders, forecast) for the market from the pipeline tables, in the shape of
    Enrique's two reports: forecast sub-brand = 'LONG DESCRIPTION-size' from
    adjfc_raw (9LC Adjusted_FC), order sub-brand = 'Short name_size' from
    order_history_raw (Order_Qty_9LC, sold-to customer)."""
    p = {"subs": mk["subsegments"], "months": months, "cust": bool(mk["customer"])}
    forecast = _run(f"""
        SELECT Sub_Segments AS subsegment, COALESCE(Country_Name, '') AS country,
               IF(@cust, COALESCE(Customer_Number, ''), '') AS customer,
               IF(@cust, COALESCE(Distributor_Name, ''), '') AS customer_name,
               COALESCE(Category_Grouper_Description_Z, '') AS category,
               CONCAT(COALESCE(Sub_Brand_Long_Description, 'Not Set'), '-',
                      FORMAT('%g', COALESCE(SAFE_CAST(Volume AS FLOAT64), 0))) AS subbrand,
               Month_Year AS month, SUM(COALESCE(Adjusted_FC, 0)) AS qty,
               COALESCE(CAST(Material_Number AS STRING), '') AS sku, '' AS upc
        FROM {_t('adjfc_raw')}
        WHERE Sub_Segments IN UNNEST(@subs) AND Month_Year IN UNNEST(@months)
        GROUP BY 1, 2, 3, 4, 5, 6, 7, 9
        ORDER BY 1, 2, 3, 6, 7, 9
    """, p)
    orders = _run(f"""
        SELECT Sub_Segments AS subsegment, COALESCE(Country_Name, '') AS country,
               IF(@cust, COALESCE(CAST(Customer_Sold_to_Number AS STRING), ''), '') AS customer,
               IF(@cust, COALESCE(Customer_Sold_to_Name, ''), '') AS customer_name,
               COALESCE(Category_Grouper_Description_Z, '') AS category,
               CONCAT(COALESCE(Sub_Brand_Description, 'Not Set'), '_',
                      FORMAT('%g', COALESCE(SAFE_CAST(Volume AS FLOAT64), 0))) AS subbrand,
               Month_Year AS month, SUM(COALESCE(Order_Qty_9LC, 0)) AS qty,
               COALESCE(CAST(Material_Number AS STRING), '') AS sku, COALESCE(CAST(UPC_Code AS STRING), '') AS upc
        FROM {_t('order_history_raw')}
        WHERE Sub_Segments IN UNNEST(@subs) AND Month_Year IN UNNEST(@months)
        GROUP BY 1, 2, 3, 4, 5, 6, 7, 9, 10
        ORDER BY 1, 2, 3, 6, 7, 9
    """, p)
    return orders[ROW_COLS], forecast[ROW_COLS]


def content_hash(mk_code: str, orders: pd.DataFrame, forecast: pd.DataFrame) -> str:
    def rows(df):
        d = df[[c for c in ROW_COLS if c != "upc"]].copy()
        d["qty"] = d["qty"].astype(float).round(3)
        return sorted(map(tuple, d.astype(str).values.tolist()))
    return hashlib.sha1(json.dumps([mk_code, rows(orders), rows(forecast)]).encode()).hexdigest()


def list_cycles(mk_code: str) -> pd.DataFrame:
    if not table_exists(T_CYCLES):
        return pd.DataFrame(columns=list(CYCLE_TYPES))
    df = _run(f"SELECT * FROM {_t(T_CYCLES)} WHERE market = @m ORDER BY cycle_date DESC, snapshot_at DESC", {"m": mk_code})
    df["label"] = [f"{pd.to_datetime(d):%d %b %Y} · {s}" + (f" · {n}" if n else "")
                   for d, s, n in zip(df["cycle_date"], df["source"], df["note"].fillna(""))]
    return df


def add_cycle(mk: dict, orders: pd.DataFrame, forecast: pd.DataFrame, source: str, months: list[str],
              snapshot_at: Optional[dt.datetime] = None, cycle_date: Optional[dt.date] = None,
              note: str = "", threshold: float = DEFAULT_THRESHOLD, created_by: str = "") -> tuple[str, bool]:
    """Stores a cycle unless the same content already exists for the market
    (Enrique's dedupe). Returns (cycle_id, created)."""
    h = content_hash(mk["code"], orders, forecast)
    if table_exists(T_CYCLES):
        ex = _run(f"SELECT cycle_id FROM {_t(T_CYCLES)} WHERE market = @m AND content_hash = @h", {"m": mk["code"], "h": h})
        if len(ex):
            return str(ex["cycle_id"].iloc[0]), False
    snapshot_at = snapshot_at or dt.datetime.utcnow()
    cycle_date = cycle_date or snapshot_at.date()
    cid = f"{cycle_date:%Y%m%d}-{mk['code']}-{h[:8]}"
    rows = pd.concat([orders.assign(kind="O"), forecast.assign(kind="F")], ignore_index=True)
    rows["cycle_id"] = cid
    _append(rows, T_ROWS, ROW_TYPES)
    _append(pd.DataFrame([{"cycle_id": cid, "market": mk["code"], "cycle_date": cycle_date, "snapshot_at": snapshot_at,
                           "source": source, "months": ", ".join(months), "n_orders": len(orders), "n_forecast": len(forecast),
                           "threshold": threshold, "note": note, "content_hash": h, "created_by": created_by}]),
            T_CYCLES, CYCLE_TYPES)
    return cid, True


def cycle_rows(cycle_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = _run(f"SELECT * FROM {_t(T_ROWS)} WHERE cycle_id = @c ORDER BY subsegment, country, customer, subbrand, month, sku",
              {"c": cycle_id})
    for c in ROW_COLS:
        if c != "qty":
            df[c] = df[c].fillna("").astype(str)
    df["qty"] = pd.to_numeric(df["qty"], errors="coerce").fillna(0.0)
    o = df[df["kind"] == "O"][ROW_COLS].reset_index(drop=True)
    f = df[df["kind"] == "F"][ROW_COLS].reset_index(drop=True)
    return o, f


# ── Aera: the two "COMPLETO" reports, on demand (port of aera_dashboard.py) ──
AERA_BASE = "https://becleproximo.aeratechnology.com"
AERA_APP_ID = "695EB357-4AE4-11ED-BCC9-0A3087F18497"
AERA_PRJ_ID = "43A40AB0_D908_45C0_9B06_32ABBB10B0FD"
AERA_DATA_URL = AERA_BASE + "/ispring/awc?v=3&processID=6C9EBAEB_0F03_4A5D_AF19_7188A3AEA9C7&ServiceName=ExecuteBIObjectData"
AERA_PAGE = 1000
AERA_REPORTS = {
    "forecast": dict(
        nombre="AAA_COMPLETOAdj_Foreecast (N-3 Forecast_SubbrandSize)",
        bioid="074E024C_928D_4F34_B99F_F51DE685DBCE", sheetid="B25E6300-CF43-4FFF-AD8B-24326E2AB4B9",
        fid="683F21F6_1495_4835_8474_1E09C8BDFB24",
        campos=[("EA082A5B-6405-4ACA-AD0E-D32DCF46C5FA_00AD4286-6930-4FA3-A130-1C00B2511569", "subsegment"),
                ("060CACC0-EC7A-4946-A601-C86E4D69AB29_DAB42D7F-6407-4CA3-ADA4-92456C940A47", "country"),
                ("76DD8280-4FAD-4F4E-B313-5BE498747EA1_454245B2-6AF3-49B8-AA8E-18FEC4E340DC", "category"),
                ("727EE7B0-6D65-44A0-A6A7-A1CB5A88A8E3_DAB42D7F-6407-4CA3-ADA4-92456C940A47", "subbrand"),
                ("F2C3C017-1EDF-11ED-A548-0A617A24E20D_035317EF-A2C0-415E-B864-0F032A347371", "month"),
                ("04E2EDB1-1A36-11ED-A548-0A617A24E20D_454245B2-6AF3-49B8-AA8E-18FEC4E340DC", "sku"),
                ("11D64541-1A36-11ED-A548-0A617A24E20D_454245B2-6AF3-49B8-AA8E-18FEC4E340DC", "upc")],
        cliente=[("50191AB8-1EDB-11ED-A548-0A617A24E20D_9EB3B832-5F1A-4FF1-814B-CC82933E9F14", "customer"),
                 ("E57FE042-E779-46F1-B6B0-B774361BA676_9EB3B832-5F1A-4FF1-814B-CC82933E9F14", "customer_name")],
        mea="7C3F4114-0B27-451E-8FD4-CFB36349AAA9|SUM|||||",
        filtros_fijos=["F93532CC-EF1E-4F72-AA66-6A2A65598B56_DAB42D7F-6407-4CA3-ADA4-92456C940A47~=|Yes~EN",
                       "ED73E1C1-1EDF-11ED-A548-0A617A24E20D_035317EF-A2C0-415E-B864-0F032A347371~=|var_DSD_CURRENT_YEAR|var_DSD_NEXT_YEAR~=|2028|2027|2026~EN"],
        filtro_ss="EA082A5B-6405-4ACA-AD0E-D32DCF46C5FA_00AD4286-6930-4FA3-A130-1C00B2511569",
        filtro_mes="F2C3C017-1EDF-11ED-A548-0A617A24E20D_035317EF-A2C0-415E-B864-0F032A347371"),
    "orders": dict(
        nombre="AAA_N-3 - COMPLETO Order History EMEA & APAC - Daily - Standard (N-3 By subbrand)",
        bioid="2EF08BD4_F321_4ED5_A36F_28907073D31C", sheetid="71AF468A-0894-4469-BB85-5A2568DD6D62",
        fid="E1648832_2435_4C57_9ABD_7BE75EE4FC54",
        campos=[("EA082A5B-6405-4ACA-AD0E-D32DCF46C5FA_68563EB3-1A6B-4FC7-9EF2-2BCC77BE57CD", "subsegment"),
                ("57C93509-074F-49E4-93C8-878522345DFF_75EF5201-8308-4CEC-9845-EDD085837F71", "country"),
                ("76DD8280-4FAD-4F4E-B313-5BE498747EA1_021EAF86-1F5B-483C-A38D-87F34EACA5D6", "category"),
                ("562EDC44-A05F-4DAF-9D93-033CDC249D24_75EF5201-8308-4CEC-9845-EDD085837F71", "subbrand"),
                ("F2C3C017-1EDF-11ED-A548-0A617A24E20D_FD38291C-89BD-43DC-AD7B-ED4E13463F19", "month"),
                ("04E2EDB1-1A36-11ED-A548-0A617A24E20D_021EAF86-1F5B-483C-A38D-87F34EACA5D6", "sku"),
                ("11D64541-1A36-11ED-A548-0A617A24E20D_021EAF86-1F5B-483C-A38D-87F34EACA5D6", "upc")],
        cliente=[("B8D541CE-1EDB-11ED-A548-0A617A24E20D_68563EB3-1A6B-4FC7-9EF2-2BCC77BE57CD", "customer"),
                 ("E57FE042-E779-46F1-B6B0-B774361BA676_A6E1A52A-6FCD-4199-A442-37CFF2337369", "customer_name")],
        mea="70FA3ADC-5626-4476-8CB3-5AD7B6D7BF45|EXPRESSION|||||",
        filtros_fijos=["ED73E1C1-1EDF-11ED-A548-0A617A24E20D_FD38291C-89BD-43DC-AD7B-ED4E13463F19~=|var_DSD_CURRENT_YEAR|var_DSD_NEXT_YEAR~=|2026|2027|2028~EN"],
        filtro_ss="EA082A5B-6405-4ACA-AD0E-D32DCF46C5FA_68563EB3-1A6B-4FC7-9EF2-2BCC77BE57CD",
        filtro_mes="F2C3C017-1EDF-11ED-A548-0A617A24E20D_FD38291C-89BD-43DC-AD7B-ED4E13463F19"),
}


class AeraError(RuntimeError):
    pass


class AeraSession:
    """Login + paged ExecuteBIObjectData, as aera_fuente.py does it. Never prints the password."""

    def __init__(self, user: str, pwd: str):
        import requests
        self.rq, self.user, self.pwd, self.auth = requests, user, pwd, None

    def login(self):
        s = self.rq.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0", "Origin": AERA_BASE, "Referer": AERA_BASE})
        r = s.post(AERA_BASE + "/ispring/awc?ServiceName=Authenticate",
                   data={"loginname": self.user, "pwd": self.pwd, "prj": AERA_PRJ_ID},
                   headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
        r.raise_for_status()
        if not r.json().get("success"):
            raise AeraError("Aera rejected the login (wrong username or password?)")
        jsid, lb = s.cookies.get("JSESSIONID", ""), s.cookies.get("lb-instance-id", "")
        r2 = s.post(AERA_BASE + "/ispring/client/oauth/token", data={"grant_type": "custom_session_id", "app_id": AERA_APP_ID},
                    headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=15)
        r2.raise_for_status()
        self.auth = {"token": r2.json()["access_token"], "jsid": jsid, "lb": lb}

    def page(self, payload: dict, tries: int = 4) -> dict:
        last = None
        for i in range(tries):
            try:
                a = self.auth
                cookies = {"JSESSIONID": a["jsid"], "accessToken": a["token"], "token": a["token"], "lb-instance-id": a["lb"]}
                headers = {"Authorization": a["token"], "Content-Type": "application/x-www-form-urlencoded",
                           "Origin": AERA_BASE, "Referer": AERA_BASE}
                if a["lb"]:
                    headers["lb-instance-id"] = a["lb"]
                r = self.rq.post(AERA_DATA_URL, data=payload, headers=headers, cookies=cookies, timeout=120)
                r.raise_for_status()
                j = r.json()
                if "metaData" not in j:
                    raise AeraError("unexpected answer from Aera (no metaData)")
                return j
            except Exception as e:
                last = e
                if i == 1:
                    try:
                        self.login()
                    except Exception:
                        pass
                time.sleep(2 * (i + 1))
        raise AeraError(f"Aera does not answer after {tries} attempts: {last}")


def _aera_fields(kind: str, with_customer: bool) -> list:
    R = AERA_REPORTS[kind]
    base = list(R["campos"])
    return base[:2] + list(R["cliente"]) + base[2:] if with_customer else base


def _aera_payload(kind: str, months: list[str], page_no: int, subsegments: list[str], with_customer: bool,
                  page_size: int = AERA_PAGE) -> dict:
    R = AERA_REPORTS[kind]
    fields = [g for g, _ in _aera_fields(kind, with_customer)]
    flt = list(R["filtros_fijos"]) + ["%s~=|%s~EN" % (R["filtro_ss"], "|".join(subsegments)),
                                     "%s~=|%s~EN" % (R["filtro_mes"], "|".join(months))]
    return {"sheetid": R["sheetid"], "bioid": R["bioid"], "fid": R["fid"],
            "row": ",".join(f + "|" for f in fields), "col": "", "mea": R["mea"], "filter": "^".join(flt), "pot": "0",
            "sort": ",".join(fields), "dir": ",".join("ASC" for _ in fields),
            "in_val": "[]", "source": "report", "uom": "", "currency": "", "rate": "", "currencyDate": "T",
            "page": str(page_no), "pstart": str((page_no - 1) * page_size), "plimit": str(page_size),
            "requestID": "ORDER-VS-FORECAST"}


def _sku(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def fetch_from_aera(mk: dict, months: list[str], user: str, pwd: str,
                    progress: Callable[[str], None] = lambda m: None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(orders, forecast) straight from Enrique's two saved reports — read only."""
    s = AeraSession(user, pwd)
    progress("Logging in to Aera…")
    s.login()
    out = {}
    for kind in ("forecast", "orders"):
        R = AERA_REPORTS[kind]
        fields = _aera_fields(kind, mk["customer"])
        nd, keys = len(fields), [k for _, k in fields]
        first = s.page(_aera_payload(kind, months, 1, mk["subsegments"], mk["customer"]))
        total = first["metaData"].get("totalRows", 0)
        names = [f.get("name") for f in first["metaData"].get("fields", [])]
        if len(names) < nd + 1:
            raise AeraError(f"{R['nombre']}: Aera returned {len(names)} columns, {nd + 1} expected — has the report changed?")
        npages = max(1, (total + AERA_PAGE - 1) // AERA_PAGE)
        progress(f"{R['nombre']}: {total:,} rows ({npages} page{'s' if npages > 1 else ''})")
        pages = {1: first}
        for p in range(2, npages + 1):
            progress(f"{R['nombre']}: page {p}/{npages}…")
            pages[p] = s.page(_aera_payload(kind, months, p, mk["subsegments"], mk["customer"]))
        recs, seen = [], set()
        for p in range(1, npages + 1):
            for row in pages[p].get("data", []):
                key = tuple(row[:nd])
                if key in seen:
                    raise AeraError(f"{R['nombre']}: repeated row (Aera pagination overlapped); run it again")
                seen.add(key)
                d = dict(zip(keys, row[:nd]))
                recs.append({"subsegment": str(d["subsegment"] or ""), "country": str(d["country"] or ""),
                             "customer": _sku(d.get("customer")) if mk["customer"] else "",
                             "customer_name": str(d.get("customer_name") or "").strip() if mk["customer"] else "",
                             "category": str(d["category"] or ""), "subbrand": str(d["subbrand"] or ""),
                             "month": str(d["month"] or ""), "qty": float(row[nd] or 0) if len(row) > nd else 0.0,
                             "sku": _sku(d["sku"]), "upc": _sku(d.get("upc"))})
        if len(recs) != total:
            raise AeraError(f"{R['nombre']}: {len(recs):,} rows arrived and Aera announced {total:,}")
        out[kind] = pd.DataFrame(recs, columns=ROW_COLS)
    return out["orders"], out["forecast"]


# ── mapping (order sub-brand -> forecast sub-brand) ──────────────────────────
def seed_pairs() -> list[tuple[str, str, str]]:
    if not os.path.exists(SEED_CSV):
        return []
    with open(SEED_CSV, encoding="utf-8-sig", newline="") as f:
        return [(r[0].strip(), r[1].strip(), (r[2].strip() if len(r) > 2 else "") or "initial seed")
                for r in csv.reader(f, delimiter=";") if len(r) >= 2 and r[0].strip().lower() != "order_subbrand"]


def manual_pairs() -> pd.DataFrame:
    """Current manual equivalences (latest event per pair, not deleted)."""
    cols = ["pair_id", "order_subbrand", "forecast_subbrand", "notes", "event_by", "event_ts"]
    if not table_exists(T_MAPPING):
        return pd.DataFrame(columns=cols)
    df = _run(f"""
        SELECT pair_id, order_subbrand, forecast_subbrand, notes, event_by, event_ts FROM (
          SELECT *, ROW_NUMBER() OVER (PARTITION BY pair_id ORDER BY event_ts DESC) rn FROM {_t(T_MAPPING)})
        WHERE rn = 1 AND deleted = 0 ORDER BY order_subbrand""")
    return df[cols]


def mapping_pairs() -> list[tuple[str, str]]:
    """Manual pairs first (they win the VLOOKUP), then the seed."""
    man = manual_pairs()
    return [(o, f) for o, f in zip(man["order_subbrand"], man["forecast_subbrand"])] + [(o, f) for o, f, _ in seed_pairs()]


def save_mapping(order_sb: str, fc_sb: str, notes: str, author: str, pair_id: Optional[str] = None, deleted: bool = False):
    _append(pd.DataFrame([{"pair_id": pair_id or uuid.uuid4().hex[:12], "event_ts": dt.datetime.utcnow(), "event_by": author,
                           "order_subbrand": order_sb.strip(), "forecast_subbrand": fc_sb.strip(), "notes": notes,
                           "deleted": 1 if deleted else 0}]), T_MAPPING, MAPPING_TYPES)


def material_map() -> dict[str, str]:
    """SKU -> forecast sub-brand/size, from the whole adjfc_raw (the live material master)."""
    df = _run(f"""
        SELECT CAST(Material_Number AS STRING) sku,
               ANY_VALUE(CONCAT(COALESCE(Sub_Brand_Long_Description, 'Not Set'), '-',
                                FORMAT('%g', COALESCE(SAFE_CAST(Volume AS FLOAT64), 0)))) sb
        FROM {_t('adjfc_raw')} WHERE Material_Number IS NOT NULL GROUP BY 1""")
    return {str(k): str(v) for k, v in zip(df["sku"], df["sb"]) if v and not str(v).startswith("Not Set")}


class MappingIndex:
    def __init__(self, pairs, mat_map: Optional[dict] = None, forecast: Optional[pd.DataFrame] = None):
        self.fwd, self.rev = {}, {}
        for o, f in pairs:
            if not o or not f:
                continue
            k = cf(o)
            if k not in self.fwd:          # VLOOKUP: the first pair wins
                self.fwd[k] = f
            self.rev.setdefault(cf(f), [])
            if o not in self.rev[cf(f)]:
                self.rev[cf(f)].append(o)
        self.mat = dict(mat_map or {})
        if forecast is not None and len(forecast):       # the cycle's own SKUs first
            for sku, sb in zip(forecast["sku"], forecast["subbrand"]):
                if sku and sku != "Not Set" and sb and not sb.startswith("Not Set"):
                    self.mat.setdefault(str(sku), str(sb))
        self.known_fc = set(cf(v) for v in self.mat.values())
        self.via = {}

    def to_forecast(self, order_sb: str, sku: str = "") -> Optional[str]:
        if sku and str(sku) in self.mat:
            self.via[cf(order_sb)] = "SKU"
            return self.mat[str(sku)]
        f = self.fwd.get(cf(order_sb))
        if f is not None:
            self.via[cf(order_sb)] = "equivalence"
        return f

    def forecast_known(self, fc_sb: str) -> bool:
        return cf(fc_sb) in self.rev or cf(fc_sb) in self.known_fc


# ── matching engine (port of dashboard_core.compute) ─────────────────────────
def item_key_c(r: dict) -> str:
    return "|".join(cf(r.get(k, "")) for k in ("subsegment", "country", "customer", "subbrand", "sku", "month"))


def item_key_f(r: dict) -> str:
    return "|".join(cf(r.get(k, "")) for k in ("subsegment", "country", "customer", "subbrand", "month"))


def compute(orders: pd.DataFrame, forecast: pd.DataFrame, mp: MappingIndex,
            threshold: float = DEFAULT_THRESHOLD) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(comparison, fvo): one comparison row per order row, one fvo row per
    (sub-segment, country, customer, forecast sub-brand, month) of the forecast."""
    o_recs = orders.to_dict("records")
    f_recs = forecast.to_dict("records")

    def ent(r):
        return (cf(r["subsegment"]), cf(r["country"]), cf(r.get("customer", "")))

    ord_agg: dict = {}
    for o in o_recs:
        k = ent(o) + (cf(o["subbrand"]), cf(o["month"]))
        ord_agg[k] = ord_agg.get(k, 0.0) + float(o["qty"])
    fc_agg, fc_skus = {}, {}
    for f in f_recs:
        k = ent(f) + (cf(f["subbrand"]), cf(f["month"]))
        fc_agg[k] = fc_agg.get(k, 0.0) + float(f["qty"])
        if f["sku"] and f["sku"] != "Not Set":
            fc_skus.setdefault(k, [])
            if f["sku"] not in fc_skus[k]:
                fc_skus[k].append(f["sku"])
    ord_by_fc, ord_names = {}, {}
    for o in o_recs:
        fsb = mp.to_forecast(o["subbrand"], o["sku"])
        if fsb is None:
            continue
        k = ent(o) + (cf(fsb), cf(o["month"]))
        ord_by_fc[k] = ord_by_fc.get(k, 0.0) + float(o["qty"])
        ord_names.setdefault(cf(fsb), [])
        if o["subbrand"] not in ord_names[cf(fsb)]:
            ord_names[cf(fsb)].append(o["subbrand"])

    comp = []
    for i, o in enumerate(o_recs):
        fsb = mp.to_forecast(o["subbrand"], o["sku"])
        total = ord_agg[ent(o) + (cf(o["subbrand"]), cf(o["month"]))]
        row = {"idx": i, "subsegment": o["subsegment"], "country": o["country"], "customer": o.get("customer", ""),
               "customer_name": o.get("customer_name", ""), "category": o["category"], "subbrand": o["subbrand"],
               "sku": o["sku"], "upc": o.get("upc", ""), "month": o["month"], "fc_subbrand": fsb, "order_qty": total,
               "fc_qty": np.nan, "diff": np.nan, "diff_pct": np.nan, "fc_skus": "", "flag": "", "flag_sku": ""}
        if fsb is None:
            row["flag"] = row["flag_sku"] = "SIN_MAPEO"
        else:
            k = ent(o) + (cf(fsb), cf(o["month"]))
            fq, skus = fc_agg.get(k, 0.0), fc_skus.get(k, [])
            row["fc_qty"], row["fc_skus"], row["diff"] = fq, ", ".join(skus), total - fq
            if fq != 0:
                row["diff_pct"] = abs((total - fq) / fq)
            row["flag"] = "SIN_FORECAST" if fq == 0 else ("REVISAR" if row["diff_pct"] > threshold else "OK")
            row["flag_sku"] = ("SIN_FORECAST" if not skus else
                               ("SKU_OK" if cf(o["sku"]) in [cf(s) for s in skus] else "SKU_DISTINTO"))
        row["key"] = item_key_c(row)
        comp.append(row)

    fvo, seen = [], set()
    for f in f_recs:
        k = ent(f) + (cf(f["subbrand"]), cf(f["month"]))
        if k in seen:
            continue
        seen.add(k)
        g, h = fc_agg[k], ord_by_fc.get(k, 0.0)
        names = list(mp.rev.get(cf(f["subbrand"]), [])) + [n for n in ord_names.get(cf(f["subbrand"]), [])
                                                             if n not in mp.rev.get(cf(f["subbrand"]), [])]
        r = {"idx": len(fvo), "subsegment": f["subsegment"], "country": f["country"], "customer": f.get("customer", ""),
             "customer_name": f.get("customer_name", ""), "category": f["category"], "subbrand": f["subbrand"],
             "month": f["month"], "fc_qty": g, "order_qty": h, "order_subbrands": ", ".join(names),
             "diff": g - h, "diff_pct": (abs((g - h) / g) if g != 0 else np.nan), "flag": "",
             "fc_skus": ", ".join(fc_skus.get(k, []))}
        if not mp.forecast_known(f["subbrand"]):
            r["flag"] = "SIN_MAPEO"
        elif g == 0:
            r["flag"] = "VACIO"
        elif h == 0:
            r["flag"] = "SIN_ORDEN"
        elif r["diff_pct"] > threshold:
            r["flag"] = "REVISAR"
        else:
            r["flag"] = "OK"
        r["key"] = item_key_f(r)
        fvo.append(r)
    return pd.DataFrame(comp), pd.DataFrame(fvo)


# ── actions (append-only events) ─────────────────────────────────────────────
def actions_current(mk_code: str) -> pd.DataFrame:
    """Latest event per action of the market (voided ones included; filter on `voided`)."""
    if not table_exists(T_ACTIONS):
        return pd.DataFrame(columns=list(ACTION_TYPES) + ["n_events", "first_ts"])
    df = _run(f"""
        SELECT * EXCEPT(rn) FROM (
          SELECT *, ROW_NUMBER() OVER (PARTITION BY action_id ORDER BY event_ts DESC) rn,
                 COUNT(*) OVER (PARTITION BY action_id) n_events, MIN(event_ts) OVER (PARTITION BY action_id) first_ts
          FROM {_t(T_ACTIONS)} WHERE market = @m)
        WHERE rn = 1 ORDER BY action_date DESC, event_ts DESC""", {"m": mk_code})
    for c in ("comment", "customer", "customer_name", "fc_subbrand", "flag_at_time", "flag_sku_at_time", "author", "cycle_id"):
        df[c] = df[c].fillna("").astype(str)
    df["action_date"] = pd.to_datetime(df["action_date"]).dt.date
    df["cycle_date"] = pd.to_datetime(df["cycle_date"]).dt.date
    return df


def add_actions(mk_code: str, items: list[dict], direction: str, status: str, comment: str, action_date: dt.date,
                important: bool, author: str, cycle_id: str, cycle_date: dt.date) -> list[str]:
    """One action per selected row (Enrique's bulk '✓ Done' / 'Log action')."""
    if status not in STATUS_LABEL:
        raise ValueError(f"Invalid status: {status}")
    now, recs, ids = dt.datetime.utcnow(), [], []
    for it in items:
        aid = uuid.uuid4().hex[:16]
        ids.append(aid)
        rec = {"subsegment": it.get("subsegment", ""), "country": it.get("country", ""), "customer": it.get("customer") or "",
               "subbrand": it.get("subbrand", ""), "sku": it.get("sku", "") if direction == "C" else "", "month": it.get("month", "")}
        recs.append({"action_id": aid, "event_ts": now, "event_by": author, "market": mk_code, "direction": direction,
                     "item_key": item_key_c(rec) if direction == "C" else item_key_f(rec), "cycle_id": cycle_id,
                     "cycle_date": cycle_date, **rec, "customer_name": it.get("customer_name") or "",
                     "fc_subbrand": (it.get("fc_subbrand") or "") if direction == "C" else it.get("subbrand", ""),
                     "status": status, "comment": comment or "", "action_date": action_date, "important": 1 if important else 0,
                     "order_qty": it.get("order_qty"), "fcst_qty": it.get("fc_qty"), "diff_pct": it.get("diff_pct"),
                     "flag_at_time": it.get("flag", ""), "flag_sku_at_time": it.get("flag_sku", ""), "author": author,
                     "origin": "streamlit", "voided": 0})
    _append(pd.DataFrame(recs), T_ACTIONS, ACTION_TYPES)
    return ids


def amend_action(current: pd.Series, changes: dict, who: str):
    """A new event for an existing action (edit, void or restore)."""
    rec = {k: current.get(k) for k in ACTION_TYPES}
    rec.update({k: v for k, v in changes.items() if k in ACTION_TYPES})
    rec["event_ts"], rec["event_by"] = dt.datetime.utcnow(), who
    _append(pd.DataFrame([rec]), T_ACTIONS, ACTION_TYPES)


def last_actions(acts: pd.DataFrame, upto_cycle_date: Optional[dt.date] = None) -> tuple[dict, dict]:
    """Latest live action per (direction, item_key) and how many there are —
    only actions of cycles up to `upto_cycle_date` when viewing an old cycle."""
    a = acts[acts["voided"] == 0] if len(acts) else acts
    if upto_cycle_date is not None and len(a):
        a = a[(a["cycle_date"].isna()) | (a["cycle_date"] <= upto_cycle_date)]
    a = a.sort_values(["action_date", "event_ts"])
    last, count = {}, {}
    for r in a.to_dict("records"):
        k = (r["direction"], r["item_key"])
        last[k] = r
        count[k] = count.get(k, 0) + 1
    return last, count


# ── a cycle's view (port of dashboard_core.build_view) ───────────────────────
def build_view(mk: dict, cycle: dict, orders: pd.DataFrame, forecast: pd.DataFrame, acts: pd.DataFrame,
               mp: MappingIndex, threshold: float, subsegs: Optional[list[str]] = None,
               cats: Optional[list[str]] = None) -> dict:
    comp, fvo = compute(orders, forecast, mp, threshold)
    cycle_date = pd.to_datetime(cycle["cycle_date"]).date()
    cid = str(cycle["cycle_id"])
    if subsegs:
        keep = {cf(x) for x in subsegs}
        comp = comp[comp["subsegment"].map(cf).isin(keep)].reset_index(drop=True)
        fvo = fvo[fvo["subsegment"].map(cf).isin(keep)].reset_index(drop=True)
    last, count = last_actions(acts, cycle_date)
    live = acts[acts["voided"] == 0] if len(acts) else acts
    month_tag = f"{cycle_date:%Y-%m}"
    acted = set()
    if len(live):
        same_month = live[live["cycle_date"].map(lambda d: f"{d:%Y-%m}" if pd.notna(d) else "") == month_tag]
        acted = set(zip(same_month["direction"], same_month["item_key"]))

    def decorate(df: pd.DataFrame, direction: str, open_flags: tuple) -> pd.DataFrame:
        rows = df.to_dict("records")
        for r in rows:
            k = (direction, r["key"])
            la = last.get(k)
            r["n_actions"] = count.get(k, 0)
            r["acted_month"] = k in acted
            r["last_status"] = STATUS_LABEL.get(la["status"], la["status"]) if la else ""
            r["last_comment"] = la["comment"] if la else ""
            r["last_date"] = la["action_date"] if la else None
            r["last_author"] = la["author"] if la else ""
            r["last_cycle"] = la["cycle_date"] if la else None
            r["last_id"] = la["action_id"] if la else ""
            r["last_important"] = bool(la and la.get("important"))
            is_open = r["flag"] in open_flags
            if direction == "F" and r["flag"] == "SIN_MAPEO" and not r["fc_qty"]:
                is_open = False
            in_cycle = bool(la and str(la["cycle_id"]) == cid)
            closed_now = in_cycle and STATUS_CLOSES.get(la["status"], True)
            r["pending"] = bool(is_open and not closed_now)
            r["verif"] = ""
            if la and str(la["cycle_id"]) != cid and la["status"] in CLOSING:
                r["verif"] = "persists" if is_open else "verified"
        return pd.DataFrame(rows)

    comp = decorate(comp, "C", OPEN_FLAGS_C) if len(comp) else comp
    fvo = decorate(fvo, "F", OPEN_FLAGS_F) if len(fvo) else fvo
    for df in (comp, fvo):
        if len(df):
            df["cat"] = [norm_cat(c) or CAT_SIN for c in df["category"]]
            df["cat_label"] = df["cat"].map(cat_label)
            df["flag_label"] = df["flag"].map(lambda f: FLAG_LABEL.get(f, f))
    if "flag_sku" in comp.columns and len(comp):
        comp["flag_sku_label"] = comp["flag_sku"].map(lambda f: FLAG_LABEL.get(f, f))
    cat_summary = []
    for c in CAT_ORDER + sorted({*(comp["cat"] if len(comp) else []), *(fvo["cat"] if len(fvo) else [])} - set(CAT_ORDER)):
        n_c = int((comp["cat"] == c).sum()) if len(comp) else 0
        n_f = int((fvo["cat"] == c).sum()) if len(fvo) else 0
        if n_c or n_f:
            pend = (int(comp[comp["cat"] == c]["pending"].sum()) if len(comp) else 0) + \
                   (int(fvo[fvo["cat"] == c]["pending"].sum()) if len(fvo) else 0)
            cat_summary.append({"Category": cat_label(c), "Order rows": n_c, "Forecast rows": n_f, "Pending": pend})
    if cats:
        cs = set(cats)
        comp = comp[comp["cat"].isin(cs)].reset_index(drop=True) if len(comp) else comp
        fvo = fvo[fvo["cat"].isin(cs)].reset_index(drop=True) if len(fvo) else fvo

    def cnt(df, flag):
        return int((df["flag"] == flag).sum()) if len(df) else 0

    acts_cycle = 0
    if len(live):
        same = live[live["cycle_date"].map(lambda d: f"{d:%Y-%m}" if pd.notna(d) else "") == month_tag]
        if subsegs:
            same = same[same["subsegment"].map(cf).isin({cf(x) for x in subsegs})]
        acts_cycle = len(same)
    kpis = {
        "orders": len(comp), "c_revisar": cnt(comp, "REVISAR"), "c_sin_forecast": cnt(comp, "SIN_FORECAST"),
        "c_sin_mapeo": cnt(comp, "SIN_MAPEO"), "c_ok": cnt(comp, "OK"),
        "c_sku_distinto": int((comp["flag_sku"] == "SKU_DISTINTO").sum()) if len(comp) else 0,
        "c_pending": int(comp["pending"].sum()) if len(comp) else 0,
        "f_revisar": cnt(fvo, "REVISAR"), "f_sin_orden": cnt(fvo, "SIN_ORDEN"), "f_sin_mapeo": cnt(fvo, "SIN_MAPEO"),
        "f_ok": cnt(fvo, "OK"), "f_pending": int(fvo["pending"].sum()) if len(fvo) else 0,
        "actions_cycle": acts_cycle,
        "persists": int((comp["verif"] == "persists").sum() if len(comp) else 0) + int((fvo["verif"] == "persists").sum() if len(fvo) else 0),
        "verified": int((comp["verif"] == "verified").sum() if len(comp) else 0) + int((fvo["verif"] == "verified").sum() if len(fvo) else 0),
    }
    return {"comparison": comp, "fvo": fvo, "kpis": kpis, "cat_summary": pd.DataFrame(cat_summary), "threshold": threshold}


# ── action log export ────────────────────────────────────────────────────────
LOG_COLUMNS = [
    ("action_date", "Action date"), ("cycle_date", "Cycle"), ("direction", "Type"), ("subsegment", "Sub-segment"),
    ("country", "Country"), ("customer", "Customer no."), ("customer_name", "Customer name"), ("subbrand", "SubBrand"),
    ("fc_subbrand", "Forecast SubBrand"), ("sku", "SKU"), ("month", "Month"), ("flag_at_time", "Flag then"),
    ("order_qty", "Orders 9LC (when logged)"), ("fcst_qty", "Previous forecast (before the action)"),
    ("fc_now", "Current forecast (latest cycle)"), ("fc_delta", "Forecast change (current - previous)"),
    ("fc_now_date", "Current data of day"), ("diff_pct", "Diff % (when logged)"), ("status_label", "Status"),
    ("comment", "Comment"), ("important", "Important"), ("author", "Author"), ("origin", "Origin"), ("action_id", "ID"),
]


def attach_current_forecast(rows: pd.DataFrame, latest_forecast: pd.DataFrame, latest_date) -> pd.DataFrame:
    """Current forecast of each action's item from the latest cycle (same
    sub-segment, country, customer, forecast sub-brand and month)."""
    rows = rows.copy()
    agg: dict = {}
    for r in latest_forecast.to_dict("records"):
        k = (cf(r["subsegment"]), cf(r["country"]), cf(r["customer"]), cf(r["subbrand"]), cf(r["month"]))
        agg[k] = agg.get(k, 0.0) + float(r["qty"])
    now, delta = [], []
    for r in rows.to_dict("records"):
        fb = r.get("fc_subbrand") or (r["subbrand"] if r["direction"] == "F" else "")
        k = (cf(r["subsegment"]), cf(r["country"]), cf(r["customer"]), cf(fb), cf(r["month"]))
        v = agg.get(k) if fb else None
        now.append(v)
        delta.append((v - r["fcst_qty"]) if (v is not None and r.get("fcst_qty") is not None and not pd.isna(r.get("fcst_qty"))) else None)
    rows["fc_now"], rows["fc_delta"], rows["fc_now_date"] = now, delta, str(latest_date or "")
    return rows


def log_xlsx(rows: pd.DataFrame, meta: dict) -> bytes:
    df = rows.copy()
    df["direction"] = df["direction"].map({"C": "Order → Forecast", "F": "Forecast → Order"}).fillna(df["direction"])
    df["status_label"] = df["status"].map(lambda s: STATUS_LABEL.get(s, s))
    df["important"] = df["important"].map(lambda v: "Yes" if v else "")
    out = pd.DataFrame({lbl: (df[col] if col in df.columns else "") for col, lbl in LOG_COLUMNS})
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        pd.DataFrame([meta]).T.reset_index().rename(columns={"index": "Filter", 0: "Value"}).to_excel(xw, sheet_name="Export", index=False)
        out.to_excel(xw, sheet_name="Action log", index=False)
    return buf.getvalue()


# ── evolution of one group across cycles ─────────────────────────────────────
def evolution(mk: dict, cycles: list[dict], rows_of: Callable[[str], tuple], acts: pd.DataFrame, mp: MappingIndex,
              country: str, q: str, subsegs: Optional[list[str]] = None, max_cycles: int = 12) -> list[dict]:
    """Groups (sub-segment, country, customer, canonical sub-brand) matching the
    search, with a month x cycle matrix (orders / forecast / flag) and their
    actions — Enrique's Evolution tab."""
    terms = [t for t in cf(q).split() if t]
    ccf = cf(country)
    ssset = {cf(x) for x in subsegs} if subsegs else None

    def hit(r, *texts):
        if ssset is not None and cf(r.get("subsegment")) not in ssset:
            return False
        if ccf and cf(r.get("country")) != ccf:
            return False
        hay = cf(" ".join(str(t or "") for t in texts + (r.get("customer"), r.get("customer_name"))))
        return all(t in hay for t in terms)

    def canon(direction, sb):
        if direction == "F":
            rev = mp.rev.get(cf(sb))
            if rev:
                return cf(rev[0])
        return cf(sb)

    groups: dict = {}
    cyc_sorted = sorted(cycles, key=lambda c: (str(c["cycle_date"]), str(c["snapshot_at"])))[-max_cycles:]
    for cyc in cyc_sorted:
        o, f = rows_of(str(cyc["cycle_id"]))
        comp, fvo = compute(o, f, mp, float(cyc.get("threshold") or DEFAULT_THRESHOLD))
        cid = str(cyc["cycle_id"])
        for r in (comp.to_dict("records") if len(comp) else []):
            if hit(r, r["subbrand"], r.get("fc_subbrand"), r["sku"], r.get("fc_skus")):
                k = (cf(r["subsegment"]), cf(r["country"]), cf(r["customer"]), canon("C", r["subbrand"]))
                g = groups.setdefault(k, {"subsegment": r["subsegment"], "country": r["country"], "customer": r["customer"],
                                          "customer_name": r["customer_name"], "subbrand": r["subbrand"],
                                          "fc_subbrand": r.get("fc_subbrand") or "", "cells": {}, "actions": []})
                g["cells"][("C", r["month"], r["sku"], cid)] = (r["order_qty"], r["fc_qty"], r["flag"])
        for r in (fvo.to_dict("records") if len(fvo) else []):
            if r["flag"] == "VACIO":
                continue
            if hit(r, r["subbrand"], r.get("order_subbrands"), r.get("fc_skus")):
                k = (cf(r["subsegment"]), cf(r["country"]), cf(r["customer"]), canon("F", r["subbrand"]))
                g = groups.setdefault(k, {"subsegment": r["subsegment"], "country": r["country"], "customer": r["customer"],
                                          "customer_name": r["customer_name"],
                                          "subbrand": (mp.rev.get(cf(r["subbrand"])) or [r["subbrand"]])[0],
                                          "fc_subbrand": r["subbrand"], "cells": {}, "actions": []})
                g["fc_subbrand"] = g["fc_subbrand"] or r["subbrand"]
                g["cells"][("F", r["month"], "", cid)] = (r["order_qty"], r["fc_qty"], r["flag"])
    live = acts[acts["voided"] == 0] if len(acts) else acts
    for a in (live.to_dict("records") if len(live) else []):
        if hit(a, a["subbrand"], a["sku"], a.get("fc_subbrand")):
            k = (cf(a["subsegment"]), cf(a["country"]), cf(a["customer"]), canon(a["direction"], a["subbrand"]))
            g = groups.get(k)
            if g is not None:
                g["actions"].append(a)
    out = []
    cmap = {str(c["cycle_id"]): c for c in cyc_sorted}
    for g in groups.values():
        cells = g.pop("cells")
        cids = [c for c in cmap if any(k[3] == c for k in cells)]
        rows = {}
        for (d, month, sku, cid), v in cells.items():
            o, f, flag = v
            pct = (abs((o - f) / f) if f else None) if f is not None else None
            rows.setdefault((d, month, sku), {})[cid] = {"order_qty": o, "fc_qty": f, "flag": flag, "diff_pct": pct}
        g["rows"] = [{"direction": d, "month": month, "sku": sku, "cells": byc}
                     for (d, month, sku), byc in sorted(rows.items(), key=lambda kv: (kv[0][0], month_sort(kv[0][1]), kv[0][2]))]
        g["cycles"] = [{"cycle_id": c, "cycle_date": cmap[c]["cycle_date"], "source": cmap[c].get("source", "")} for c in cids]
        table = []
        for r in g["rows"]:
            rec = {"Type": "Order → Forecast" if r["direction"] == "C" else "Forecast → Order", "Month": r["month"], "SKU": r["sku"]}
            for cid in cids:
                v = r["cells"].get(cid)
                rec[f"{pd.to_datetime(cmap[cid]['cycle_date']):%d %b}"] = (
                    "" if v is None else f"{v['order_qty']:,.0f} / {v['fc_qty']:,.0f} · {FLAG_LABEL.get(v['flag'], v['flag'])}")
            table.append(rec)
        g["table"] = pd.DataFrame(table)
        g["n_actions"] = len(g["actions"])
        g["n_notes"] = sum(1 for a in g["actions"] if a.get("comment"))
        g["n_important"] = sum(1 for a in g["actions"] if a.get("important"))
        out.append(g)
    out.sort(key=lambda g: (-(g["n_actions"] > 0), g["subsegment"], g["country"], g["customer_name"], g["subbrand"]))
    return out
