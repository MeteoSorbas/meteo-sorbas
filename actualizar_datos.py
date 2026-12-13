import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

URL_BASE = "https://redmeteo.ametse.org/estacion.php?eid="
LAT_SORBAS = 37.0976
LON_SORBAS = -2.1235
ARCHIVO_ESTACIONES = "estaciones.json"
ARCHIVO_SALIDA = "datos.json"
MAX_PUNTOS_HISTORIAL = 2016

TEMP_MIN_VALIDA = -20.0
TEMP_MAX_VALIDA = 52.0


def es_temp_valida(val):
    return val is not None and TEMP_MIN_VALIDA <= val <= TEMP_MAX_VALIDA


def leer_html_ametse(url, headers, timeout=12):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return raw.decode("iso-8859-1", errors="ignore")


def describir_codigo_wmo(code):
    if code == 0:
        return "Despejado"
    if code in (1, 2):
        return "Poco nuboso"
    if code == 3:
        return "Nuboso"
    if code in (45, 48):
        return "Niebla"
    if code in (51, 53, 55, 56, 57):
        return "Llovizna"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "Lluvia"
    if code in (71, 73, 75, 77, 85, 86):
        return "Nieve"
    if code in (95, 96, 99):
        return "Tormenta"
    return "Variable"


def obtener_prediccion_24h(altitud):
    elev_param = f"&elevation={int(altitud)}" if altitud is not None else ""
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={LAT_SORBAS}&longitude={LON_SORBAS}"
        f"&hourly=temperature_2m,precipitation_probability,weather_code&timezone=Europe%2FMadrid"
        f"&forecast_days=2{elev_param}"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MeteoSorbasBot/1.0"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        hourly = data.get("hourly", {})
        times = hourly.get("time", [])
        temps = hourly.get("temperature_2m", [])
        probs = hourly.get("precipitation_probability", [])
        codes = hourly.get("weather_code", [])

        ahora_madrid = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00")
        start_idx = 0
        for i, t in enumerate(times):
            if t >= ahora_madrid:
                start_idx = i
                break

        slice_t = times[start_idx:start_idx + 24]
        slice_temp = [x for x in temps[start_idx:start_idx + 24] if x is not None]
        slice_prob = [x for x in probs[start_idx:start_idx + 24] if x is not None]
        slice_code = [x for x in codes[start_idx:start_idx + 24] if x is not None]

        if not slice_temp:
            return None

        prioridad = {
            95: 90, 96: 95, 99: 99, 71: 80, 73: 82, 75: 85, 85: 81, 86: 84,
            65: 75, 82: 74, 63: 70, 81: 69, 61: 65, 80: 64, 51: 55, 53: 56,
            55: 57, 45: 45, 48: 46, 3: 30, 2: 20, 1: 10, 0: 5
        }
        codigo_dominante = max(slice_code, key=lambda c: prioridad.get(c, 15)) if slice_code else 0

        tramos = []
        for idx in range(0, min(24, len(slice_t)), 3):
            tramos.append({
                "hora": slice_t[idx][-5:],
                "temp": round(temps[start_idx + idx], 1) if temps[start_idx + idx] is not None else None,
                "prob": probs[start_idx + idx] if probs[start_idx + idx] is not None else 0,
                "code": codes[start_idx + idx] if codes[start_idx + idx] is not None else 0
            })

        return {
            "code": codigo_dominante,
            "texto": describir_codigo_wmo(codigo_dominante),
            "temp_min": round(min(slice_temp), 1),
            "temp_max": round(max(slice_temp), 1),
            "prob_lluvia": max(slice_prob) if slice_prob else 0,
            "tramos": tramos
        }
    except Exception:
        return None


def extraer_valor(html, patrones, por_defecto=None, min_val=None, max_val=None):
    for patron in patrones:
        m = re.search(patron, html, re.IGNORECASE | re.DOTALL)
        if m:
            texto = m.group(1).replace(",", ".").strip()
            try:
                val = float(texto)
                if min_val is not None and val < min_val:
                    continue
                if max_val is not None and val > max_val:
                    continue
                return val
            except ValueError:
                pass
    return por_defecto


