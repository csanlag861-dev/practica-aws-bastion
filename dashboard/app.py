import json
import math
import os
import re
from pathlib import Path
from urllib.parse import quote_plus

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Observatorio sísmico", layout="wide", initial_sidebar_state="expanded")
# Compactar la página para que todo quepa sin scroll (selectores de Streamlit: pueden cambiar entre versiones)
st.markdown("<style>.block-container{padding-top:3rem;padding-bottom:0.5rem} footer{visibility:hidden}</style>",
            unsafe_allow_html=True)

# ---------- Constantes ----------
AZUL, GRIS, NARANJA = "#1f4e79", "#9aa5b1", "#d9822b"   # selección / referencia / destacado
TEXTO, TEXTO_SUAVE = "#333333", "#666666"
MAG_FUERTE, PROF_SUPERFICIAL, PROF_INTERMEDIA = 6.0, 70, 300
FILAS_TABLA, TOP_ZONAS = 5, 10
TRAMOS = [4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 10.0]
ETIQ_TRAMOS = ["4,0–4,5", "4,5–5,0", "5,0–5,5", "5,5–6,0", "6,0–6,5", "6,5–7,0", "7,0+"]
ETIQ_PROF = ["< 70 km", "70–300 km", "> 300 km"]
MESES_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
ESTADOS = dict(AL="Alabama", AK="Alaska", AZ="Arizona", AR="Arkansas", CA="California", CO="Colorado",
               CT="Connecticut", DE="Delaware", FL="Florida", GA="Georgia", HI="Hawaii", ID="Idaho", IL="Illinois",
               IN="Indiana", IA="Iowa", KS="Kansas", KY="Kentucky", LA="Louisiana", ME="Maine", MD="Maryland",
               MA="Massachusetts", MI="Michigan", MN="Minnesota", MS="Mississippi", MO="Missouri", MT="Montana",
               NE="Nebraska", NV="Nevada", NH="New Hampshire", NJ="New Jersey", NM="New Mexico", NY="New York",
               NC="North Carolina", ND="North Dakota", OH="Ohio", OK="Oklahoma", OR="Oregon", PA="Pennsylvania",
               RI="Rhode Island", SC="South Carolina", SD="South Dakota", TN="Tennessee", TX="Texas", UT="Utah",
               VT="Vermont", VA="Virginia", WA="Washington", WV="West Virginia", WI="Wisconsin", WY="Wyoming")

# ---------- Fuente de datos: base de datos (en vivo) o archivo (instantánea) ----------
RAIZ = Path(__file__).parent
ARCHIVO = Path(os.environ.get("ARCHIVO_DATOS", RAIZ / "datos" / "terremotos.csv.gz"))
META = ARCHIVO.with_name("instantanea.json")
# Si no se indica, se usa la base cuando existen sus variables de entorno y el archivo en caso contrario
FUENTE = os.environ.get("FUENTE_DATOS") or ("db" if os.environ.get("POSTGRES_HOST") else "archivo")


def zona_de(place):
    """Zona aproximada a partir del texto de lugar de USGS: lo que hay tras la última coma."""
    if pd.isna(place) or not str(place).strip():
        return "Sin lugar (ND)"
    zona = str(place).split(",")[-1].strip()
    zona = re.sub(r"\s+earthquake$", "", zona, flags=re.I)      # "Russia Earthquake" -> "Russia"
    zona = re.sub(r"^\d{4}\s+", "", zona).strip()               # "2025 Myanmar" -> "Myanmar"
    if zona in ESTADOS:                                         # "CA" -> "California (EE. UU.)"
        zona = f"{ESTADOS[zona]} (EE. UU.)"
    return zona or "Sin lugar (ND)"


@st.cache_resource
def get_engine():
    from sqlalchemy import create_engine          # solo se importa en modo base de datos
    url = (f"postgresql+psycopg://{os.environ['POSTGRES_USER']}:{quote_plus(os.environ['POSTGRES_PASSWORD'])}"
           f"@{os.environ['POSTGRES_HOST']}:{os.environ['POSTGRES_PORT']}/{os.environ['POSTGRES_DB']}")
    return create_engine(url, pool_pre_ping=True)


@st.cache_data
def leer_archivo():
    df = pd.read_csv(ARCHIVO)
    # format="ISO8601": las fechas con y sin fracción de segundo conviven en el archivo
    df["time_utc"] = pd.to_datetime(df["time_utc"], utc=True, format="ISO8601").dt.tz_localize(None)   # UTC sin zona
    return df


