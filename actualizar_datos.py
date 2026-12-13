import html as htmllib, json, re, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

URL_BASE = "https://redmeteo.ametse.org/estacion.php?eid="
LAT, LON = 37.0976, -2.1235
WMO = {0:"Despejado",1:"Poco nuboso",2:"Poco nuboso",3:"Nuboso",45:"Niebla",48:"Niebla",
       51:"Llovizna",53:"Llovizna",55:"Llovizna",61:"Lluvia",63:"Lluvia",65:"Lluvia",
       71:"Nieve",73:"Nieve",75:"Nieve",80:"Lluvia",81:"Lluvia",82:"Lluvia",95:"Tormenta",96:"Tormenta",99:"Tormenta"}

def valido(v):
    return v is not None and -20.0 <= v <= 52.0

def to_f(s):
    try:
        return float(str(s).replace(",", "."))
    except Exception:
        return None

def num(texto, patrones, default=None, lo=None, hi=None):
    for p in patrones:
        m = re.search(p, texto, re.I | re.S)
        if m:
            v = to_f(m.group(1))
            if v is not None and (lo is None or v >= lo) and (hi is None or v <= hi):
                return v
    return default

def hora_valida(h):
    return bool(h and isinstance(h, str) and re.match(r'^[0-2]\d:[0-5]\d$', h.strip()))

def hora_a_min(h):
    if not hora_valida(h):
        return 9999
    hh, mm = map(int, h.strip().split(":"))
    return hh * 60 + mm

def extraer_serie_ametse(raw_html, eid):
    """Extrae pares (hora HH:MM, valor) de los scripts de gráficas de AMETSE o su endpoint auxiliar."""
    fuentes = [raw_html]
    for ruta in (f"graficas_datos.php?eid={eid}", f"datos_grafica.php?eid={eid}", f"ajax/datos_estacion.php?eid={eid}"):
        try:
            req = urllib.request.Request(f"https://redmeteo.ametse.org/{ruta}", headers={"User-Agent": "Mozilla/5.0 (MeteoSorbas/1.0)"})
            with urllib.request.urlopen(req, timeout=8) as r:
                fuentes.append(r.read().decode("iso-8859-1", errors="ignore"))
        except Exception:
            pass

    serie = []
    for src in fuentes:
        # Formato 1: pares explícitos ["HH:MM", 12.5] o ["dd/mm HH:MM", 12.5] o {x: "HH:MM", y: 12.5}
        for h, v in re.findall(r'["\'](?:\d{2}/\d{2}\s+)?([0-2]\d:[0-5]\d)(?::\d{2})?["\']\s*[,:]\s*(?:y\s*:\s*)?([\-0-9]+(?:\.[0-9]+)?)', src):
            fv = to_f(v)
            if valido(fv):
                serie.append((h, fv))

        # Formato 2: arrays paralelos labels: ["00:00", "00:10", ...] y data: [8.1, 8.0, ...]
        m_lbl = re.search(r'(?:labels|categories)\s*:\s*\[([^\]]+)\]', src, re.I)
        m_dat = re.search(r'(?:data|series)\s*:\s*\[([\-0-9.,\s]+)\]', src, re.I)
        if m_lbl and m_dat:
            horas = re.findall(r'([0-2]\d:[0-5]\d)', m_lbl.group(1))
            vals = [to_f(x) for x in m_dat.group(1).split(",") if to_f(x) is not None]
            if len(horas) == len(vals) and len(horas) >= 4:
                for h, fv in zip(horas, vals):
                    if valido(fv):
                        serie.append((h, fv))
        if serie:
            break
    return serie

