"""
NMI Updater — the VP Consulting Excel per group (port of Enrique's generar_excel.py,
format unchanged: one sheet per country or one "NMI Forecast" sheet, bands ACTUALS /
FORECAST y0 / FORECAST y1 / SUMMARY, YTD / YTG / totals as live formulas, a "Checks"
sheet when the group has alerts). Returns the workbook as bytes for a download button.
"""
import io
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.properties import PageSetupProperties

import nmi_data as nc

MESES = nc.MESES
TEAL900, TEAL700, TEAL500, TEAL50 = '065D63', '0a7c82', '08A0A7', 'ecf6f6'
YEL, YEL_L, GRAY_T, INK, LINE, SUMFILL = 'FDD140', 'fde9a3', '6c7f82', '2c3d40', 'd8e2e3', 'f6f4ed'
NF = '#,##0.0;(#,##0.0);"-"'
FIRST, NM = 7, 24
C_YTD, C_YTG, C_Y1, C_Y2 = FIRST + NM, FIRST + NM + 1, FIRST + NM + 2, FIRST + NM + 3
LAST = C_Y2
_thin = Side(style='thin', color=LINE)
BORDER = Border(top=_thin, bottom=_thin, left=_thin, right=_thin)
TAB_COLORS = [TEAL900, TEAL500, TEAL700]


def fill(c):
    return PatternFill('solid', fgColor=c)


def put(ws, r, c, v=None, bold=False, italic=False, size=10, color=INK, bg=None, h='left', nf=None, name='Calibri', wrap=False, border=True):
    cell = ws.cell(row=r, column=c)
    if v is not None:
        cell.value = v
    cell.font = Font(name=name, size=size, bold=bold, italic=italic, color=color)
    if bg:
        cell.fill = fill(bg)
    cell.alignment = Alignment(horizontal=h, vertical='center', wrap_text=wrap)
    if nf:
        cell.number_format = nf
    if border:
        cell.border = BORDER
    return cell


def band(ws, c1, c2, text, bg, fg):
    if c2 < c1:
        return
    for c in range(c1, c2 + 1):
        put(ws, 4, c, bg=bg, border=True)
    put(ws, 4, c1, text, bold=True, size=9, color=fg, bg=bg, h='center')
    if c2 > c1:
        ws.merge_cells(start_row=4, start_column=c1, end_row=4, end_column=c2)


def _fmt_fecha(meta):
    f = (meta or {}).get('actualizado')
    return f[:10] if f else 'n/a'


