"""
NMI Updater — data layer and engine for the Streamlit page (pages/5_NMI_Updater.py).

A port of Enrique's local "NMI Updater" (Compartir_NMI_Updater, Dec 2026:
nmi_core.py / servidor_nmi.py / aera_fuente.py) onto BigQuery, so the NMI list
is ONE shared registry instead of a registro_nmi.json on each PC, and the
numbers come from the nightly pipeline tables (or an on-demand Aera pull).

What an NMI is here: a New Market Input (a SKU launched in a market) that the
planners track per group (EMEA IMC, EMEA Develop, EMEA Enterprise, EMEA GTR,
APAC GTR, APAC IMC). For each one the tool builds a 24-month vector
(Jan y0 .. Dec y0+1): closed months from Order History, the current month
onwards from Adj Forecast, or a manual volume while the NMI is still "pending"
(not in Adj Forecast yet). Alerts, YTD/YTG totals and the VP-format Excel per
group follow his rules unchanged.

Storage (free-tier sandbox: load jobs only, no DML)
  * `nmi_events`     append-only registry events: entity 'nmi' | 'excluded' |
                     'setting', key, payload (JSON), deleted, event_ts, event_by.
                     Current state = latest event per (entity, key).
  * `nmi_aera_data`  cache of an "Update from Aera" pull (his two ZZZZZ reports,
                     kinds fc / od / cat_fc / cat_od), WRITE_TRUNCATE.
  * `nmi_aera_meta`  one row: when / who / how many rows.
Numbers: the page reads whichever is fresher — the pipeline tables adjfc_raw +
order_history_raw (loaded nightly; they hold every registry SKU, orders back to
Jan 2024) or the last Aera pull.

The NMI record keeps Enrique's field names (grupo, pais, sku, alias, tipo,
nombre, tamano, estado, motivo, motivo_texto, nota, manual, lanz_tbd,
pais_aera, id, alta) so his registro_nmi.json seeds the table unchanged.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

import pandas as pd

sys_dir = os.path.dirname(os.path.abspath(__file__))
if sys_dir not in sys.path:
    sys.path.insert(0, sys_dir)
from prework_queries import _client, GCP_PROJECT, DATASET  # noqa: E402
from ovf_data import _t, _run, _append, _cast, table_exists, AeraSession, AeraError, _EXISTS  # noqa: E402

T_EVENTS, T_DATA, T_META = "nmi_events", "nmi_aera_data", "nmi_aera_meta"
ASSETS = os.path.join(sys_dir, "assets")
SEED_JSON = os.path.join(ASSETS, "nmi_registry_seed.json")
REPORTS_JSON = os.path.join(ASSETS, "nmi_aera_reports.json")

MESES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
MOTIVOS = ['Missing SKU', 'RunStat pending', 'Other']
MOTIVOS_QUITAR = ['SKU update (replaces an old code)', 'Core product / with history', 'Error / not an NMI', 'Other']
TIPOS = ['NMI', 'CAL26']
ESTADOS = ['en_forecast', 'pendiente']
STATUS_LABEL = {'en_forecast': 'In forecast', 'pendiente': 'Pending'}

EVENT_TYPES = {"entity": str, "key": str, "payload": str, "deleted": int, "event_ts": "ts", "event_by": str}
DATA_TYPES = {"kind": str, "subseg": str, "country": str, "category": str, "material": str, "matdesc": str,
              "subbrand": str, "volume": str, "month": str, "year": str, "qty": float, "fetched_at": "ts"}
META_TYPES = {"fetched_at": "ts", "fetched_by": str, "n_fc": int, "n_od": int, "n_cat_fc": int, "n_cat_od": int, "note": str}


# ═════════════════════════════════════════════════════════════════ dates / cycle
def parse_my(s):
    """'Jan 2026' -> (2026, 1)"""
    m = re.match(r'^\s*([A-Za-z]{3})\w*\s+(\d{4})\s*$', s or '')
    if not m or m.group(1).capitalize() not in MESES:
        return None
    return int(m.group(2)), MESES.index(m.group(1).capitalize()) + 1


def ym_key(y, m):
    return '%d-%02d' % (y, m)


def ciclo(reg, hoy=None):
    """The cycle: first year y0, number of actual months of y0, last closed month (his rule: the month before today,
    unless fixed in the registry)."""
    hoy = hoy or dt.date.today()
    c = (reg.get('ciclo') or {})
    ult = c.get('ultimo_cerrado')
    if ult:
        y, m = int(ult[:4]), int(ult[5:7])
    else:
        y, m = (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)
    y0 = c.get('anio_inicio') or y
    n_act = max(0, min(12, (m if y == y0 else (12 if y > y0 else 0))))
    if y > y0 + 1:
        n_act = 12
    meses = [(y0 + i // 12, i % 12 + 1) for i in range(24)]
    return {'y0': y0, 'n_actual': n_act, 'ultimo_cerrado': ym_key(y, m), 'auto': not ult,
            'meses': [{'y': a, 'm': b, 'label': '%s-%02d' % (MESES[b - 1], a % 100)} for a, b in meses]}


# ═════════════════════════════════════════════════════════════════ registry (events)
def _seed() -> dict:
    with open(SEED_JSON, encoding='utf-8') as f:
        return json.load(f)


def empty_registry() -> dict:
    s = _seed()
    return {'version': 2, 'grupos': s['grupos'], 'ciclo': {'ultimo_cerrado': None, 'anio_inicio': None}, 'notas': {},
            'nmis': [], 'excluidos': [], 'opciones': {}, 'auto_normalizados': None, 'auto_check': {}}


def load_registry() -> dict:
    """Enrique's registro dict rebuilt from the latest event per (entity, key)."""
    reg = empty_registry()
    if not table_exists(T_EVENTS):
        return reg
    df = _run(f"""SELECT entity, key, payload, deleted, event_ts, event_by FROM {_t(T_EVENTS)}
                  QUALIFY ROW_NUMBER() OVER (PARTITION BY entity, key ORDER BY event_ts DESC) = 1""")
    for r in df.itertuples():
        if int(r.deleted or 0):
            continue
        p = json.loads(r.payload) if r.payload else {}
        if r.entity == 'nmi':
            p.setdefault('alias', []); p.setdefault('manual', {})
            reg['nmis'].append(p)
        elif r.entity == 'excluded':
            reg['excluidos'].append(p)
        elif r.entity == 'setting':
            if r.key in ('ciclo', 'notas', 'opciones', 'auto_normalizados', 'grupos', 'auto_check'):
                reg[r.key] = p
    reg['nmis'].sort(key=lambda n: (n.get('grupo', ''), n.get('pais', ''), n.get('tipo', ''), n.get('alta', ''), n.get('nombre', '')))
    reg['excluidos'].sort(key=lambda e: (e.get('grupo', ''), e.get('pais', ''), e.get('sku', '')))
    return reg


