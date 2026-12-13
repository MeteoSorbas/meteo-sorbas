import html as htmllib, json, re, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

URL_BASE = "https://redmeteo.ametse.org/estacion.php?eid="
LAT, LON = 37.0976, -2.1235
WMO = {0:"Despejado",1:"Poco nuboso",2:"Poco nuboso",3:"Nuboso",45:"Niebla",48:"Niebla",
       51:"Llovizna",53:"Llovizna",55:"Llovizna",61:"Lluvia",63:"Lluvia",65:"Lluvia",
       71:"Nieve",73:"Nieve",75:"Nieve",80:"Lluvia",81:"Lluvia",82:"Lluvia",95:"Tormenta",96:"Tormenta",99:"Tormenta"}

def valido(v):
    return v is not None and -20.0 <= v <= 52.0

def num(texto, patrones, default=None, lo=None, hi=None):
    for p in patrones:
        m = re.search(p, texto, re.I | re.S)
        if m:
            try:
                v = float(m.group(1).replace(",", "."))
                if (lo is None or v >= lo) and (hi is None or v <= hi):
                    return v
            except ValueError:
                pass
    return default

def num_y_hora(texto, patrones, lo=None, hi=None):
    for p in patrones:
        m = re.search(p, texto, re.I | re.S)
        if m:
            try:
                v = float(m.group(1).replace(",", "."))
                if (lo is None or v >= lo) and (hi is None or v <= hi):
                    hr = m.group(2) if m.lastindex and m.lastindex >= 2 else None
                    return v, hr
            except ValueError:
                pass
    return None, None

def prediccion_24h(alt):
    elev = f"&elevation={int(alt)}" if alt is not None else ""
    url = f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}&hourly=temperature_2m,precipitation_probability,weather_code&timezone=Europe%2FMadrid&forecast_days=2{elev}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "MeteoSorbas/1.0"}), timeout=10) as r:
            h = json.loads(r.read().decode()).get("hourly", {})
        ahora = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00")
        i0 = next((i for i, t in enumerate(h.get("time", [])) if t >= ahora), 0)
        ts, tm, pr, cd = h["time"][i0:i0+24], h["temperature_2m"][i0:i0+24], h["precipitation_probability"][i0:i0+24], h["weather_code"][i0:i0+24]
        temps = [x for x in tm if x is not None]
        if not temps:
            return None
        code = max((c for c in cd if c is not None), default=0)
        return {
            "code": code, "texto": WMO.get(code, "Variable"),
            "temp_min": round(min(temps), 1), "temp_max": round(max(temps), 1),
            "prob_lluvia": max((p for p in pr if p is not None), default=0),
            "tramos": [{"hora": ts[k][-5:], "temp": round(tm[k], 1) if tm[k] is not None else None, "prob": pr[k] or 0, "code": cd[k] or 0} for k in range(0, min(24, len(ts)), 3)]
        }
    except Exception:
        return None