def escribir_hoja(ws, titulo, etiqueta, filas, cyc, meta, notas, color):
    y0, na = cyc['y0'], cyc['n_actual']
    y1 = y0 + 1
    ws.sheet_properties.tabColor = color
    ws.sheet_view.showGridLines = False
    anchos = {1: 12, 2: 13, 3: 38, 4: 8, 5: 17, 6: 42}
    for c in range(1, LAST + 1):
        ws.column_dimensions[L(c)].width = anchos.get(c, 8.5 if c < C_YTD else (9 if c < C_Y1 else 11))
    act_txt = 'Actuals through %s %d (Order History)' % (MESES[na - 1], y0) if na else 'No closed months yet'
    fc_txt = 'Forecast from %s %d (Adj Forecast)' % (MESES[na] if na < 12 else 'Jan', y0 if na < 12 else y1)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=LAST)
    put(ws, 1, 1, '%s · NMI (New Market Input) Forecast — Jan %d to Dec %d' % (titulo, y0, y1), bold=True, size=16, color=TEAL900, border=False)
    ws.row_dimensions[1].height = 22
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=LAST)
    put(ws, 2, 1, 'Units: 9L cases  ·  %s · %s  ·  One row per SKU  ·  Source: ZZZZZ_Adj_Forecast_TOTAL + ZZZZZ_Order History_TOTAL (Aera, refreshed %s)' % (act_txt, fc_txt, _fmt_fecha(meta)), size=10, color=GRAY_T, border=False)
    put(ws, 4, 1, border=True); ws.merge_cells(start_row=4, start_column=1, end_row=4, end_column=6)
    if na:
        band(ws, FIRST, FIRST + na - 1, 'ACTUALS · Jan–%s %d (Order History)' % (MESES[na - 1], y0), YEL, '0d2023')
    if na < 12:
        span = 12 - na
        txt = 'FCST %d' % y0 if span <= 2 else ('FORECAST %d' % y0 if span <= 5 else 'FORECAST %d · %s–Dec' % (y0, MESES[na]))
        band(ws, FIRST + na, FIRST + 11, txt, TEAL500, 'FFFFFF')
    band(ws, FIRST + 12, FIRST + 23, 'FORECAST %d' % y1, TEAL700, 'FFFFFF')
    band(ws, C_YTD, C_Y2, 'SUMMARY', TEAL500, 'FFFFFF')
    for c, t in enumerate([etiqueta, 'Country', 'Sub brand', 'Size (L)', 'SKU', '%d Note' % y1], start=1):
        put(ws, 5, c, t, bold=True, size=9, color=GRAY_T, bg=TEAL50)
    for i, m in enumerate(cyc['meses']):
        put(ws, 5, FIRST + i, m['label'], bold=True, size=9, color=GRAY_T, bg=TEAL50, h='center')
    for c, t in zip((C_YTD, C_YTG, C_Y1, C_Y2), ('YTD', 'YTG', '%d TOTAL' % y0, '%d TOTAL' % y1)):
        put(ws, 5, c, t, bold=True, size=9, color=GRAY_T, bg=TEAL50, h='center')
    ws.freeze_panes = ws.cell(row=6, column=FIRST)

    r = 6
    subtotales = []
    secciones = [('NMI', 'NMIs — New Market Inputs', 'Subtotal NMIs'), ('CAL26', 'CAL26 — Calavera (one-shot NMIs)', 'Subtotal CAL26')]
    for tipo, titulo_sec, titulo_sub in secciones:
        rows = [f for f in filas if f['tipo'] == tipo]
        if not rows:
            continue
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=LAST)
        for c in range(1, LAST + 1):
            put(ws, r, c, bg=TEAL900)
        put(ws, r, 1, titulo_sec, bold=True, size=11, color='FFFFFF', bg=TEAL900)
        r += 1
        r1 = r
        for f in rows:
            pend = f['estado'] == 'pendiente'
            st = dict(italic=pend, color=TEAL900 if pend else INK)
            put(ws, r, 1, etiqueta)
            put(ws, r, 2, f['pais'])
            put(ws, r, 3, f['nombre'], **st)
            put(ws, r, 4, f['tamano'], h='center', nf='0.00')
            put(ws, r, 5, f['sku'] or '(no SKU yet)', size=9, name='Consolas', **st)
            put(ws, r, 6, f['nota2027'], italic=True, size=9, wrap=True)
            for i in range(NM):
                put(ws, r, FIRST + i, round(f['v'][i], 4), h='right', nf=NF, bg=YEL_L if i < na else None)
            g = lambda c: L(c)
            put(ws, r, C_YTD, '=SUM(%s%d:%s%d)' % (g(FIRST), r, g(FIRST + na - 1), r) if na else 0, True, color=TEAL900, bg=SUMFILL, h='right', nf=NF)
            put(ws, r, C_YTG, '=SUM(%s%d:%s%d)' % (g(FIRST + na), r, g(FIRST + 11), r) if na < 12 else 0, True, color=TEAL900, bg=SUMFILL, h='right', nf=NF)
            put(ws, r, C_Y1, '=SUM(%s%d:%s%d)' % (g(FIRST), r, g(FIRST + 11), r), True, color=TEAL900, bg=SUMFILL, h='right', nf=NF)
            put(ws, r, C_Y2, '=SUM(%s%d:%s%d)' % (g(FIRST + 12), r, g(FIRST + 23), r), True, color=TEAL900, bg=SUMFILL, h='right', nf=NF)
            r += 1
        r2 = r - 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        for c in range(1, LAST + 1):
            put(ws, r, c, bg=TEAL50)
        put(ws, r, 1, titulo_sub, True, color=TEAL900, bg=TEAL50)
        for c in range(FIRST, LAST + 1):
            put(ws, r, c, '=SUM(%s%d:%s%d)' % (L(c), r1, L(c), r2), True, color=TEAL900, bg=TEAL50, h='right', nf=NF)
        subtotales.append(r)
        r += 1
    if not subtotales:
        put(ws, r, 1, 'No NMIs registered for this sheet.', italic=True, color=GRAY_T, border=False)
        r += 2
    else:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        for c in range(1, LAST + 1):
            put(ws, r, c, bg=TEAL700)
        put(ws, r, 1, 'TOTAL ' + titulo, True, size=11, color='FFFFFF', bg=TEAL700)
        for c in range(FIRST, LAST + 1):
            put(ws, r, c, '=' + '+'.join('%s%d' % (L(c), s) for s in subtotales), True, size=11, color='FFFFFF', bg=TEAL700, h='right', nf=NF)
        r += 2
    lineas = []
    n1 = 'Note: ' + (('Actuals Jan–%s %d from Order History (closed months); ' % (MESES[na - 1], y0)) if na else '') + \
         ('forecast %s %d onwards from Adj Forecast (ZZZZZ_Adj_Forecast_TOTAL). ' % (MESES[na] if na < 12 else 'Jan', y0 if na < 12 else y1)) + \
         'Data refreshed from Aera on %s.' % _fmt_fecha(meta)
    if any(f['tipo'] == 'CAL26' for f in filas):
        n1 += ' CAL26 one-shot — any %d forecast is a system error (should be 0).' % y1
    lineas.append((n1, False))
    pend = [f for f in filas if f['estado'] == 'pendiente']
    if pend:
        lineas.append(('New NMIs not yet in Adj Forecast (italic): ' + '; '.join('%s — %s' % (f['nombre'], nc._motivo_en(f)) for f in pend) + '. Volumes shown are manual inputs (zero if none).', False))
    for t in notas:
        lineas.append((t, True))
    for t, destacada in lineas:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=LAST)
        put(ws, r, 1, t, bold=destacada, italic=True, size=9, color=TEAL900 if destacada else GRAY_T, border=False)
        r += 1
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_title_rows = '4:5'
    ws.oddFooter.left.text = 'VP Consulting & Becle / Proximo Spirits'
    ws.oddFooter.right.text = 'Page &P of &N'