def consultar_estacion(est):
    eid = est["id"]
    url = f"{URL_BASE}{eid}"
    headers = {"User-Agent": "Mozilla/5.0 (MeteoSorbasBot/1.0)"}
    try:
        html = leer_html_ametse(url, headers, timeout=15)

        temp = extraer_valor(html, [
            r'class=["\']Temperatura["\'][^>]*>\s*([\-0-9.,]+)',
            r'([\-0-9]+\.[0-9])\s*(?:°|º)?C'
        ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

        temp_max_dia_web = extraer_valor(html, [
            r'class=["\']thmax["\'][^>]*>[^0-9\-]*([\-0-9.,]+)',
            r'([\-0-9]+\.[0-9])\s*(?:°|º)C\s*/\s*[0-9.]+\s*%\s+[\-0-9.]+\s*(?:°|º)C'
        ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

        temp_min_dia_web = extraer_valor(html, [
            r'class=["\']thmin["\'][^>]*>[^0-9\-]*([\-0-9.,]+)',
            r'[\-0-9.]+\s*(?:°|º)C\s*/\s*[0-9.]+\s*%\s+([\-0-9]+\.[0-9])\s*(?:°|º)C'
        ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

        hum = extraer_valor(html, [
            r'class=["\']Humedad["\'][^>]*>\s*([0-9.,]+)',
            r'(?:°|º)C\s+([0-9.,]+)\s*%'
        ], min_val=0.0, max_val=100.0)

        viento = extraer_valor(html, [
            r'([0-9.,]+)\s*km/h\s+[A-Z]{1,3}\b',
            r'Viento[^0-9]{0,40}([0-9.,]+)\s*km/h'
        ], min_val=0.0, max_val=250.0)

        racha = extraer_valor(html, [
            r'km/h\s+[A-Z]{1,3}\s+([0-9.,]+)\s*km/h',
            r'Racha[^0-9]{0,40}([0-9.,]+)\s*km/h'
        ], min_val=0.0, max_val=300.0)

        lluvia = extraer_valor(html, [
            r'([0-9.,]+)\s*mm\s*Diaria',
            r'([0-9.,]+)\s*(?:mm|l/m)'
        ], 0.0, min_val=0.0, max_val=500.0)

        intensidad_lluvia = extraer_valor(html, [
            r'(?:Intensidad|Tasa|Rate)[^0-9]{0,35}([0-9.,]+)\s*(?:mm/h|l/m)',
            r'([0-9.,]+)\s*mm/h'
        ], 0.0, min_val=0.0, max_val=400.0)

        altitud_web = extraer_valor(html, [
            r'(?:Altitud|Elevaci[oó]n)[^0-9]{0,40}([0-9.,]+)\s*m\b'
        ], min_val=0.0, max_val=3000.0)

        presion = extraer_valor(html, [
            r'([0-9.,]+)\s*hPa'
        ], min_val=850.0, max_val=1080.0)

        altitud_final = est.get("altitud")
        if altitud_final is None and altitud_web is not None:
            altitud_final = int(round(altitud_web))

        online = es_temp_valida(temp)
        return {
            "id": eid,
            "nombre": est["nombre"],
            "zona": est.get("zona", "Sorbas"),
            "altitud": altitud_final,
            "lat": est.get("lat"),
            "lon": est.get("lon"),
            "online": online,
            "temp": temp if online else None,
            "temp_max_dia_web": temp_max_dia_web,
            "temp_min_dia_web": temp_min_dia_web,
            "hum": hum,
            "viento": viento,
            "racha": racha,
            "lluvia": lluvia,
            "intensidad_lluvia": round(intensidad_lluvia, 1),
            "presion": presion
        }
    except Exception as e:
        return {
            "id": eid,
            "nombre": est["nombre"],
            "zona": est.get("zona", "Sorbas"),
            "altitud": est.get("altitud"),
            "lat": est.get("lat"),
            "lon": est.get("lon"),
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
        datos_previos = {"historial": {}, "estaciones": []}

    historial = datos_previos.get("historial", {})

    ahora_utc = datetime.now(timezone.utc)
    ahora_es = ahora_utc + timedelta(hours=1)
    hoy_prefix = ahora_es.strftime("%d/%m")
    marca_tiempo = ahora_es.strftime("%d/%m %H:%M")
    hora_actual_txt = ahora_es.strftime("%H:%M")

    with ThreadPoolExecutor(max_workers=12) as pool:
        resultados = list(pool.map(consultar_estacion, estaciones))

    altitudes_unicas = {r.get("altitud") for r in resultados}
    mapa_predicciones = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futuros = {alt: pool.submit(obtener_prediccion_24h, alt) for alt in altitudes_unicas}
        for alt, fut in futuros.items():
            mapa_predicciones[alt] = fut.result()

    for r in resultados:
        eid = r["id"]
        if eid not in historial:
            historial[eid] = []

        historial[eid] = [
            p for p in historial[eid]
            if es_temp_valida(p.get("temp"))
        ]

        r["prediccion_24h"] = mapa_predicciones.get(r.get("altitud"))

        lluvia_hoy = r.get("lluvia") or 0.0
        intensidad_val = r.get("intensidad_lluvia") or 0.0
        if intensidad_val == 0.0 and historial[eid]:
            ultimo_punto = historial[eid][-1]
            lluvia_previa = ultimo_punto.get("lluvia")
            if lluvia_previa is not None and lluvia_hoy > lluvia_previa:
                intensidad_val = round((lluvia_hoy - lluvia_previa) * 4.0, 1)
        r["intensidad_lluvia"] = intensidad_val

        if r.get("online") and es_temp_valida(r.get("temp")):
            historial[eid].append({
                "t": marca_tiempo,
                "temp": r["temp"],
                "hum": r["hum"],
                "viento": r["viento"],
                "racha": r["racha"],
                "lluvia": r["lluvia"],
                "intensidad_lluvia": r["intensidad_lluvia"],
                "presion": r["presion"]
            })
            historial[eid] = historial[eid][-MAX_PUNTOS_HISTORIAL:]

        puntos_hoy = [p for p in historial[eid] if p.get("t", "").startswith(hoy_prefix)]

        candidatos_max_t = []
        candidatos_min_t = []
        for p in puntos_hoy:
            if es_temp_valida(p.get("temp")):
                h_p = p.get("t", "")[-5:]
                candidatos_max_t.append((p["temp"], h_p))
                candidatos_min_t.append((p["temp"], h_p))

        if es_temp_valida(r.get("temp")):
            candidatos_max_t.append((r["temp"], hora_actual_txt))
            candidatos_min_t.append((r["temp"], hora_actual_txt))
        if es_temp_valida(r.get("temp_max_dia_web")):
            candidatos_max_t.append((r["temp_max_dia_web"], hora_actual_txt))
        if es_temp_valida(r.get("temp_min_dia_web")):
            candidatos_min_t.append((r["temp_min_dia_web"], hora_actual_txt))

        if candidatos_max_t:
            best_max = max(candidatos_max_t, key=lambda item: item[0])
            r["temp_max"] = best_max[0]
            r["hora_temp_max"] = best_max[1]
        else:
            r["temp_max"] = None
            r["hora_temp_max"] = None

        if candidatos_min_t:
            best_min = min(candidatos_min_t, key=lambda item: item[0])
            r["temp_min"] = best_min[0]
            r["hora_temp_min"] = best_min[1]
        else:
            r["temp_min"] = None
            r["hora_temp_min"] = None

        candidatos_racha = [
            ((p.get("racha") if p.get("racha") is not None else p.get("viento")), p.get("t", "")[-5:])
            for p in puntos_hoy
            if (p.get("racha") is not None or p.get("viento") is not None)
        ]
        racha_actual = r.get("racha") if r.get("racha") is not None else r.get("viento")
        if racha_actual is not None:
            candidatos_racha.append((racha_actual, hora_actual_txt))
        if candidatos_racha:
            best_racha = max(candidatos_racha, key=lambda item: item[0])
            r["racha_max_dia"] = best_racha[0]
            r["hora_racha_max"] = best_racha[1]
        else:
            r["racha_max_dia"] = None
            r["hora_racha_max"] = None

        candidatos_int = [
            (p.get("intensidad_lluvia", 0.0), p.get("t", "")[-5:])
            for p in puntos_hoy
        ]
        candidatos_int.append((r["intensidad_lluvia"], hora_actual_txt))
        best_int = max(candidatos_int, key=lambda item: item[0])
        r["intensidad_max_dia"] = best_int[0]
        r["hora_intensidad_max"] = best_int[1] if best_int[0] > 0 else "--:--"

        r.pop("temp_max_dia_web", None)
        r.pop("temp_min_dia_web", None)

    salida = {
        "actualizado_iso": ahora_utc.isoformat(),
        "actualizado_texto": hora_actual_txt,
        "estaciones": resultados,
        "historial": historial
    }

    with open(ARCHIVO_SALIDA, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