def registry_count() -> int:
    if not table_exists(T_EVENTS):
        return 0
    return int(_run(f"SELECT COUNT(*) n FROM {_t(T_EVENTS)}")["n"].iloc[0])


def _events(rows: list, by: str):
    """rows = [(entity, key, payload_dict, deleted)] -> one load job."""
    now = dt.datetime.utcnow()
    df = pd.DataFrame([{"entity": e, "key": k, "payload": json.dumps(p, ensure_ascii=False), "deleted": int(d),
                        "event_ts": now, "event_by": by or "page"} for e, k, p, d in rows])
    _append(df, T_EVENTS, EVENT_TYPES)


def _excl_key(e: dict) -> str:
    return '%s|%s|%s' % (e.get('grupo', ''), e.get('pais', ''), e.get('sku', ''))


def seed_registry(by: str = "seed") -> int:
    """Loads Enrique's registro_nmi.json (17 Dec 2026 snapshot) into nmi_events — only when the table is empty."""
    if registry_count():
        return 0
    s = _seed()
    rows = [('nmi', n['id'], n, 0) for n in s['nmis']]
    rows += [('excluded', _excl_key(e), e, 0) for e in s.get('excluidos', [])]
    rows += [('setting', 'ciclo', s.get('ciclo') or {}, 0), ('setting', 'notas', s.get('notas') or {}, 0)]
    if s.get('opciones'):
        rows.append(('setting', 'opciones', s['opciones'], 0))
    _events(rows, by)
    return len(rows)


def save_setting(key: str, value, by: str):
    _events([('setting', key, value, 0)], by)


# ═════════════════════════════════════════════════════════════════ validation + edits (his rules)
def _s(x):
    return (x or '').strip()


def _tamano(x):
    if x in (None, ''):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        raise ValueError('Size (L) must be a number, e.g. 0.7')


def validar_nmi(reg, d, actual_id=None):
    """Normalises and validates an NMI; raises ValueError with a message for the user (Enrique's rules)."""
    n = {
        'grupo': _s(d.get('grupo')), 'pais': _s(d.get('pais')), 'sku': _s(d.get('sku')).upper(),
        'alias': [a.strip().upper() for a in (d.get('alias') or []) if a.strip()],
        'tipo': _s(d.get('tipo')) or 'NMI', 'nombre': _s(d.get('nombre')), 'tamano': _tamano(d.get('tamano')),
        'estado': _s(d.get('estado')) or 'en_forecast', 'motivo': _s(d.get('motivo')), 'motivo_texto': _s(d.get('motivo_texto')),
        'nota': _s(d.get('nota')), 'manual': {}, 'lanz_tbd': bool(d.get('lanz_tbd')),
    }
    if _s(d.get('pais_aera')):
        n['pais_aera'] = _s(d.get('pais_aera'))
    if n['grupo'] not in reg['grupos']:
        raise ValueError('Invalid group: %s' % n['grupo'])
    if not n['pais']:
        raise ValueError('Country is missing.')
    if n['tipo'] not in TIPOS:
        raise ValueError('Invalid type (NMI or CAL26).')
    if n['estado'] not in ESTADOS:
        raise ValueError('Invalid status.')
    if not n['nombre']:
        raise ValueError('Sub brand name (shown in the Excel) is missing.')
    if n['estado'] == 'en_forecast':
        if not n['sku']:
            raise ValueError('An NMI that is already in Adj Forecast needs its SKU.')
        n['motivo'] = n['motivo_texto'] = ''
        n['lanz_tbd'] = False
    else:
        if n['motivo'] not in MOTIVOS:
            raise ValueError('Choose why it is not in the forecast yet: %s.' % ', '.join(MOTIVOS))
        if n['motivo'] == 'Other' and not n['motivo_texto']:
            raise ValueError('With reason "Other" you must explain what it is.')
        if n['motivo'] == 'RunStat pending' and not n['sku']:
            raise ValueError('To run RunStat the product needs a SKU: if it has none yet, choose "Missing SKU".')
        if n['motivo'] == 'Missing SKU' and n['sku']:
            raise ValueError('If you already have the SKU, the reason cannot be "Missing SKU": choose "RunStat pending" or "Other".')
        for k, v in (d.get('manual') or {}).items():
            if not re.match(r'^\d{4}-\d{2}$', k):
                raise ValueError('Invalid month in manual volume: %s' % k)
            try:
                v = float(str(v).replace(',', '.'))
            except (TypeError, ValueError):
                raise ValueError('Manual volume is not a number in %s' % k)
            if v < 0:
                raise ValueError('Manual volume is negative in %s' % k)
            if v:
                n['manual'][k] = v
    if n['sku']:
        for o in reg['nmis']:
            if o['id'] != actual_id and o['grupo'] == n['grupo'] and o['pais'] == n['pais'] and o['sku'] == n['sku']:
                raise ValueError('%s is already in the list for %s / %s (%s).' % (n['sku'], n['grupo'], n['pais'], o['nombre']))
    return n