def escribir_checks(wb, avisos):
    ws = wb.create_sheet('Checks')
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = YEL
    for c, (t, w) in enumerate([('Level', 9), ('Country', 16), ('SKU', 18), ('Sub brand', 38), ('Message', 120)], start=1):
        put(ws, 1, c, t, bold=True, size=9, color=GRAY_T, bg=TEAL50)
        ws.column_dimensions[L(c)].width = w
    for i, a in enumerate(avisos, start=2):
        put(ws, i, 1, {'error': 'ERROR', 'aviso': 'Warning', 'info': 'Info'}.get(a['nivel'], a['nivel']), bold=a['nivel'] == 'error')
        put(ws, i, 2, a.get('pais', ''))
        put(ws, i, 3, a.get('sku', ''), name='Consolas', size=9)
        put(ws, i, 4, a.get('nombre', ''))
        put(ws, i, 5, a['texto'], wrap=True)
    ws.freeze_panes = 'A2'


def hojas_del_grupo(reg, grupo, filas):
    g = reg['grupos'][grupo]
    mias = [f for f in filas if f['grupo'] == grupo]
    notas = reg.get('notas') or {}
    if not g.get('hoja_por_pais'):
        return [(g.get('hoja', 'NMI Forecast'), g['titulo'], mias, TAB_COLORS[0], notas.get(grupo + '|*', []))]
    orden = list(g.get('hojas', {}))
    paises = []
    for p in orden + sorted({f['pais'] for f in mias} - set(orden)):
        if any(f['pais'] == p for f in mias):
            paises.append(p)
    out = []
    for i, p in enumerate(paises):
        nombre = g.get('hojas', {}).get(p) or ('%s %s' % (grupo, p))
        out.append((nombre[:31], nombre, [f for f in mias if f['pais'] == p], TAB_COLORS[i % 3], notas.get('%s|%s' % (grupo, p), [])))
    return out


def filename(reg, cyc, grupo) -> str:
    return reg['grupos'][grupo]['archivo'].format(y0=cyc['y0'], y1=cyc['y0'] + 1)


def build(reg, filas, avisos, meta, cyc, grupo) -> tuple[str, bytes]:
    """(file name, xlsx bytes) for one group."""
    wb = Workbook()
    wb.remove(wb.active)
    g = reg['grupos'][grupo]
    for nombre, titulo, rows, color, notas in hojas_del_grupo(reg, grupo, filas):
        ws = wb.create_sheet(nombre)
        escribir_hoja(ws, titulo, g['titulo'], rows, cyc, meta, notas, color)
    if not wb.sheetnames:
        ws = wb.create_sheet('NMI Forecast')
        escribir_hoja(ws, g['titulo'], g['titulo'], [], cyc, meta, [], TEAL900)
    mios = [a for a in avisos if a.get('grupo') == grupo]
    if mios:
        escribir_checks(wb, mios)
    wb.calculation.fullCalcOnLoad = True
    buf = io.BytesIO()
    wb.save(buf)
    return filename(reg, cyc, grupo), buf.getvalue()