def calcular_extremo(p_hoy, campo, modo="max", val_act=None, hora_act=None, val_web=None, val_prev=None, hora_prev=None, solo_positivo=False):
    h_act_ok = hora_act.strip() if hora_valida(hora_act) else None
    h_prev_ok = hora_prev.strip() if hora_valida(hora_prev) else None

    cands_hist = []
    for p in p_hoy:
        v = p.get(campo)
        hr = p.get("t", "")[-5:].strip()
        if v is not None and hora_valida(hr) and (not solo_positivo or v > 0):
            cands_hist.append((v, hr))

    best_val = None
    for v in (val_act, val_web, val_prev):
        if v is not None and (not solo_positivo or v > 0):
            if best_val is None or (modo == "max" and v > best_val) or (modo == "min" and v < best_val):
                best_val = v
    for v, _ in cands_hist:
        if best_val is None or (modo == "max" and v > best_val) or (modo == "min" and v < best_val):
            best_val = v

    if best_val is None:
        return (0.0, "--:--") if solo_positivo else (None, "--:--")

    # 1. Buscar la hora más temprana en el historial real (incluyendo datos de gráfica de AMETSE)
    en_hist = [hr for v, hr in cands_hist if abs(v - best_val) < 0.01]
    if en_hist:
        return best_val, min(en_hist, key=hora_a_min)

    # 2. Si ya teníamos este mismo extremo hoy con una hora válida distinta de la lectura actual, conservarla
    if val_prev is not None and abs(best_val - val_prev) < 0.01 and h_prev_ok and h_prev_ok != h_act_ok:
        return best_val, h_prev_ok

    # 3. Solo si el valor actual supera estrictamente al extremo previo en este reporte
    supera = (
        val_act is not None
        and abs(best_val - val_act) < 0.01
        and (val_web is None or (modo == "max" and val_act > val_web) or (modo == "min" and val_act < val_web))
        and (val_prev is None or (modo == "max" and val_act > val_prev) or (modo == "min" and val_act < val_prev))
    )
    if supera and h_act_ok:
        return best_val, h_act_ok

    return best_val, "--:--"