def add_nmi(reg, d, by) -> dict:
    n = validar_nmi(reg, d)
    n['id'] = uuid.uuid4().hex[:8]
    n['alta'] = dt.date.today().isoformat()
    rows = [('nmi', n['id'], n, 0)]
    for e in reg.get('excluidos', []):       # the person decided again: it leaves the excluded list
        if n['sku'] and e['grupo'] == n['grupo'] and e['pais'] == n['pais'] and e['sku'] == n['sku']:
            rows.append(('excluded', _excl_key(e), e, 1))
    _events(rows, by)
    reg['nmis'].append(n)
    return n


def update_nmi(reg, nid, d, by) -> dict:
    for i, o in enumerate(reg['nmis']):
        if o['id'] == nid:
            n = validar_nmi(reg, d, actual_id=nid)
            n['id'], n['alta'] = nid, o.get('alta', '')
            if 'pais_aera' not in d and o.get('pais_aera'):
                n['pais_aera'] = o['pais_aera']
            _events([('nmi', nid, n, 0)], by)
            reg['nmis'][i] = n
            return n
    raise ValueError('That NMI does not exist.')


def remove_nmi(reg, nid, motivo, texto, by) -> dict:
    for i, o in enumerate(reg['nmis']):
        if o['id'] == nid:
            if motivo not in MOTIVOS_QUITAR:
                raise ValueError('Choose why it is being removed.')
            if motivo == 'Other' and not _s(texto):
                raise ValueError('With reason "Other" you must explain what it is.')
            rows = [('nmi', nid, {}, 1)]
            if o['sku']:
                e = {'grupo': o['grupo'], 'pais': o['pais'], 'sku': o['sku'], 'nombre': o['nombre'],
                     'motivo': motivo, 'texto': _s(texto), 'fecha': dt.date.today().isoformat()}
                rows.append(('excluded', _excl_key(e), e, 0))
                reg.setdefault('excluidos', []).append(e)
            _events(rows, by)
            del reg['nmis'][i]
            return o
    raise ValueError('That NMI does not exist.')


def normalize_nmi(reg, nid, by) -> dict:
    """Pending -> normal (it is in Adj Forecast now): reads from Aera, manual volume dropped."""
    for o in reg['nmis']:
        if o['id'] == nid:
            if not o['sku']:
                raise ValueError('To switch it to normal it needs a SKU (edit it and enter one).')
            o.update(estado='en_forecast', motivo='', motivo_texto='', manual={}, lanz_tbd=False)
            _events([('nmi', nid, o, 0)], by)
            return o
    raise ValueError('That NMI does not exist.')


def restore_excluded(reg, grupo, pais, sku, by) -> dict:
    for e in reg.get('excluidos', []):
        if e['grupo'] == grupo and e['pais'] == pais and e['sku'] == sku:
            return add_nmi(reg, {'grupo': grupo, 'pais': pais, 'sku': sku, 'nombre': e.get('nombre') or sku,
                                 'tipo': 'NMI', 'estado': 'en_forecast'}, by)
    raise ValueError('It is not in the excluded list.')


def set_cycle(reg, ultimo_cerrado: Optional[str], by):
    ult = (ultimo_cerrado or '').strip() or None
    if ult and not re.match(r'^\d{4}-(0[1-9]|1[0-2])$', ult):
        raise ValueError('Format YYYY-MM, e.g. 2026-10')
    c = dict(reg.get('ciclo') or {})
    c['ultimo_cerrado'] = ult
    save_setting('ciclo', c, by)
    reg['ciclo'] = c


# ═════════════════════════════════════════════════════════════════ numbers: pipeline tables or Aera cache
def materiales_de_registro(reg):
    subs, mats = set(), set()
    for g in reg['grupos'].values():
        subs.update(g['subsegmentos'])
    for n in reg['nmis']:
        if n['sku']:
            mats.add(n['sku'])
        mats.update(n.get('alias', []))
    return sorted(subs), sorted(mats)


def pipeline_loaded_at() -> Optional[dt.datetime]:
    try:
        return _client().get_table(f"{GCP_PROJECT}.{DATASET}.adjfc_raw").modified.replace(tzinfo=None)
    except Exception:
        return None


def aera_meta() -> Optional[dict]:
    if not table_exists(T_META):
        return None
    df = _run(f"SELECT * FROM {_t(T_META)} ORDER BY fetched_at DESC LIMIT 1")
    if df.empty:
        return None
    r = df.iloc[0].to_dict()
    r['fetched_at'] = pd.to_datetime(r['fetched_at']).to_pydatetime().replace(tzinfo=None)
    return r


