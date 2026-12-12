import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

URL_BASE = "https://redmeteo.ametse.org/estacion.php?eid="
ARCHIVO_ESTACIONES = "estaciones.json"
ARCHIVO_SALIDA = "datos.json"
MAX_PUNTOS_HISTORIAL = 2016  # 7 días a intervalos de ~5 min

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

        online = temp is not None
        return {
            "id": eid,
            "nombre": est["nombre"],
            "zona": est.get("zona", "Sorbas"),
            "online": online,
            "temp": temp,
            "hum": hum,
            "viento": viento,
            "racha": racha,
            "lluvia": lluvia,
            "presion": presion,
            "radiacion": radiacion,
            "uv": uv
        }
    except Exception as e:
        return {
            "id": eid,
            "nombre": est["nombre"],
            "zona": est.get("zona", "Sorbas"),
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
        datos_previos = {"historial": {}}

    historial = datos_previos.get("historial", {})
    ahora_utc = datetime.now(timezone.utc)
    ahora_es = ahora_utc + timedelta(hours=1)
    marca_tiempo = ahora_es.strftime("%d/%m %H:%M")

    with ThreadPoolExecutor(max_workers=12) as pool:
        resultados = list(pool.map(consultar_estacion, estaciones))

    for r in resultados:
        eid = r["id"]
        if eid not in historial:
            historial[eid] = []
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

    salida = {
        "actualizado_iso": ahora_utc.isoformat(),
        "actualizado_texto": ahora_es.strftime("%H:%M"),
        "estaciones": resultados,
        "historial": historial
    }

    with open(ARCHIVO_SALIDA, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