def extraer_imagen_estacion(html, eid):
    descartar = ("logo", "icono", "icon", "banner", "bandera", "flag", "header", "cabecera", "sprite", "wunder", "aemet", "tiempo/", "weather/", "favicon", "boton", "button")
    rutas = re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', html, re.I)
    rutas += re.findall(r'<a[^>]+href=["\']([^"\']+\.(?:jpg|jpeg|png|webp)(?:\?[^"\']*)?)["\']', html, re.I)
    rutas += re.findall(r'url\(["\']?([^"\'\)]+\.(?:jpg|jpeg|png|webp)(?:\?[^"\'\)]*)?)["\']?\)', html, re.I)

    candidatas = []
    for src in rutas:
        low = src.lower().split("?")[0]
        if not any(low.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")) or any(bad in low for bad in descartar):
            continue
        url_abs = urllib.parse.urljoin("https://redmeteo.ametse.org/", src)
        if url_abs.startswith("http://"):
            url_abs = "https://" + url_abs[7:]
        peso = 1 + (3 if eid.lower() in low else 0) + (2 if any(k in low for k in ("foto", "estacion", "img_est", "galeria", "imagenes")) else 0)
        candidatas.append((peso, url_abs))
    candidatas.sort(key=lambda x: x[0], reverse=True)
    return candidatas[0][1] if candidatas else None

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
            img_est = est.get("imagen") or extraer_imagen_estacion(html, eid)
            serie_ametse = extraer_serie_ametse(html, eid)

            sin_js = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', html, flags=re.I | re.S)
            txt = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', sin_js)).strip()

            m_hr_est = re.search(r'\d{2}/\d{2}/\d{4}\s+([0-2]\d:[0-5]\d)', txt)
            hora_est = m_hr_est.group(1) if m_hr_est else None

            todas_temps = [to_f(x) for x in re.findall(r'([\-0-9]+(?:[.,][0-9]+)?)\s*(?:°|º)\s*C', txt, re.I) if valido(to_f(x))]
            todos_pcts = [to_f(x) for x in re.findall(r'([0-9]+(?:[.,][0-9]+)?)\s*%', txt, re.I) if to_f(x) is not None and 0.0 <= to_f(x) <= 100.0]

            temp = num(sin_js, [r'class=["\']?Temperatura["\']?[^>]*>[^0-9\-]*([\-0-9.,]+)'], lo=-20, hi=52)
            if temp is None and todas_temps:
                temp = todas_temps[0]

            hum = num(sin_js, [r'class=["\']?Humedad["\']?[^>]*>[^0-9]*([0-9.,]+)'], lo=0, hi=100)
            if hum is None and todos_pcts:
                hum = todos_pcts[0]

            tmax, tmin, hmax, hmin = None, None, None, None
            pares_ext = re.findall(r'([\-0-9]+(?:[.,][0-9]+)?)\s*(?:°|º)\s*C\s*/\s*([0-9]+(?:[.,][0-9]+)?)\s*%', txt, re.I)
            if len(pares_ext) >= 1:
                v_t, v_h = to_f(pares_ext[0][0]), to_f(pares_ext[0][1])
                if valido(v_t): tmax = v_t
                if v_h is not None and 0 <= v_h <= 100: hmax = v_h
            if len(pares_ext) >= 2:
                v_t, v_h = to_f(pares_ext[1][0]), to_f(pares_ext[1][1])
                if valido(v_t): tmin = v_t
                if v_h is not None and 0 <= v_h <= 100: hmin = v_h

            viento, racha = None, None
            m_vr = re.search(r'([0-9]+(?:[.,][0-9]+)?)\s*km/h\s+[A-Z]{1,3}\s+(?:[0-9.,]+\s*\|\s*)?([0-9]+(?:[.,][0-9]+)?)\s*km/h', txt, re.I)
            if m_vr:
                viento, racha = to_f(m_vr.group(1)), to_f(m_vr.group(2))
            else:
                kmh = [to_f(x) for x in re.findall(r'([0-9]+(?:[.,][0-9]+)?)\s*km/h', txt, re.I) if to_f(x) is not None]
                if len(kmh) >= 2:
                    viento, racha = kmh[0], max(kmh)
                elif len(kmh) == 1:
                    viento, racha = kmh[0], kmh[0]

            lluvia = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*mm\s*Diaria', r'([0-9]+(?:[.,][0-9]+)?)\s*(?:mm|l/m)'], 0.0, lo=0, hi=500)
            lluvia_anual = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*mm\s*Anual', r'(?:Anual|A[ñn]o)[^0-9]{0,25}([0-9]+(?:[.,][0-9]+)?)\s*mm'], 0.0, lo=0, hi=5000)
            intensidad = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*mm/h'], 0.0, lo=0, hi=400)
            presion = num(txt, [r'([0-9]+(?:[.,][0-9]+)?)\s*hPa', r'([0-9]+(?:[.,][0-9]+)?)\s*mb\b'], lo=850, hi=1080)
            alt = est.get("altitud") or num(txt, [r'(?:Altitud|Elevaci[oó]n)[^0-9]{0,25}([0-9]+(?:[.,][0-9]+)?)\s*m\b'], lo=0, hi=3000)

            online = valido(temp)
            if not online and intento == 0:
                continue
            return {
                "id": eid, "nombre": est["nombre"], "zona": est.get("zona", "Sorbas"),
                "altitud": int(round(alt)) if alt is not None else None,
                "lat": est.get("lat"), "lon": est.get("lon"), "online": online,
                "imagen": img_est, "hora_estacion": hora_est,
                "temp": round(temp, 1) if online else None,
                "_web": {"tmax": tmax, "tmin": tmin, "hmax": hmax, "hmin": hmin, "racha": racha, "int": intensidad},
                "_serie_ametse": serie_ametse,
                "hum": round(hum, 1) if hum is not None else None,
                "viento": round(viento, 1) if viento is not None else None,
                "racha": round(racha, 1) if racha is not None else None,
                "lluvia": round(lluvia, 1), "lluvia_anual": round(lluvia_anual, 1),
                "intensidad_lluvia": round(intensidad, 1),
                "presion": round(presion, 1) if presion is not None else None
            }
        except Exception as e:
            ultimo_err = str(e)
    return {"id": eid, "nombre": est["nombre"], "zona": est.get("zona", "Sorbas"),
            "altitud": est.get("altitud"), "lat": est.get("lat"), "lon": est.get("lon"),
            "imagen": est.get("imagen"), "online": False, "intensidad_lluvia": 0.0, "lluvia_anual": 0.0, "error": ultimo_err}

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
    es_mismo_dia = (prev.get("fecha_dia") == hoy) or any(
        p.get("t", "").startswith(hoy) for h in historial.values() for p in h[-5:]
    )

    with ThreadPoolExecutor(max_workers=4) as pool:
        res = list(pool.map(leer_estacion, estaciones))
    with ThreadPoolExecutor(max_workers=6) as pool:
        preds = dict(zip({r.get("altitud") for r in res}, pool.map(prediccion_24h, {r.get("altitud") for r in res})))

    for r in res:
        eid = r["id"]
        ant_raw = prev_est.get(eid, {})
        ant = ant_raw if es_mismo_dia else {}
        if not r.get("imagen") and ant_raw.get("imagen"):
            r["imagen"] = ant_raw["imagen"]

        web = r.pop("_web", {})
        serie_ametse = r.pop("_serie_ametse", [])
        hora_reg = r.get("hora_estacion") if hora_valida(r.get("hora_estacion")) else hora_bot
        r["hora_estacion"] = hora_reg
        marca = f"{hoy} {hora_reg}"

        hist = [p for p in historial.get(eid, []) if valido(p.get("temp"))]
        # Si AMETSE devolvió la serie diaria de la gráfica, incorporarla al historial del día
        horas_existentes = {p.get("t") for p in hist}
        for h_s, t_s in serie_ametse:
            t_marca = f"{hoy} {h_s}"
            if t_marca not in horas_existentes and hora_a_min(h_s) <= hora_a_min(hora_reg):
                hist.append({"t": t_marca, "temp": round(t_s, 1)})
                horas_existentes.add(t_marca)
        hist.sort(key=lambda p: (p.get("t", "")[:5], hora_a_min(p.get("t", "")[-5:])))

        r["prediccion_24h"] = preds.get(r.get("altitud"))

        ll = r.get("lluvia") or 0.0
        intens = r.get("intensidad_lluvia", 0.0)
        if intens == 0.0 and hist and hist[-1].get("lluvia") is not None and ll > hist[-1]["lluvia"]:
            intens = round((ll - hist[-1]["lluvia"]) * 4.0, 1)
        r["intensidad_lluvia"] = intens

        p_hoy = [p for p in hist if p.get("t", "").startswith(hoy)]

        r["temp_max"], r["hora_temp_max"] = calcular_extremo(p_hoy, "temp", "max", r.get("temp"), hora_reg, web.get("tmax"), ant.get("temp_max"), ant.get("hora_temp_max"))
        r["temp_min"], r["hora_temp_min"] = calcular_extremo(p_hoy, "temp", "min", r.get("temp"), hora_reg, web.get("tmin"), ant.get("temp_min"), ant.get("hora_temp_min"))
        r["racha_max_dia"], r["hora_racha_max"] = calcular_extremo(p_hoy, "racha", "max", r.get("racha"), hora_reg, web.get("racha"), ant.get("racha_max_dia"), ant.get("hora_racha_max"))
        if r["racha_max_dia"] is not None and (r["racha"] is None or r["racha_max_dia"] > r["racha"]):
            r["racha"] = r["racha_max_dia"]

        r["intensidad_max_dia"], r["hora_intensidad_max"] = calcular_extremo(p_hoy, "intensidad_lluvia", "max", intens, hora_reg, web.get("int"), ant.get("intensidad_max_dia"), ant.get("hora_intensidad_max"), solo_positivo=True)
        r["hum_max"], r["hora_hum_max"] = calcular_extremo(p_hoy, "hum", "max", r.get("hum"), hora_reg, web.get("hmax"), ant.get("hum_max"), ant.get("hora_hum_max"))
        r["hum_min"], r["hora_hum_min"] = calcular_extremo(p_hoy, "hum", "min", r.get("hum"), hora_reg, web.get("hmin"), ant.get("hum_min"), ant.get("hora_hum_min"))
        r["viento_max"], r["hora_viento_max"] = calcular_extremo(p_hoy, "viento", "max", r.get("viento"), hora_reg, None, ant.get("viento_max"), ant.get("hora_viento_max"))
        r["presion_max"], r["hora_presion_max"] = calcular_extremo(p_hoy, "presion", "max", r.get("presion"), hora_reg, None, ant.get("presion_max"), ant.get("hora_presion_max"))
        r["presion_min"], r["hora_presion_min"] = calcular_extremo(p_hoy, "presion", "min", r.get("presion"), hora_reg, None, ant.get("presion_min"), ant.get("hora_presion_min"))

        if r.get("online"):
            punto = {"t": marca, "temp": r["temp"], "hum": r["hum"], "viento": r["viento"],
                     "racha": r["racha"], "lluvia": r["lluvia"], "intensidad_lluvia": intens, "presion": r["presion"]}
            if hist and hist[-1].get("t") == marca:
                hist[-1] = punto
            else:
                hist.append(punto)
            hist = hist[-2016:]
        historial[eid] = hist

    json.dump({"fecha_dia": hoy, "actualizado_iso": utc.isoformat(), "actualizado_texto": hora_bot, "estaciones": res, "historial": historial},
              open("datos.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