def data_source() -> dict:
    """Which numbers the page should use: the fresher of the nightly pipeline load and the last Aera pull."""
    p, a = pipeline_loaded_at(), aera_meta()
    if a and (p is None or a['fetched_at'] > p):
        return {'source': 'aera', 'at': a['fetched_at'], 'by': a.get('fetched_by', ''), 'meta': a}
    return {'source': 'pipeline', 'at': p, 'by': 'nightly pipeline', 'meta': {}}


def _frames_pipeline(subs: list, mats: list) -> dict:
    """The four datasets of his cache, straight from adjfc_raw / order_history_raw."""
    ds = f"`{GCP_PROJECT}.{DATASET}`"
    p = {"subs": subs, "mats": mats}
    fc = _run(f"""SELECT Sub_Segments subseg, Country_Name country, Category_Grouper_Description_Z category, Material_Number material,
                         '' matdesc, Sub_Brand_Long_Description subbrand, Volume volume, Month_Year month, SUM(Adjusted_FC) qty
                  FROM {ds}.adjfc_raw WHERE Sub_Segments IN UNNEST(@subs) AND Material_Number IN UNNEST(@mats)
                  GROUP BY 1,2,3,4,5,6,7,8""", p)
    od = _run(f"""SELECT Sub_Segments subseg, Country_Name country, Category_Grouper_Description_Z category, Material_Number material,
                         ANY_VALUE(Material_Long_Description) matdesc, Sub_Brand_Description subbrand, Volume volume, Month_Year month,
                         SUM(Order_Qty_9LC) qty
                  FROM {ds}.order_history_raw WHERE Sub_Segments IN UNNEST(@subs) AND Material_Number IN UNNEST(@mats)
                  GROUP BY 1,2,3,4,6,7,8""", p)
    cat_fc = _run(f"""SELECT Sub_Segments subseg, Country_Name country, Material_Number material, ANY_VALUE(Sub_Brand_Long_Description) matdesc,
                             ANY_VALUE(Sub_Brand_Long_Description) subbrand, ANY_VALUE(Volume) volume,
                             CAST(EXTRACT(YEAR FROM SAFE.PARSE_DATE('%b %Y', Month_Year)) AS STRING) year, SUM(Adjusted_FC) qty
                      FROM {ds}.adjfc_raw WHERE Sub_Segments IN UNNEST(@subs) AND SAFE.PARSE_DATE('%b %Y', Month_Year) IS NOT NULL
                      GROUP BY 1,2,3,7""", p)
    cat_od = _run(f"""SELECT Sub_Segments subseg, Country_Name country, Material_Number material, ANY_VALUE(Material_Long_Description) matdesc,
                             ANY_VALUE(Sub_Brand_Description) subbrand, ANY_VALUE(Volume) volume,
                             CAST(EXTRACT(YEAR FROM SAFE.PARSE_DATE('%b %Y', Month_Year)) AS STRING) year, SUM(Order_Qty_9LC) qty
                      FROM {ds}.order_history_raw WHERE Sub_Segments IN UNNEST(@subs) AND SAFE.PARSE_DATE('%b %Y', Month_Year) IS NOT NULL
                      GROUP BY 1,2,3,7""", p)
    return {'fc': fc, 'od': od, 'cat_fc': cat_fc, 'cat_od': cat_od}


def _frames_aera() -> dict:
    df = _run(f"SELECT * FROM {_t(T_DATA)}")
    return {k: df[df['kind'] == k].drop(columns=['kind', 'fetched_at']) for k in ('fc', 'od', 'cat_fc', 'cat_od')}


def load_data(reg, src: Optional[dict] = None) -> dict:
    """His cargar_datos(): fc/od[(subseg, country, material)][(y, m)] = 9L cases, descriptions, catalogue rows, meta."""
    src = src or data_source()
    subs, mats = materiales_de_registro(reg)
    frames = _frames_aera() if src['source'] == 'aera' else _frames_pipeline(subs, mats)
    d = {'fc': {}, 'od': {}, 'desc': {}, 'cat_fc': None, 'cat_od': None, 'existe': False,
         'meta': {'actualizado': src['at'].isoformat(timespec='seconds') if src['at'] else '', 'source': src['source'], 'by': src['by']}}
    for key in ('fc', 'od'):
        df = frames[key]
        if df is None or df.empty:
            continue
        d['existe'] = True
        for r in df.itertuples(index=False):
            ym = parse_my(r.month)
            if not ym:
                continue
            k = (r.subseg, r.country, str(r.material))
            d[key].setdefault(k, {})
            d[key][k][ym] = d[key][k].get(ym, 0.0) + float(r.qty or 0)
            if (r.matdesc or r.subbrand) and k not in d['desc']:
                d['desc'][k] = (r.matdesc or '', r.subbrand or '', str(r.volume or ''))
    for key in ('cat_fc', 'cat_od'):
        df = frames[key]
        d[key] = None if df is None else [{c: ('' if v is None else (v if c == 'qty' else str(v))) for c, v in row.items()}
                                          for row in df.to_dict('records')]
    return d


# ═════════════════════════════════════════════════════════════════ calculation (his, unchanged)
def _codes(n):
    return ([n['sku']] if n['sku'] else []) + list(n.get('alias', []))


def _suma(dic, reg, n):
    out = {}
    for ss in reg['grupos'][n['grupo']]['subsegmentos']:
        for c in _codes(n):
            for ym, q in dic.get((ss, n.get('pais_aera') or n['pais'], c), {}).items():
                out[ym] = out.get(ym, 0.0) + q
    return out


def _motivo_en(n):
    return {'Missing SKU': 'no SKU yet', 'RunStat pending': 'RunStat pending'}.get(n['motivo']) or ('pending: ' + n['motivo_texto'])