def leer_estacion(est):
    eid = est["id"]
    ultimo_err = ""
    for intento in range(2):
        try:
            if intento > 0:
                time.sleep(1.5)
            req = urllib.request.Request(f"{URL_BASE}{eid}", headers={"User-Agent": "Mozilla/5.0 (MeteoSorbas/1.0)"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw_html = r.read().decode("iso-8859-1", errors="ignore")

            html = htmllib.unescape(raw_html)
            sin_js = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', html, flags=re.I | re.S)
            txt = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', sin_js)).strip()

            # Hora oficial reportada por la propia estación en AMETSE (ej. "13/12/2026 10:37")
            m_hr_est = re.search(r'\d{2}/\d{2}/\d{4}\s+(\d{2}:\d{2})', txt)
            hora_est = m_hr_est.group(1) if m_hr_est else None

            temp = num(html, [r'class=["\']?Temperatura["\']?[^>]*>[^0-9\-]*([\-0-9.,]+)'], lo=-20, hi=52)
            if temp is None:
                temp = num(txt, [r'([\-0-9]+(?:[.,][0-9]+)?)\s*(?:°|º)\s*C'], lo=-20, hi=52)

            tmax, h_tmax = num_y_hora(html, [
                r'class=["\']?thmax["\']?[^>]*>[^0-9\-]*([\-0-9.,]+)(?:[^0-9<]{0,25}(\d{2}:\d{2}))?'
            ], lo=-20, hi=52)
            if tmax is None:
                tmax, h_tmax = num_y_hora(txt, [
                    r'([\-0-9]+(?:[.,][0-9]+)?)\s*(?:°|º)\s*C\s*/\s*[0-9.,]+\s*%(?:\s*\(?(\d{2}:\d{2})\)?)?\s+[\-0-9.,]+\s*(?:°|º)\s*C'
                ], lo=-20, hi=52)

            tmin, h_tmin = num_y_hora(html, [
                r'class=["\']?thmin["\']?[^>]*>[^0-9\-]*([\-0-9.,]+)(?:[^0-9<]{0,25}(\d{2}:\d{2}))?'
            ], lo=-20, hi=52)
            if tmin is None:
                tmin, h_tmin = num_y_hora(txt, [
                    r'[\-0-9.,]+\s*(?:°|º)\s*C\s*/\s*[0-9.,]+\s*%\s+([\-0-9]+(?:[.,][0-9]+)?)\s*(?:°|º)\s*C(?:\s*\(?(\d{2}:\d{2})\)?)?'
                ], lo=-20, hi=52)

            hum = num(html, [r'class=["\']?Humedad["\']?[^>]*>[^0-9]*([0-9.,]+)'], lo=0, hi=100)
            if hum is None:
                hum = num(txt, [r'(?:°|º)\s*C\s+([0-9]+(?:[.,][0-9]+)?)\s*%'], lo=0, hi=100)

            viento, racha, h_racha = None, None, None
            m_vr = re.search(
                r'([0-9]+(?:[.,][0-9]+)?)\s*km/h\s+[A-Z]{1,3}\s+(?:[0-9.,]+\s*\|\s*)?([0-9]+(?:[.,][0-9]+)?)\s*km/h(?:\s*\(?(\d{2}:\d{2})\)?)?',
                txt, re.I
            )
            if m_vr:
                viento = float(m_vr.group(1).replace(",", "."))
                racha = float(m_vr.group(2).replace(",", "."))
                h_racha = m_vr.group(3)
            else:
                kmh = [float(x.replace(",", ".")) for x in re.findall(r'([0-9]+(?:[.,][0-9]+)?)\s*km/h', txt, re.I)]
                if kmh:
                    viento, racha = kmh[0], max(kmh)

            lluvia = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*mm\s*Diaria', r'([0-9]+(?:[.,][0-9]+)?)\s*(?:mm|l/m)'], 0.0, lo=0, hi=500)
            lluvia_anual = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*mm\s*Anual', r'(?:Anual|A[ñn]o)[^0-9]{0,25}([0-9]+(?:[.,][0-9]+)?)\s*mm'], 0.0, lo=0, hi=5000)
            intensidad = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*mm/h'], 0.0, lo=0, hi=400)
            presion = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*hPa'], lo=850, hi=1080)
            alt = est.get("altitud") or num(txt, [r'(?:Altitud|Elevaci[oó]n)[^0-9]{0,25}([0-9]+(?:[.,][0-9]+)?)\s*m\b'], lo=0, hi=3000)

            online = valido(temp)
            if not online and intento == 0:
                continue
            return {
                "id": eid, "nombre": est["nombre"], "zona": est.get("zona", "Sorbas"),
                "altitud": int(round(alt)) if alt is not None else None,
                "lat": est.get("lat"), "lon": est.get("lon"), "online": online,
                "hora_estacion": hora_est,
                "temp": temp if online else None, "_tmax": tmax, "_htmax": h_tmax, "_tmin": tmin, "_htmin": h_tmin,
                "hum": round(hum, 1) if hum is not None else None,
                "viento": round(viento, 1) if viento is not None else None,
                "racha": round(racha, 1) if racha is not None else None, "_hracha": h_racha,
                "lluvia": round(lluvia, 1),
                "lluvia_anual": round(lluvia_anual, 1),
                "intensidad_lluvia": round(intensidad, 1),
                "presion": round(presion, 1) if presion is not None else None
            }
        except Exception as e:
            ultimo_err = str(e)
    return {"id": eid, "nombre": est["nombre"], "zona": est.get("zona", "Sorbas"),
            "altitud": est.get("altitud"), "lat": est.get("lat"), "lon": est.get("lon"),
            "online": False, "intensidad_lluvia": 0.0, "lluvia_anual": 0.0, "error": ultimo_err}

def main():
    estaciones = json.load(open("estaciones.json", encoding="utf-8"))
    try:
        prev = json.load(open("datos.json", encoding="utf-8"))
    except Exception:
        prev = {}
    historial = prev.get("historial", {})
    prev_est = {e["id"]: e for e in prev.get("estaciones", [])}

    utc = datetime.now(timezone.utc)
    es = utc + timedelta(hours=1)
    hoy, hora_bot = es.strftime("%d/%m"), es.strftime("%H:%M")

    with ThreadPoolExecutor(max_workers=4) as pool:
        res = list(pool.map(leer_estacion, estaciones))
    with ThreadPoolExecutor(max_workers=6) as pool:
        preds = dict(zip({r.get("altitud") for r in res}, pool.map(prediccion_24h, {r.get("altitud") for r in res})))

    for r in res:
        eid = r["id"]
        ant = prev_est.get(eid, {})
        hora_reg = r.get("hora_estacion") or hora_bot
        marca = f"{hoy} {hora_reg}"

        hist = [p for p in historial.get(eid, []) if valido(p.get("temp"))]
        r["prediccion_24h"] = preds.get(r.get("altitud"))

        ll = r.get("lluvia") or 0.0
        intens = r.get("intensidad_lluvia", 0.0)
        if intens == 0.0 and hist and hist[-1].get("lluvia") is not None and ll > hist[-1]["lluvia"]:
            intens = round((ll - hist[-1]["lluvia"]) * 4.0, 1)
        r["intensidad_lluvia"] = intens

        # Evitar duplicar el mismo minuto si la estación aún no ha enviado nuevo reporte
        if r.get("online"):
            if hist and hist[-1].get("t") == marca:
                hist[-1] = {"t": marca, "temp": r["temp"], "hum": r["hum"], "viento": r["viento"],
                            "racha": r["racha"], "lluvia": r["lluvia"], "intensidad_lluvia": intens, "presion": r["presion"]}
            else:
                hist.append({"t": marca, "temp": r["temp"], "hum": r["hum"], "viento": r["viento"],
                             "racha": r["racha"], "lluvia": r["lluvia"], "intensidad_lluvia": intens, "presion": r["presion"]})
            hist = hist[-2016:]
        historial[eid] = hist

        p_hoy = [p for p in hist if p.get("t", "").startswith(hoy)]
        tmax_web, htmax_web = r.pop("_tmax", None), r.pop("_htmax", None)
        tmin_web, htmin_web = r.pop("_tmin", None), r.pop("_htmin", None)
        hracha_web = r.pop("_hracha", None)

        # Máxima del día: priorizar hora publicada por AMETSE, luego historial, y conservar hora previa si el valor ya existía
        c_max = [(p["temp"], p["t"][-5:]) for p in p_hoy if valido(p.get("temp"))]
        if valido(r.get("temp")):
            c_max.append((r["temp"], hora_reg))
        if valido(tmax_web):
            h_cand = htmax_web or (ant.get("hora_temp_max") if ant.get("temp_max") == tmax_web and ant.get("hora_temp_max") else hora_reg)
            c_max.append((tmax_web, h_cand))
        if c_max:
            # En caso de empate de temperatura, quedarnos con la hora más temprana en que se alcanzó
            best_max = max(c_max, key=lambda x: (x[0], -int(x[1].replace(":", "")) if ":" in x[1] else 0))
            r["temp_max"], r["hora_temp_max"] = best_max[0], best_max[1]
        else:
            r["temp_max"], r["hora_temp_max"] = None, None

        # Mínima del día: igual, conservar hora original en que ocurrió
        c_min = [(p["temp"], p["t"][-5:]) for p in p_hoy if valido(p.get("temp"))]
        if valido(r.get("temp")):
            c_min.append((r["temp"], hora_reg))
        if valido(tmin_web):
            h_cand = htmin_web or (ant.get("hora_temp_min") if ant.get("temp_min") == tmin_web and ant.get("hora_temp_min") else hora_reg)
            c_min.append((tmin_web, h_cand))
        if c_min:
            best_min = min(c_min, key=lambda x: (x[0], int(x[1].replace(":", "")) if ":" in x[1] else 9999))
            r["temp_min"], r["hora_temp_min"] = best_min[0], best_min[1]
        else:
            r["temp_min"], r["hora_temp_min"] = None, None

        # Racha máxima del día: conservar hora exacta en que se registró el máximo
        c_rac = [(p.get("racha") if p.get("racha") is not None else p.get("viento"), p["t"][-5:]) for p in p_hoy if (p.get("racha") is not None or p.get("viento") is not None)]
        rac_act = r.get("racha") if r.get("racha") is not None else r.get("viento")
        if rac_act is not None:
            h_rcand = hracha_web or (ant.get("hora_racha_max") if ant.get("racha_max_dia") == rac_act and ant.get("hora_racha_max") else hora_reg)
            c_rac.append((rac_act, h_rcand))
        if c_rac:
            best_r = max(c_rac, key=lambda x: (x[0], -int(x[1].replace(":", "")) if ":" in x[1] else 0))
            r["racha_max_dia"], r["hora_racha_max"] = best_r[0], best_r[1]
            if r["racha"] is None or best_r[0] > r["racha"]:
                r["racha"] = best_r[0]
        else:
            r["racha_max_dia"], r["hora_racha_max"] = None, None

        # Intensidad máxima del día
        c_int = [(p.get("intensidad_lluvia", 0.0), p["t"][-5:]) for p in p_hoy]
        if intens > 0:
            h_icand = ant.get("hora_intensidad_max") if ant.get("intensidad_max_dia") == intens and ant.get("hora_intensidad_max") not in (None, "--:--") else hora_reg
            c_int.append((intens, h_icand))
        if c_int:
            best_i = max(c_int, key=lambda x: x[0])
            r["intensidad_max_dia"], r["hora_intensidad_max"] = best_i[0], (best_i[1] if best_i[0] > 0 else "--:--")
        else:
            r["intensidad_max_dia"], r["hora_intensidad_max"] = 0.0, "--:--"

    json.dump({"actualizado_iso": utc.isoformat(), "actualizado_texto": hora_bot, "estaciones": res, "historial": historial},
              open("datos.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
