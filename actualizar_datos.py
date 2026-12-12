import json
import re
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

URL_BASE = "https://redmeteo.ametse.org/estacion.php?eid="
ARCHIVO_ESTACIONES = "estaciones.json"
ARCHIVO_SALIDA = "datos.json"
MAX_PUNTOS_HISTORIAL = 2016  # 7 días a intervalos de ~5 min

FOTOS_RESPALDO = [
    "https://upload.wikimedia.org/wikipedia/commons/thumb/8/87/Sorbas_-_Casas_colgadas.jpg/1280px-Sorbas_-_Casas_colgadas.jpg",
    "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3e/Sorbas_Almer%C3%ADa.jpg/1280px-Sorbas_Almer%C3%ADa.jpg",
    "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a9/Karst_en_Yesos_de_Sorbas.jpg/1280px-Karst_en_Yesos_de_Sorbas.jpg"
]

def obtener_foto_diaria(fecha_str, datos_previos):
    if datos_previos.get("foto_fecha") == fecha_str and datos_previos.get("foto_fondo"):
        return datos_previos["foto_fondo"]

    try:
        query = urllib.parse.quote("Sorbas Almeria")
        api_url = (
            f"https://commons.wikimedia.org/w/api.php?action=query&generator=search"
            f"&gsrsearch=filetype:bitmap+{query}&gsrnamespace=6&gsrlimit=30"
            f"&prop=imageinfo&iiprop=url&iiurlwidth=1600&format=json"
        )
        req = urllib.request.Request(api_url, headers={"User-Agent": "MeteoSorbasBot/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        pages = list(data.get("query", {}).get("pages", {}).values())
        urls = [
            p["imageinfo"][0].get("thumburl") or p["imageinfo"][0].get("url")
            for p in pages
            if p.get("imageinfo")
        ]
        urls = [u for u in urls if u and not u.lower().endswith((".svg", ".pdf", ".tif"))]
        if urls:
            dia_ano = datetime.now().timetuple().tm_yday
            return urls[dia_ano % len(urls)]
    except Exception:
        pass

    dia_ano = datetime.now().timetuple().tm_yday
    return FOTOS_RESPALDO[dia_ano % len(FOTOS_RESPALDO)]

def extraer_valor(html, patrones, por_defecto=None):
    for patron in patrones:
        m = re.search(patron, html, re.IGNORECASE | re.DOTALL)
        if m:
            texto = m.group(1).replace(",", ".").strip()
            try:
                return float(texto)
            except ValueError:
                pass
    return por_defecto

def consultar_estacion(est):
    eid = est["id"]
    url = f"{URL_BASE}{eid}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (MeteoSorbasBot/1.0)"}
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        temp = extraer_valor(html, [
            r'Temperatura[^0-9\-]*([\-0-9.,]+)\s*°?C',
            r'id=["\']temp["\'][^>]*>([\-0-9.,]+)',
            r'([\-0-9]+\.[0-9])\s*°C'
        ])
        hum = extraer_valor(html, [
            r'Humedad[^0-9]*([0-9.,]+)\s*%',
            r'id=["\']hum["\'][^>]*>([0-9.,]+)'
        ])
        viento = extraer_valor(html, [
            r'Viento[^0-9]*([0-9.,]+)\s*km/h',
            r'id=["\']viento["\'][^>]*>([0-9.,]+)'
        ])
        racha = extraer_valor(html, [
            r'Racha[^0-9]*([0-9.,]+)\s*km/h',
            r'id=["\']racha["\'][^>]*>([0-9.,]+)'
        ])
        lluvia = extraer_valor(html, [
            r'Precipitaci[oó]n[^0-9]*([0-9.,]+)\s*(?:mm|l/m)',
            r'Lluvia[^0-9]*([0-9.,]+)\s*(?:mm|l/m)',
            r'id=["\']lluvia["\'][^>]*>([0-9.,]+)'
        ], 0.0)
        lluvia_anual_web = extraer_valor(html, [
            r'(?:Anual|A[nñ]o)[^0-9]*([0-9.,]+)\s*(?:mm|l/m)',
            r'Precipitaci[oó]n\s+anual[^0-9]*([0-9.,]+)\s*(?:mm|l/m)'
        ])
        altitud_web = extraer_valor(html, [
            r'(?:Altitud|Elevaci[oó]n)[^0-9]*([0-9.,]+)\s*m\b'
        ])
        presion = extraer_valor(html, [
            r'Presi[oó]n[^0-9]*([0-9.,]+)\s*hPa',
            r'id=["\']presion["\'][^>]*>([0-9.,]+)'
        ])
        radiacion = extraer_valor(html, [
            r'Radiaci[oó]n[^0-9]*([0-9.,]+)\s*W/m',
            r'id=["\']rad["\'][^>]*>([0-9.,]+)'
        ])
        uv = extraer_valor(html, [
            r'\bUV\b[^0-9]*([0-9.,]+)',
            r'id=["\']uv["\'][^>]*>([0-9.,]+)'
        ])

        altitud_final = est.get("altitud")
        if altitud_final is None and altitud_web is not None:
            altitud_final = int(round(altitud_web))

        online = temp is not None
        return {
            "id": eid,
            "nombre": est["nombre"],
            "zona": est.get("zona", "Sorbas"),
            "altitud": altitud_final,
            "online": online,
            "temp": temp,
            "hum": hum,
            "viento": viento,
            "racha": racha,
            "lluvia": lluvia,
            "lluvia_anual_web": lluvia_anual_web,
            "presion": presion,
            "radiacion": radiacion,
            "uv": uv
        }
    except Exception as e:
        return {
            "id": eid,
            "nombre": est["nombre"],
            "zona": est.get("zona", "Sorbas"),
            "altitud": est.get("altitud"),
            "online": False,
            "error": str(e)
        }

def main():
    with open(ARCHIVO_ESTACIONES, "r", encoding="utf-8") as f:
        estaciones = json.load(f)

    try:
        with open(ARCHIVO_SALIDA, "r", encoding="utf-8") as f:
            datos_previos = json.load(f)
    except Exception:
        datos_previos = {"historial": {}, "acumulado_anual": {}}

    historial = datos_previos.get("historial", {})
    acumulado_anual = datos_previos.get("acumulado_anual", {})
    ahora_utc = datetime.now(timezone.utc)
    ahora_es = ahora_utc + timedelta(hours=1)
    anio_actual = str(ahora_es.year)
    hoy_prefix = ahora_es.strftime("%d/%m")
    fecha_iso_dia = ahora_es.strftime("%Y-%m-%d")
    marca_tiempo = ahora_es.strftime("%d/%m %H:%M")

    # Reiniciar el acumulador si cambia el año natural
    if datos_previos.get("anio_natural") != anio_actual:
        acumulado_anual = {}

    foto_fondo = obtener_foto_diaria(fecha_iso_dia, datos_previos)

    with ThreadPoolExecutor(max_workers=12) as pool:
        resultados = list(pool.map(consultar_estacion, estaciones))

    for r in resultados:
        eid = r["id"]
        if eid not in historial:
            historial[eid] = []

        # Calcular lluvia acumulada en el año natural
        reg_anual = acumulado_anual.get(eid, {"total": 0.0, "ultima_diaria": 0.0})
        lluvia_hoy = r.get("lluvia") or 0.0
        if lluvia_hoy >= reg_anual["ultima_diaria"]:
            reg_anual["total"] += (lluvia_hoy - reg_anual["ultima_diaria"])
        else:
            # Cambio de día en el pluviómetro
            reg_anual["total"] += lluvia_hoy
        reg_anual["ultima_diaria"] = lluvia_hoy
        acumulado_anual[eid] = reg_anual

        if r.get("lluvia_anual_web") is not None:
            r["lluvia_anual"] = round(r["lluvia_anual_web"], 1)
        else:
            r["lluvia_anual"] = round(reg_anual["total"], 1)
        r.pop("lluvia_anual_web", None)

        if r.get("online") and r.get("temp") is not None:
            historial[eid].append({
                "t": marca_tiempo,
                "temp": r["temp"],
                "hum": r["hum"],
                "viento": r["viento"],
                "racha": r["racha"],
                "lluvia": r["lluvia"],
                "presion": r["presion"],
                "rad": r["radiacion"],
                "uv": r["uv"]
            })
            historial[eid] = historial[eid][-MAX_PUNTOS_HISTORIAL:]

        temps_hoy = [
            p["temp"] for p in historial[eid]
            if p.get("t", "").startswith(hoy_prefix) and p.get("temp") is not None
        ]
        if r.get("temp") is not None:
            temps_hoy.append(r["temp"])

        r["temp_max"] = max(temps_hoy) if temps_hoy else None
        r["temp_min"] = min(temps_hoy) if temps_hoy else None

    salida = {
        "actualizado_iso": ahora_utc.isoformat(),
        "actualizado_texto": ahora_es.strftime("%H:%M"),
        "anio_natural": anio_actual,
        "foto_fecha": fecha_iso_dia,
        "foto_fondo": foto_fondo,
        "acumulado_anual": acumulado_anual,
        "estaciones": resultados,
        "historial": historial
    }

    with open(ARCHIVO_SALIDA, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