def nota_anio2(n, v2, y2):
    tot = sum(v2)
    if n['tipo'] == 'CAL26':
        return 'One-shot SKU — %d forecast is a system error (should be 0)' % y2 if tot > 0 else 'One-shot SKU — no %d forecast (correct)' % y2
    if n['estado'] == 'pendiente':
        if tot == 0:
            return 'New NMI — %s; launch projected from Apr %d (TBD)' % (_motivo_en(n), y2) if n.get('lanz_tbd') else 'New NMI — %s; no volume yet' % _motivo_en(n)
        return 'New NMI — manual volume (%s); replace with Adj Forecast when available' % _motivo_en(n)
    if tot == 0:
        return 'No %d forecast' % y2
    if tot < 50:
        return 'Launches/active in %d — negligible placeholder volume' % y2
    nz = [x for x in v2 if x > 0]
    if len(nz) >= 6:
        mean = sum(nz) / len(nz)
        sd = (sum((x - mean) ** 2 for x in nz) / len(nz)) ** 0.5
        if mean and sd / mean < 0.20:
            return 'Full-year %d forecast (flat run-rate)' % y2
    return 'Full-year %d forecast' % y2


def calcular(reg, datos, cyc=None):
    """One row per NMI with its 24-month vector and totals -> (rows, alerts)."""
    cyc = cyc or ciclo(reg)
    y0, na = cyc['y0'], cyc['n_actual']
    filas, avisos = [], []
    for n in reg['nmis']:
        od, fc = _suma(datos['od'], reg, n), _suma(datos['fc'], reg, n)
        v = [0.0] * 24
        for i in range(24):
            y, m = y0 + i // 12, i % 12 + 1
            if i < na:
                v[i] = od.get((y, m), 0.0)
            elif n['estado'] == 'pendiente':
                v[i] = float(n['manual'].get(ym_key(y, m), 0.0))
            else:
                v[i] = fc.get((y, m), 0.0)
        r = dict(n)
        r.update(v=v, ytd=sum(v[:na]), ytg=sum(v[na:12]), y1=sum(v[:12]), y2=sum(v[12:]), nota2027=nota_anio2(n, v[12:], y0 + 1))
        if r['tamano'] is None:
            for ss in reg['grupos'][n['grupo']]['subsegmentos']:
                dsc = datos['desc'].get((ss, n.get('pais_aera') or n['pais'], n['sku']))
                if dsc and dsc[2]:
                    try:
                        r['tamano'] = float(dsc[2])
                    except ValueError:
                        pass
        filas.append(r)
        base = {'id': n['id'], 'grupo': n['grupo'], 'pais': n['pais'], 'sku': n['sku'], 'nombre': n['nombre']}
        if datos['existe']:
            if n['tipo'] == 'CAL26' and r['y2'] > 0:
                avisos.append(dict(base, nivel='error', tipo='cal26_anio2', texto='CAL26 with %d forecast = %s cases: system error (should be 0). Fix it in Aera.' % (y0 + 1, format(round(r['y2']), ','))))
            if n['estado'] == 'en_forecast':
                if not any(od.values()) and not any(fc.values()):
                    alt = [c + 'EU' for c in _codes(n) if sum(_suma(datos['fc'], reg, dict(n, sku=c + 'EU', alias=[])).values()) or sum(_suma(datos['od'], reg, dict(n, sku=c + 'EU', alias=[])).values())]
                    extra = ' There is volume under code %s: add it as an alternate code.' % alt[0] if alt else ''
                    avisos.append(dict(base, nivel='aviso', tipo='sin_datos', texto='No data in Adj Forecast or in orders.' + extra + ' Is the SKU missing or RunStat pending? You can switch it to "pending".'))
                antes = sum(q for (y, m), q in od.items() if y < y0)
                if antes > 0 and n['tipo'] == 'NMI':
                    avisos.append(dict(base, nivel='aviso', tipo='historico', texto='Has %s cases of orders before %d: is it really an NMI, or a SKU update / core product?' % (format(round(antes), ','), y0)))
            else:
                if n['sku'] and (any(fc.get(k, 0) for k in fc if k >= (y0, na + 1))):
                    avisos.append(dict(base, nivel='info', tipo='ya_en_forecast', texto='Already in Adj Forecast (%s cases from the current month). You can switch it to normal and use the Aera data.' % format(round(sum(q for k, q in fc.items() if k >= (y0, na + 1))), ',')))
                if n['estado'] == 'pendiente' and not sum(n['manual'].values()) and not n.get('lanz_tbd'):
                    avisos.append(dict(base, nivel='info', tipo='sin_volumen', texto='Pending (%s) with no manual volume: it will show zero in the Excel.' % _motivo_en(n)))
    auto = {i['id']: i for i in (reg.get('auto_normalizados') or {}).get('items', [])}
    for r in filas:
        i = auto.get(r['id'])
        if i and r['estado'] == 'en_forecast':
            avisos.append({'id': r['id'], 'grupo': r['grupo'], 'pais': r['pais'], 'sku': r['sku'], 'nombre': r['nombre'], 'nivel': 'info', 'tipo': 'auto_normalizado',
                           'texto': 'Switched to normal automatically on %s (it was pending: %s). Adj Forecast now has %s cases%s. Check that the volumes are what you expect.' % (i['fecha'], i['motivo'], format(i['aera'], ','), (' (the manual plan was %s)' % format(i['plan'], ',')) if i['plan'] else '')})
    edad = None
    if datos['meta'].get('actualizado'):
        try:
            edad = (dt.datetime.utcnow() - dt.datetime.fromisoformat(datos['meta']['actualizado'])).days
        except ValueError:
            pass
    if not datos['existe']:
        avisos.append({'nivel': 'aviso', 'tipo': 'sin_cache', 'texto': 'No numbers yet: the pipeline tables are empty for these SKUs — click "Update from Aera".', 'grupo': '', 'pais': '', 'sku': '', 'nombre': '', 'id': ''})
    elif edad is not None and edad >= 3:
        avisos.append({'nivel': 'aviso', 'tipo': 'datos_viejos', 'texto': 'The Aera data is %d days old: update before generating the Excel.' % edad, 'grupo': '', 'pais': '', 'sku': '', 'nombre': '', 'id': ''})
    orden = {'error': 0, 'aviso': 1, 'info': 2}
    avisos.sort(key=lambda a: orden.get(a['nivel'], 3))
    return filas, avisos