@st.cache_data(ttl=300)
def cobertura():
    """Qué cubren los datos: primer y último evento y rango de profundidades."""
    if FUENTE == "archivo":
        df = leer_archivo()
        return df["time_utc"].min(), df["time_utc"].max(), float(df["depth_km"].min()), float(df["depth_km"].max())
    from sqlalchemy import text
    q = text("SELECT min(time_utc) AS ini, max(time_utc) AS fin, min(depth_km) AS pmin, max(depth_km) AS pmax "
             "FROM v_terremotos")
    r = pd.read_sql(q, get_engine()).iloc[0]
    utc_naive = lambda t: pd.Timestamp(t).tz_convert("UTC").tz_localize(None)
    return utc_naive(r["ini"]), utc_naive(r["fin"]), float(r["pmin"]), float(r["pmax"])


@st.cache_data(ttl=300)
def cargar(ini: pd.Timestamp, fin: pd.Timestamp, lugar: str) -> pd.DataFrame:
    """Eventos del periodo [ini, fin) y, opcionalmente, con un texto en el lugar."""
    if FUENTE == "archivo":
        df = leer_archivo()
        df = df[(df["time_utc"] >= ini) & (df["time_utc"] < fin)]
        if lugar:
            df = df[df["place"].str.contains(lugar, case=False, regex=False, na=False)]
        df = df.copy()
    else:
        from sqlalchemy import text
        sql = ("SELECT id, time_utc, mag, mag_type, place, lon, lat, depth_km FROM v_terremotos "
               "WHERE time_utc >= :ini AND time_utc < :fin")
        params = {"ini": ini.tz_localize("UTC").to_pydatetime(), "fin": fin.tz_localize("UTC").to_pydatetime()}
        if lugar:
            sql += " AND place ILIKE :patron"
            params["patron"] = f"%{lugar}%"
        df = pd.read_sql(text(sql + " ORDER BY time_utc"), get_engine(), params=params)
        df["time_utc"] = pd.to_datetime(df["time_utc"], utc=True).dt.tz_localize(None)
    df["zona"] = df["place"].map(zona_de)
    return df


def etiqueta_fuente(cob_fin):
    if FUENTE == "db":
        return f"**Datos en vivo** desde PostgreSQL. Último evento: {cob_fin:%d/%m/%Y %H:%M} UTC."
    meta = json.loads(META.read_text(encoding="utf-8")) if META.exists() else {}
    extraida = pd.Timestamp(meta["extraida_utc"]).strftime("%d/%m/%Y") if "extraida_utc" in meta else "fecha desconocida"
    return (f"**Instantánea** extraída el {extraida}. Datos de USGS hasta {cob_fin:%d/%m/%Y %H:%M} UTC. "
            f"No se actualiza sola.")


def filtrar(df, mag_min, prof_rng, incluir_nd):
    """Magnitud y profundidad se filtran aquí. Los nulos entran o no según la casilla (nunca se rellenan)."""
    ok_mag, ok_prof = df["mag"].ge(mag_min), df["depth_km"].between(*prof_rng)
    if incluir_nd:
        ok_mag, ok_prof = ok_mag | df["mag"].isna(), ok_prof | df["depth_km"].isna()
    return df[ok_mag & ok_prof]


# ---------- Métricas ----------
def metricas(df, dias):
    mag, prof = df["mag"].dropna(), df["depth_km"].dropna()
    fuertes = (df["mag"] >= MAG_FUERTE).sum()
    return {"n": len(df), "por_dia": len(df) / dias, "n_fuertes": int(fuertes),
            "pct_fuertes": 100 * fuertes / len(df) if len(df) else None,
            "mag_max": mag.max() if len(mag) else None,
            "prof_mediana": prof.median() if len(prof) else None,
            "pct_superficiales": 100 * (prof < PROF_SUPERFICIAL).mean() if len(prof) else None,
            "lugar_max": df.loc[mag.idxmax(), "place"] if len(mag) else None}


def es(x, dec=1):
    """Número con formato español: 1.234,5"""
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def delta_pct(a, b):
    if not b:
        return None
    v = 100 * (a - b) / b
    return f"{'+' if v >= 0 else '-'}{es(abs(v))} %"


def delta_abs(a, b, dec, unidad=""):
    return None if a is None or b is None else f"{'+' if a - b >= 0 else '-'}{es(abs(a - b), dec)}{unidad}"