def totales(filas, grupo):
    t = {'ytd': 0.0, 'ytg': 0.0, 'y1': 0.0, 'y2': 0.0}
    for r in filas:
        if r['grupo'] == grupo:
            for k in t:
                t[k] += r[k]
    return t


# ═════════════════════════════════════════════════════════════════ catalogue (search SKUs already in Aera)
def catalogo_paises(reg, datos, grupo):
    subs = set(reg['grupos'][grupo]['subsegmentos'])
    ps = set()
    for fuente in ('cat_fc', 'cat_od'):
        for r in datos.get(fuente) or []:
            if r['subseg'] in subs:
                ps.add(r['country'])
    return sorted(ps)


def buscar(reg, datos, grupo, pais, q, limite=60):
    if datos['cat_fc'] is None and datos['cat_od'] is None:
        return {'sin_catalogo': True, 'resultados': [], 'total': 0}
    subs = set(reg['grupos'][grupo]['subsegmentos'])
    ql = _s(q).casefold()
    acc = {}
    for fuente, clave in (('cat_fc', 'fc'), ('cat_od', 'od')):
        for r in datos.get(fuente) or []:
            if r['subseg'] not in subs or (pais and r['country'] != pais):
                continue
            k = (r['country'], r['material'])
            a = acc.setdefault(k, {'pais': r['country'], 'sku': r['material'], 'desc': '', 'subbrand': '', 'tamano': None, 'fc': {}, 'od': {}})
            if r.get('matdesc') and not a['desc']:
                a['desc'] = r['matdesc']
            if r.get('subbrand') and not a['subbrand']:
                a['subbrand'] = r['subbrand']
            if r.get('volume') and a['tamano'] is None:
                try:
                    a['tamano'] = float(r['volume'])
                except ValueError:
                    pass
            a[clave][str(r['year'])] = a[clave].get(str(r['year']), 0.0) + float(r['qty'] or 0)
    res = []
    reg_keys = {(n['grupo'], n['pais'], n['sku']) for n in reg['nmis'] if n['sku']}
    exc = {(e['grupo'], e['pais'], e['sku']): e for e in reg.get('excluidos', [])}
    for a in acc.values():
        if ql and ql not in ('%s %s %s %s' % (a['sku'], a['desc'], a['subbrand'], a['pais'])).casefold():
            continue
        if not ql and not pais:
            continue
        a['registrado'] = (grupo, a['pais'], a['sku']) in reg_keys
        e = exc.get((grupo, a['pais'], a['sku']))
        a['excluido'] = ('%s (%s)' % (e['motivo'], e['fecha'])) if e else ''
        a['score'] = (0 if a['sku'].casefold() == ql else 1, -sum(a['fc'].values()))
        res.append(a)
    res.sort(key=lambda a: a['score'])
    for a in res:
        a.pop('score')
    return {'sin_catalogo': False, 'resultados': res[:limite], 'total': len(res)}


# ═════════════════════════════════════════════════════════════════ auto-detection of pending NMIs already in Adj Forecast
def auto_normalize(reg, datos, by: str, hoy=None, log: Callable[[str], None] = lambda m: None) -> list:
    """Pending NMIs WITH a SKU that already have Adj Forecast (>= 1 case from the current month, 24-month window)
    switch to normal by themselves. Off with "opciones": {"auto_normalizar": false}."""
    if (reg.get('opciones') or {}).get('auto_normalizar', True) is False or not datos['existe']:
        return []
    cyc = ciclo(reg, hoy)
    y0, na = cyc['y0'], cyc['n_actual']
    minimo = float((reg.get('opciones') or {}).get('auto_normalizar_min_cajas', 1))
    hechos, rows = [], []
    hoy_s = (hoy or dt.date.today()).isoformat()
    for n in reg['nmis']:
        if n['estado'] != 'pendiente' or not n['sku']:
            continue
        fc = _suma(datos['fc'], reg, n)
        aera = sum(q for (y, m), q in fc.items() if (y, m) >= (y0, na + 1) and (y - y0) * 12 + m - 1 < 24)
        if aera < minimo:
            continue
        plan = sum(v for k, v in n['manual'].items() if (int(k[:4]), int(k[5:7])) >= (y0, na + 1) and (int(k[:4]) - y0) * 12 + int(k[5:7]) - 1 < 24)
        motivo = n['motivo'] + (': ' + n['motivo_texto'] if n['motivo_texto'] else '')
        n.update(estado='en_forecast', motivo='', motivo_texto='', manual={}, lanz_tbd=False)
        extra = ' The manual plan was %s cases.' % format(round(plan), ',') if plan else ''
        n['nota'] = (n.get('nota', '') + ' ' if n.get('nota') else '') + 'Auto-switched to normal on %s (was pending: %s); Adj Forecast has %s cases.%s' % (hoy_s, motivo, format(round(aera), ','), extra)
        hechos.append({'id': n['id'], 'grupo': n['grupo'], 'pais': n['pais'], 'sku': n['sku'], 'nombre': n['nombre'], 'motivo': motivo,
                       'aera': round(aera), 'plan': round(plan), 'fecha': hoy_s})
        rows.append(('nmi', n['id'], n, 0))
        log('Auto-switched to normal: %s / %s / %s (%s) - Adj Forecast %s cases, plan %s' % (n['grupo'], n['pais'], n['sku'], motivo, format(round(aera), ','), format(round(plan), ',')))
    if hechos:
        reg['auto_normalizados'] = {'fecha': hoy_s, 'items': hechos}
        rows.append(('setting', 'auto_normalizados', reg['auto_normalizados'], 0))
        _events(rows, by)
    return hechos


# ═════════════════════════════════════════════════════════════════ Aera pull (his two ZZZZZ reports, read only)
AERA_PAGE, AERA_WORKERS = 1000, 3


def _cfg() -> dict:
    with open(REPORTS_JSON, encoding='utf-8') as f:
        return json.load(f)


def _payload(cfg, rep, dims, filtros, historico, page_no, page_size):
    R = cfg['reports'][rep]
    fields = [R['dims'][d] for d in dims]
    partes = []
    if R.get('filtro_base') and not (historico and R.get('filtro_base_quitable')):
        partes.append(R['filtro_base'])
    for d, vals in (filtros or {}).items():
        partes.append('%s~=|%s~EN' % (R['dims'][d], '|'.join(vals)))
    p = {'bioid': R['bioid'], 'sheetid': R['sheetid'], 'fid': R['fid'],
         'row': ','.join(f + '|' for f in fields), 'col': '', 'mea': R['mea'],
         'filter': '^'.join(partes), 'pot': '0',
         'sort': ','.join(fields), 'dir': ','.join('ASC' for _ in fields),
         'in_val': '[]', 'uom': '', 'currency': '', 'rate': '', 'currencyDate': 'T',
         'plimit': str(page_size), 'pstart': str((page_no - 1) * page_size), 'page': str(page_no),
         'requestID': str(uuid.uuid4()).upper()}
    p.update(R.get('extra_form', {}))
    return p


class _NmiSession(AeraSession):
    """AeraSession pointed at his report endpoint (ExecuteBIObjectData with his processID)."""

    def __init__(self, user, pwd, cfg):
        super().__init__(user, pwd)
        self.url = "https://becleproximo.aeratechnology.com" + cfg['endpoint']

    def page(self, payload: dict, tries: int = 4) -> dict:
        last = None
        for i in range(tries):
            try:
                a = self.auth
                cookies = {"JSESSIONID": a["jsid"], "accessToken": a["token"], "token": a["token"], "lb-instance-id": a["lb"]}
                headers = {"Authorization": a["token"], "Content-Type": "application/x-www-form-urlencoded",
                           "Origin": "https://becleproximo.aeratechnology.com", "Referer": "https://becleproximo.aeratechnology.com"}
                if a["lb"]:
                    headers["lb-instance-id"] = a["lb"]
                r = self.rq.post(self.url, data=payload, headers=headers, cookies=cookies, timeout=120)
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