# ---------- Gráficas ----------
EJE = dict(showgrid=False, linecolor="#c3c8ce")
REJILLA = dict(gridcolor="#eceff2", zeroline=False)


def titulo(txt):
    return dict(text=f"<b>{txt}</b>", font=dict(size=13), x=0.0, xanchor="left")


def barras_h(series, etiquetas, tope):
    """Barras horizontales agrupadas con el valor escrito. series = [(valores, color, nombre), ...]"""
    fig = go.Figure()
    for valores, color, nombre in series:
        fig.add_trace(go.Bar(x=valores, y=etiquetas, orientation="h", marker_color=color,
                             text=[es(v, 0) for v in valores], textposition="outside", cliponaxis=False,
                             textfont=dict(size=9, color=TEXTO),
                             hovertemplate="%{y}: %{x:,.0f}<extra>" + nombre + "</extra>"))
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.05, showlegend=False, separators=",.",
                      xaxis=dict(range=[0, max(tope, 1) * 1.3], showticklabels=False, showgrid=False, zeroline=False),
                      yaxis=dict(autorange="reversed", automargin=True, tickfont=dict(size=10), **EJE))
    return fig


def figura_zonas(df, df_ref):
    top = df["zona"].value_counts().head(TOP_ZONAS)
    series = [(top.values, AZUL, "Selección")]
    if df_ref is not None:
        series.append((df_ref["zona"].value_counts().reindex(top.index).fillna(0).astype(int).values, GRIS,
                       "Periodo anterior"))
    fig = barras_h(series, list(top.index), max(s[0].max() for s in series))
    fig.update_layout(title=titulo(f"Top {len(top)} zonas con más terremotos"), margin=dict(l=10, r=10, t=40, b=10))
    fig.update_yaxes(tickfont=dict(size=11))
    return fig


def serie_temporal(df, ini, fin, freq):
    ultimo = fin - pd.Timedelta(days=1)
    if freq == "D":
        idx = pd.date_range(ini.normalize(), ultimo.normalize(), freq="D")
    else:
        idx = pd.date_range(ini.to_period("M").start_time, ultimo.to_period("M").start_time, freq="MS")
    return df.set_index("time_utc").resample(freq).size().reindex(idx, fill_value=0)