def _fetch(sess, cfg, rep, dims, filtros=None, historico=False, log=lambda m: None, etiqueta=''):
    """All pages of one query -> list of dicts {dim: value, ..., 'qty': float}; checks rows == totalRows, no repeats."""
    R = cfg['reports'][rep]
    nd = len(dims)
    fields = [R['dims'][d] for d in dims]
    first = sess.page(_payload(cfg, rep, dims, filtros, historico, 1, AERA_PAGE))
    total = int(first['metaData'].get('totalRows', 0) or 0)
    names = [f['name'] for f in first['metaData'].get('fields', [])]
    if len(names) != nd + 1 or [n.replace('|', '') for n in names[:nd]] != fields:
        raise AeraError('%s: Aera returned different columns than expected (%d vs %d); did the report change?' % (etiqueta or rep, len(names), nd + 1))
    npages = max(1, (total + AERA_PAGE - 1) // AERA_PAGE)
    log('%s: %s rows, %d page(s)' % (etiqueta or rep, format(total, ','), npages))
    out, seen = [], set()

    def add(j):
        for row in j.get('data', []):
            key = tuple(row[:nd])
            if key in seen:
                raise AeraError('%s: repeated row (Aera paging overlapped); run it again' % (etiqueta or rep))
            seen.add(key)
            d = {dims[i]: ('' if row[i] is None else str(row[i])) for i in range(nd)}
            try:
                d['qty'] = float(row[nd])
            except (TypeError, ValueError, IndexError):
                d['qty'] = 0.0
            out.append(d)

    add(first)
    if npages > 1:
        with ThreadPoolExecutor(max_workers=AERA_WORKERS) as ex:
            futs, nxt, cur = {}, 2, 2
            while nxt <= npages and len(futs) < AERA_WORKERS * 2:
                futs[nxt] = ex.submit(sess.page, _payload(cfg, rep, dims, filtros, historico, nxt, AERA_PAGE)); nxt += 1
            while cur <= npages:
                add(futs.pop(cur).result())
                if nxt <= npages:
                    futs[nxt] = ex.submit(sess.page, _payload(cfg, rep, dims, filtros, historico, nxt, AERA_PAGE)); nxt += 1
                if cur % 5 == 0 or cur == npages:
                    log('%s: page %d/%d' % (etiqueta or rep, cur, npages))
                cur += 1
    if len(out) != total:
        raise AeraError('%s: received %s rows but Aera announced %s' % (etiqueta or rep, format(len(out), ','), format(total, ',')))
    return out


def _replace(df: pd.DataFrame, name: str, types: dict):
    """Load job with WRITE_TRUNCATE (allowed on the sandbox) — the Aera cache is replaced whole."""
    from google.cloud import bigquery
    df = _cast(df, types)
    schema = [bigquery.SchemaField(c, {str: "STRING", float: "FLOAT64", int: "INT64", "date": "DATE", "ts": "TIMESTAMP"}[t]) for c, t in types.items()]
    cfg = bigquery.LoadJobConfig(write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE, schema=schema)
    _client().load_table_from_dataframe(df, f"{GCP_PROJECT}.{DATASET}.{name}", job_config=cfg).result()
    _EXISTS[name] = True


def update_from_aera(reg, user: str, pwd: str, by: str, progress: Callable[[float, str], None] = lambda f, t: None,
                     log: Callable[[str], None] = lambda m: None) -> dict:
    """His actualizar_desde_aera(): login + the four queries (aggregated, detail fallback) -> nmi_aera_data / nmi_aera_meta."""
    cfg = _cfg()
    subs, mats = materiales_de_registro(reg)
    if not mats:
        raise AeraError('The registry has no SKUs: nothing to request from Aera.')
    sess = _NmiSession(user, pwd, cfg)
    progress(0.02, 'Signing in to Aera')
    sess.login()
    flt = {'subseg': subs, 'material': mats}
    meta = {'consultas': {}}

    def intento(rep, dims_ag, dims_det, filtros, historico, etiqueta, desde):
        progress(desde, 'Downloading ' + etiqueta)
        try:
            filas = _fetch(sess, cfg, rep, dims_ag, filtros, historico, log=log, etiqueta=etiqueta)
            meta['consultas'][etiqueta] = {'modo': 'agregado', 'filas': len(filas)}
            return filas
        except AeraError as e:
            log('WARNING %s: the aggregated query failed (%s); using the detail query.' % (etiqueta, e))
        filas = _fetch(sess, cfg, rep, dims_det, filtros, historico, log=log, etiqueta=etiqueta + ' (detail)')
        agg = {}
        for r in filas:
            k = tuple(r[d] for d in dims_ag)
            agg[k] = agg.get(k, 0.0) + r['qty']
        meta['consultas'][etiqueta] = {'modo': 'detalle', 'filas': len(filas)}
        return [dict(zip(dims_ag, k), qty=q) for k, q in agg.items()]

    fc = intento('adj_forecast', ['subseg', 'country', 'category', 'material', 'matdesc', 'subbrand', 'volume', 'month'],
                 ['subseg', 'country', 'category', 'material', 'matdesc', 'subbrand', 'volume', 'name', 'customer', 'month'],
                 flt, False, 'Adj Forecast (NMIs)', 0.05)
    od = intento('order_history', ['subseg', 'country', 'category', 'material', 'subbrand', 'volume', 'month'],
                 ['subseg', 'country', 'category', 'material', 'subbrand', 'volume', 'name', 'customer', 'month'],
                 flt, True, 'Order History (NMIs)', 0.3)
    cat_fc = cat_od = None
    try:
        progress(0.5, 'Downloading SKU catalogue (Adj Forecast)')
        cat_fc = _fetch(sess, cfg, 'adj_forecast', ['subseg', 'country', 'material', 'matdesc', 'subbrand', 'volume', 'year'],
                        {'subseg': subs}, False, log=log, etiqueta='Adj Forecast catalogue')
        progress(0.75, 'Downloading SKU catalogue (orders)')
        cat_od = _fetch(sess, cfg, 'order_history', ['subseg', 'country', 'material', 'subbrand', 'volume', 'year'],
                        {'subseg': subs}, True, log=log, etiqueta='Order History catalogue')
        meta['catalogo'] = True
    except AeraError as e:
        log('WARNING: could not download the catalogue (%s). You can still add NMIs by typing the SKU.' % e)
        meta['catalogo'] = False
    if not fc:
        raise AeraError('Aera returned no forecast rows for the registry SKUs; the existing data is kept.')
    progress(0.95, 'Saving data')
    now = dt.datetime.utcnow()
    frames = []
    for kind, rows in (('fc', fc), ('od', od), ('cat_fc', cat_fc or []), ('cat_od', cat_od or [])):
        if rows:
            df = pd.DataFrame(rows)
            df['kind'] = kind
            frames.append(df)
    allrows = pd.concat(frames, ignore_index=True)
    for c in DATA_TYPES:
        if c not in allrows.columns:
            allrows[c] = None
    allrows['fetched_at'] = now
    _replace(allrows, T_DATA, DATA_TYPES)
    _replace(pd.DataFrame([{'fetched_at': now, 'fetched_by': by or 'page', 'n_fc': len(fc), 'n_od': len(od),
                            'n_cat_fc': len(cat_fc or []), 'n_cat_od': len(cat_od or []),
                            'note': json.dumps(meta['consultas'])}]), T_META, META_TYPES)
    meta.update(actualizado=now.isoformat(timespec='seconds'), skus=len(mats), subsegmentos=subs)
    progress(1.0, 'Done')
    return meta