def marcas_eje(idx, freq):
    """Marcas del eje horizontal en español (pocas, para gráficas estrechas)."""
    marcas = idx[:: max(1, len(idx) // 4)]
    if freq == "MS":
        return list(marcas), [f"{MESES_ES[d.month - 1]} {d.year % 100:02d}" for d in marcas]
    return list(marcas), [f"{d.day} {MESES_ES[d.month - 1]}" for d in marcas]


def figura_evolucion(df, df_ref, ini, fin, ini_ref, fin_ref, freq):
    fig = go.Figure()
    formato = "%d/%m/%Y" if freq == "D" else "%m/%Y"
    vmax = 0
    if df_ref is not None:
        r = serie_temporal(df_ref, ini_ref, fin_ref, freq)
        r.index = r.index + pd.DateOffset(years=1)          # se superpone sobre el periodo seleccionado
        vmax = max(vmax, r.max())
        fig.add_trace(go.Scatter(x=r.index, y=r.values, mode="lines", line=dict(color=GRIS, width=2),
                                 hovertemplate="%{x|" + formato + "}: %{y:,.0f}<extra>Periodo anterior</extra>"))
    s = serie_temporal(df, ini, fin, freq)
    vmax = max(vmax, s.max())
    fig.add_trace(go.Scatter(x=s.index, y=s.values, mode="lines", line=dict(color=AZUL, width=3),
                             hovertemplate="%{x|" + formato + "}: %{y:,.0f}<extra>Selección</extra>"))
    pico = s.idxmax()                                        # único destaque: el máximo, con su valor
    etiqueta = f"{pico.day} {MESES_ES[pico.month - 1]}" if freq == "D" else f"{MESES_ES[pico.month - 1]} {pico.year % 100:02d}"
    fig.add_annotation(x=pico, y=s.max(), text=f"<b>{etiqueta}: {es(s.max(), 0)}</b>", showarrow=False,
                       yshift=12, font=dict(size=10, color=AZUL))
    valores, textos = marcas_eje(s.index, freq)
    fig.update_layout(title=titulo(f"Terremotos por {'día' if freq == 'D' else 'mes'}"), showlegend=False,
                      margin=dict(l=40, r=10, t=40, b=30), separators=",.",
                      xaxis=dict(tickvals=valores, ticktext=textos, **EJE),
                      yaxis=dict(range=[0, vmax * 1.2], **REJILLA))
    return fig


def distribucion(df, columna, bins, etiquetas):
    c = pd.cut(df[columna], bins=bins, labels=etiquetas, right=False)
    return c.value_counts().reindex(etiquetas).fillna(0).astype(int)


def figura_distribucion(df, df_ref, columna, bins, etiquetas, texto_titulo, margen_izq):
    series = [(distribucion(df, columna, bins, etiquetas).values, AZUL, "Selección")]
    if df_ref is not None:
        series.append((distribucion(df_ref, columna, bins, etiquetas).values, GRIS, "Periodo anterior"))
    fig = barras_h(series, etiquetas, max(s[0].max() for s in series))
    fig.update_layout(title=titulo(texto_titulo), margin=dict(l=margen_izq, r=10, t=40, b=10))
    return fig


def base_layout(fig, alto):
    fig.update_layout(height=alto, plot_bgcolor="white", paper_bgcolor="white",
                      font=dict(family="Arial, sans-serif", size=11, color=TEXTO))
    return fig


# =====================  PÁGINA  =====================
try:
    cob_ini, cob_fin, p_min, p_max = cobertura()
except Exception as e:
    if FUENTE == "archivo":
        st.error(f"No se encuentra el archivo de datos ({ARCHIVO}). Genera la instantánea (guía 3, paso 1).")
    else:
        st.error("No se puede leer la base de datos. ¿Está activo el túnel (contenedor ssh-tunnel)?")
    st.caption(f"Detalle técnico: {e}")
    st.stop()

# ---------- Filtros (barra lateral) ----------
st.sidebar.header("Filtros")
fin_def = cob_fin.date()
ini_def = max(cob_ini.date(), (pd.Timestamp(fin_def) - pd.DateOffset(years=1) + pd.Timedelta(days=1)).date())
rango = st.sidebar.date_input("Periodo (UTC)", value=(ini_def, fin_def), min_value=cob_ini.date(), max_value=fin_def)
if len(rango) != 2:
    st.info("Elige la fecha de inicio y la de fin en el panel izquierdo.")
    st.stop()
mag_min = st.sidebar.slider("Magnitud mínima", 4.0, 9.0, 4.0, 0.1)
prof_rng = st.sidebar.slider("Profundidad (km)", float(math.floor(p_min)), float(math.ceil(p_max)),
                             (float(math.floor(p_min)), float(math.ceil(p_max))), 1.0)
lugar = st.sidebar.text_input("Lugar contiene (texto USGS, en inglés)",
                             help="Ej.: Japan, Chile, Alaska. Es texto libre, no un catálogo de países.")
incluir_nd = st.sidebar.checkbox("Incluir eventos sin dato (ND)", value=True)
st.sidebar.caption(etiqueta_fuente(cob_fin))

# ---------- Datos del periodo y del mismo periodo un año antes ----------
ini, fin = pd.Timestamp(rango[0]), pd.Timestamp(rango[1]) + pd.Timedelta(days=1)    # [ini, fin)
dias = (fin - ini).days
ini_ref, fin_ref = ini - pd.DateOffset(years=1), fin - pd.DateOffset(years=1)
hay_ref = ini_ref >= cob_ini.normalize() and fin_ref <= cob_fin.normalize() + pd.Timedelta(days=1)

df = filtrar(cargar(ini, fin, lugar), mag_min, prof_rng, incluir_nd)
df_ref = filtrar(cargar(ini_ref, fin_ref, lugar), mag_min, prof_rng, incluir_nd) if hay_ref else None

# ---------- Título ----------
st.markdown("#### Observatorio de actividad sísmica")
st.caption(f"Terremotos M ≥ {mag_min:g} · {ini:%d/%m/%Y} – {(fin - pd.Timedelta(days=1)):%d/%m/%Y} (UTC) · "
           f"{es(len(df), 0)} eventos · Fuente: USGS")
if df.empty:
    st.warning("Ningún evento cumple estos filtros. Amplía el periodo o relaja los filtros.")
    st.stop()

m = metricas(df, dias)
r = metricas(df_ref, (fin_ref - ini_ref).days) if df_ref is not None and len(df_ref) else None
ayuda = (f"Frente a {ini_ref:%d/%m/%Y} – {(fin_ref - pd.Timedelta(days=1)):%d/%m/%Y}" if hay_ref
         else "No hay datos para el mismo periodo del año anterior.")
freq = "D" if dias <= 92 else "MS"

# ---------- Cuerpo: gráfica principal a la izquierda; KPIs y 3 gráficas a la derecha ----------
izq, der = st.columns([0.45, 0.55], gap="medium")

with izq:
    st.plotly_chart(base_layout(figura_zonas(df, df_ref), 440), theme=None, width="stretch")
    st.caption("Zona = último tramo del texto de lugar de USGS (aproximada; no es un catálogo de países).")

with der:
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Por día (M ≥ 4)", es(m["por_dia"], 1 if m["por_dia"] >= 1 else 2),
              delta_pct(m["por_dia"], r["por_dia"]) if r else None, delta_color="off",
              help=f"Terremotos por día. {ayuda}")
    k2.metric("Mag. máxima", es(m["mag_max"]) if m["mag_max"] is not None else "ND",
              delta_abs(m["mag_max"], r["mag_max"], 1) if r else None, delta_color="off",
              help=f"Mayor magnitud: {m['lugar_max'] or 'ND'}. {ayuda}")
    k3.metric(f"Fuertes (M ≥ {MAG_FUERTE:g})", es(m["n_fuertes"], 0),
              delta_abs(m["n_fuertes"], r["n_fuertes"], 0) if r else None, delta_color="off",
              help=f"Terremotos de magnitud {MAG_FUERTE:g} o más: "
                   f"{es(m['pct_fuertes'], 2) if m['pct_fuertes'] is not None else 'ND'} % del total. {ayuda}")
    k4.metric("Prof. mediana",
              f"{es(m['prof_mediana'], 0)} km" if m["prof_mediana"] is not None else "ND",
              delta_abs(m["prof_mediana"], r["prof_mediana"], 0, " km") if r and r["prof_mediana"] is not None else None,
              delta_color="off",
              help=f"{es(m['pct_superficiales'], 0) if m['pct_superficiales'] is not None else 'ND'} % de los "
                   f"eventos son superficiales (< {PROF_SUPERFICIAL} km). {ayuda}")

    clave = f"<span style='color:{AZUL}'>■ <b>Periodo seleccionado</b></span> &nbsp; "
    if df_ref is not None:
        clave += f"<span style='color:{GRIS}'>■ <b>Mismo periodo del año anterior</b></span>"
    st.markdown(f"<div style='font-size:0.85rem;margin:0.2rem 0'>{clave}</div>", unsafe_allow_html=True)

    g2, g3, g4 = st.columns(3)
    with g2:
        st.plotly_chart(base_layout(figura_evolucion(df, df_ref, ini, fin, ini_ref, fin_ref, freq), 300),
                        theme=None, width="stretch")
    with g3:
        st.plotly_chart(base_layout(figura_distribucion(df, df_ref, "mag", TRAMOS, ETIQ_TRAMOS,
                                                        "Terremotos por magnitud", 55), 300),
                        theme=None, width="stretch")
    with g4:
        st.plotly_chart(base_layout(figura_distribucion(df, df_ref, "depth_km",
                                                        [-np.inf, PROF_SUPERFICIAL, PROF_INTERMEDIA, np.inf],
                                                        ETIQ_PROF, "Terremotos por profundidad", 60), 300),
                        theme=None, width="stretch")

# ---------- Evidencias: los eventos de mayor magnitud de la selección ----------
evid = df.sort_values(["mag", "time_utc"], ascending=[False, False], na_position="last").head(FILAS_TABLA)
tabla = pd.DataFrame({
    "Fecha (UTC)": evid["time_utc"].dt.strftime("%Y-%m-%d %H:%M"),
    "Mag.": ["ND" if pd.isna(v) else f"{v:.1f}" for v in evid["mag"]],
    "Tipo": evid["mag_type"].fillna("ND"),
    "Prof. (km)": ["ND" if pd.isna(v) else f"{v:.0f}" for v in evid["depth_km"]],
    "Zona": evid["zona"],
    "Lugar": evid["place"].fillna("ND"),
})
st.dataframe(tabla, hide_index=True, height=(FILAS_TABLA + 1) * 35 + 3, width="stretch")
st.caption(f"Evidencia: los {len(tabla)} eventos de mayor magnitud entre {es(len(df), 0)} filtrados. ND = sin dato. "
           f"Estadística descriptiva: no es predicción ni evaluación de riesgo.")