import json
import re
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

URL_BASE = "https://redmeteo.ametse.org/estacion.php?eid="
DOMINIO_FOTOS = "https://conociendosorbas.com"
LAT_SORBAS = 37.0976
LON_SORBAS = -2.1235
ARCHIVO_ESTACIONES = "estaciones.json"
ARCHIVO_SALIDA = "datos.json"
MAX_PUNTOS_HISTORIAL = 2016

TEMP_MIN_VALIDA = -20.0
TEMP_MAX_VALIDA = 52.0

FOTOS_RESPALDO = [
    "https://upload.wikimedia.org/wikipedia/commons/thumb/8/87/Sorbas_-_Casas_colgadas.jpg/1280px-Sorbas_-_Casas_colgadas.jpg",
    "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3e/Sorbas_Almer%C3%ADa.jpg/1280px-Sorbas_Almer%C3%ADa.jpg",
    "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a9/Karst_en_Yesos_de_Sorbas.jpg/1280px-Karst_en_Yesos_de_Sorbas.jpg"
]

PALABRAS_EXCLUIDAS = (
    "persona", "personas", "cara", "caras", "rostro", "retrato", "portrait",
    "selfie", "primer-plano", "primer_plano", "gente", "vecino", "vecinos",
    "grupo", "equipo", "autoridad", "alcalde", "concejal", "premio", "entrega",
    "acto", "reunion", "charla", "conferencia", "publico", "asistentes",
    "homenaje", "familia", "nino", "niño", "jugador", "participante",
    "cartel", "carteles", "poster", "folleto", "flyer", "banner", "anuncio",
    "programa", "horario", "bando", "aviso", "comunicado", "nota", "texto",
    "letra", "titulo", "portada", "cover", "captura", "screenshot", "pantalla",
    "infografia", "esquema", "diagrama", "tabla", "grafico", "mapa", "plano",
    "ficha", "diploma", "certificado", "invitacion", "entrada", "ticket",
    "tarifa", "precio", "menu", "normas", "bases", "convocatoria", "agenda",
    "logo", "icono", "icon", "qr", "avatar", "perfil", "escudo", "sello", "firma"
)

PALABRAS_PAISAJE = (
    "paisaje", "sorbas", "yesos", "karst", "rio", "aguas", "molinos",
    "casas", "colgadas", "mirador", "sierra", "barranco", "valle", "cueva",
    "naturaleza", "panoramica", "vista", "atardecer", "amanecer", "campo",
    "pedania", "pueblo", "entorno", "ruta", "sendero", "paraje", "almeria"
)


def es_temp_valida(val):
    return val is not None and TEMP_MIN_VALIDA <= val <= TEMP_MAX_VALIDA


def es_paisaje_valido(url, texto_alt="", exigir_palabra_paisaje=False):
    if not url:
        return False
    u_low = url.lower().split("?")[0]

    if not u_low.endswith((".jpg", ".jpeg", ".webp")):
        return False
    if any(ext in u_low for ext in ("-150x150", "-300x", "-100x", "-200x", "thumb", "favicon")):
        return False

    combinado = f"{u_low} {texto_alt.lower()}"
    if any(palabra in combinado for palabra in PALABRAS_EXCLUIDAS):
        return False

    if exigir_palabra_paisaje:
        return any(p in combinado for p in PALABRAS_PAISAJE)

    return True


def obtener_foto_diaria(fecha_str, datos_previos):
    if datos_previos.get("foto_fecha") == fecha_str and datos_previos.get("foto_fondo"):
        if DOMINIO_FOTOS in datos_previos["foto_fondo"]:
            return datos_previos["foto_fondo"]

    candidatas_prioritarias = []
    candidatas_generales = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    }

    try:
        api_wp = f"{DOMINIO_FOTOS}/wp-json/wp/v2/media?per_page=100&media_type=image"
        req = urllib.request.Request(api_wp, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            medios = json.loads(resp.read().decode("utf-8", errors="ignore"))

        for m in medios:
            src = m.get("source_url", "")
            titulo = (m.get("title") or {}).get("rendered", "")
            alt = m.get("alt_text", "")
            pie = (m.get("caption") or {}).get("rendered", "")
            detalles = m.get("media_details") or {}
            ancho = detalles.get("width", 0)
            alto = detalles.get("height", 0)

            if ancho and alto and (ancho < 800 or (ancho / alto) < 1.2):
                continue

            texto_completo = f"{titulo} {alt} {pie}"
            if es_paisaje_valido(src, texto_completo, exigir_palabra_paisaje=True):
                if src not in candidatas_prioritarias:
                    candidatas_prioritarias.append(src)
            elif es_paisaje_valido(src, texto_completo, exigir_palabra_paisaje=False):
                if src not in candidatas_generales:
                    candidatas_generales.append(src)
    except Exception:
        pass

    if not candidatas_prioritarias and not candidatas_generales:
        rutas_explorar = [
            f"{DOMINIO_FOTOS}/",
            f"{DOMINIO_FOTOS}/paisajes/",
            f"{DOMINIO_FOTOS}/naturaleza/",
            f"{DOMINIO_FOTOS}/lugares/",
            f"{DOMINIO_FOTOS}/sorbas/"
        ]
        for ruta in rutas_explorar:
            try:
                req = urllib.request.Request(ruta, headers=headers)
                with urllib.request.urlopen(req, timeout=12) as resp:
                    html = resp.read().decode("utf-8", errors="ignore")

                for match in re.finditer(r'https?://[^"\'\s<>]+\.(?:jpg|jpeg|webp)', html, re.IGNORECASE):
                    src = match.group(0)
                    if "conociendosorbas.com" not in src.lower():
                        continue
                    src_limpia = re.sub(r'-\d{2,4}x\d{2,4}(?=\.(?:jpg|jpeg|webp)$)', '', src, flags=re.IGNORECASE)
                    if es_paisaje_valido(src_limpia, "", exigir_palabra_paisaje=True):
                        if src_limpia not in candidatas_prioritarias:
                            candidatas_prioritarias.append(src_limpia)
                    elif es_paisaje_valido(src_limpia, "", exigir_palabra_paisaje=False):
                        if src_limpia not in candidatas_generales:
                            candidatas_generales.append(src_limpia)
            except Exception:
                continue

    pool_final = candidatas_prioritarias if candidatas_prioritarias else candidatas_generales
    dia_ano = datetime.now().timetuple().tm_yday

    if pool_final:
        return pool_final[dia_ano % len(pool_final)]

    return FOTOS_RESPALDO[dia_ano % len(FOTOS_RESPALDO)]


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


def extraer_extremos_ametse(html, eid, headers):
    """
    Extrae tanto extremos diarios (max_dia, min_dia) como anuales (max_anual, min_anual)
    analizando tablas de resumen (Hoy / Mes / Año) y bloques de texto de AMETSE.
    """
    max_dia = None
    min_dia = None
    max_anual = None
    min_anual = None
    muestra_debug = ""

    paginas_html = [html]
    urls_extra = [
        f"{URL_BASE}{eid}&periodo=anual",
        f"{URL_BASE}{eid}&tab=anual",
        f"https://redmeteo.ametse.org/extremos.php?eid={eid}"
    ]
    for u_ext in urls_extra:
        try:
            req = urllib.request.Request(u_ext, headers=headers)
            with urllib.request.urlopen(req, timeout=7) as resp:
                txt = resp.read().decode("utf-8", errors="ignore")
                if len(txt) > 500:
                    paginas_html.append(txt)
        except Exception:
            pass

    for doc in paginas_html:
        # 1. Analizar todas las tablas HTML
        for tabla in re.findall(r'<table[^>]*>(.*?)</table>', doc, re.IGNORECASE | re.DOTALL):
            tiene_anual = bool(re.search(r'\b(?:A[nñ]o|Anual|202\d)\b', tabla, re.IGNORECASE))
            filas = re.findall(r'<tr[^>]*>(.*?)</tr>', tabla, re.IGNORECASE | re.DOTALL)

            # Detectar índice de columna 'Año' / 'Anual' en la fila de cabecera si existe
            col_anual_idx = None
            if filas:
                cabeceras = re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', filas[0], re.IGNORECASE | re.DOTALL)
                for idx_c, cab in enumerate(cabeceras):
                    cab_txt = re.sub(r'<[^>]+>', ' ', cab).strip()
                    if re.search(r'\b(?:A[nñ]o|Anual)\b', cab_txt, re.IGNORECASE):
                        col_anual_idx = idx_c
                        break

            for fila in filas:
                fila_limpia = re.sub(r'<[^>]+>', ' ', fila)
                fila_limpia = re.sub(r'\s+', ' ', fila_limpia).strip()

                # Si la fila es de Temperatura (ej: "Temperatura | 15.2 | 18.4 | 39.8" o "Temp. Máx | Hoy | Mes | Año")
                if re.search(r'Temp', fila_limpia, re.IGNORECASE):
                    if not muestra_debug:
                        muestra_debug = fila_limpia[:160]

                    celdas = re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', fila, re.IGNORECASE | re.DOTALL)
                    # Si conocemos la columna exacta del Año:
                    if col_anual_idx is not None and col_anual_idx < len(celdas):
                        celda_anio = re.sub(r'<[^>]+>', ' ', celdas[col_anual_idx])
                        nums_celda = [
                            float(m.group(1).replace(",", "."))
                            for m in re.finditer(r'([\-]?[0-9]{1,2}[.,][0-9])', celda_anio)
                            if es_temp_valida(float(m.group(1).replace(",", ".")))
                        ]
                        if re.search(r'M[aá]x', fila_limpia, re.IGNORECASE) and nums_celda:
                            max_anual = max(nums_celda)
                        elif re.search(r'M[ií]n', fila_limpia, re.IGNORECASE) and nums_celda:
                            min_anual = min(nums_celda)
                        elif len(nums_celda) >= 2:
                            max_anual = max(nums_celda)
                            min_anual = min(nums_celda)

                    # Extracción general de números en la fila si la tabla menciona Año/Anual
                    valores_fila = [
                        float(m.group(1).replace(",", "."))
                        for m in re.finditer(r'([\-]?[0-9]{1,2}[.,][0-9])', fila_limpia)
                        if es_temp_valida(float(m.group(1).replace(",", ".")))
                    ]
                    if tiene_anual and valores_fila:
                        if re.search(r'M[aá]x', fila_limpia, re.IGNORECASE):
                            if max_anual is None:
                                max_anual = max(valores_fila)
                            if min_dia is None:
                                max_dia = valores_fila[0]
                        elif re.search(r'M[ií]n', fila_limpia, re.IGNORECASE):
                            if min_anual is None:
                                min_anual = min(valores_fila)
                            if min_dia is None:
                                min_dia = valores_fila[0]
                        elif len(valores_fila) >= 2:
                            if max_anual is None:
                                max_anual = max(valores_fila)
                            if min_anual is None:
                                min_anual = min(valores_fila)

                # Caso inverso: filas etiquetadas por periodo ("Hoy", "Mes", "Año") con columnas Máx / Mín
                if re.search(r'\b(?:A[nñ]o|Anual)\b', fila_limpia, re.IGNORECASE):
                    valores_fila = [
                        float(m.group(1).replace(",", "."))
                        for m in re.finditer(r'([\-]?[0-9]{1,2}[.,][0-9])\s*°?C', fila_limpia)
                        if es_temp_valida(float(m.group(1).replace(",", ".")))
                    ]
                    if len(valores_fila) >= 2:
                        if max_anual is None:
                            max_anual = max(valores_fila)
                        if min_anual is None:
                            min_anual = min(valores_fila)

        # 2. Patrones textuales explícitos en todo el documento
        if max_anual is None:
            max_anual = extraer_valor(doc, [
                r'M[aá]x(?:ima)?\s+(?:del\s+)?a[nñ]o[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C',
                r'M[aá]x(?:ima)?\s+anual[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C',
                r'Temperatura\s+m[aá]xima\s+anual[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C',
                r'T\.?\s*M[aá]x\.?\s*Anual[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C'
            ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

        if min_anual is None:
            min_anual = extraer_valor(doc, [
                r'M[ií]n(?:ima)?\s+(?:del\s+)?a[nñ]o[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C',
                r'M[ií]n(?:ima)?\s+anual[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C',
                r'Temperatura\s+m[ií]nima\s+anual[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C',
                r'T\.?\s*M[ií]n\.?\s*Anual[^0-9\-]{0,50}([\-0-9.,]+)\s*°?C'
            ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

    return max_dia, min_dia, max_anual, min_anual, muestra_debug


def consultar_estacion(est):
    eid = est["id"]
    url = f"{URL_BASE}{eid}"
    headers = {"User-Agent": "Mozilla/5.0 (MeteoSorbasBot/1.0)"}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        temp = extraer_valor(html, [
            r'id=["\']temp["\'][^>]*>\s*([\-0-9.,]+)',
            r'Temperatura\s*(?:actual)?[^0-9\-]{0,40}([\-0-9]+\.[0-9])\s*°?C',
            r'([\-0-9]+\.[0-9])\s*°C'
        ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

        max_dia_tab, min_dia_tab, temp_max_anual_web, temp_min_anual_web, muestra_debug = extraer_extremos_ametse(html, eid, headers)

        temp_max_dia_web = max_dia_tab if max_dia_tab is not None else extraer_valor(html, [
            r'M[aá]x(?:ima)?\s+(?:hoy|diaria|d[ií]a)[^0-9\-]{0,40}([\-0-9.,]+)\s*°?C',
            r'id=["\']tmax["\'][^>]*>\s*([\-0-9.,]+)'
        ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

        temp_min_dia_web = min_dia_tab if min_dia_tab is not None else extraer_valor(html, [
            r'M[ií]n(?:ima)?\s+(?:hoy|diaria|d[ií]a)[^0-9\-]{0,40}([\-0-9.,]+)\s*°?C',
            r'id=["\']tmin["\'][^>]*>\s*([\-0-9.,]+)'
        ], min_val=TEMP_MIN_VALIDA, max_val=TEMP_MAX_VALIDA)

        hum = extraer_valor(html, [
            r'id=["\']hum["\'][^>]*>\s*([0-9.,]+)',
            r'Humedad[^0-9]{0,40}([0-9.,]+)\s*%'
        ], min_val=0.0, max_val=100.0)

        viento = extraer_valor(html, [
            r'id=["\']viento["\'][^>]*>\s*([0-9.,]+)',
            r'Viento[^0-9]{0,40}([0-9.,]+)\s*km/h'
        ], min_val=0.0, max_val=250.0)

        racha = extraer_valor(html, [
            r'id=["\']racha["\'][^>]*>\s*([0-9.,]+)',
            r'Racha[^0-9]{0,40}([0-9.,]+)\s*km/h'
        ], min_val=0.0, max_val=300.0)

        lluvia = extraer_valor(html, [
            r'id=["\']lluvia["\'][^>]*>\s*([0-9.,]+)',
            r'Precipitaci[oó]n[^0-9]{0,40}([0-9.,]+)\s*(?:mm|l/m)',
            r'Lluvia[^0-9]{0,40}([0-9.,]+)\s*(?:mm|l/m)'
        ], 0.0, min_val=0.0, max_val=500.0)

        lluvia_anual_web = extraer_valor(html, [
            r'(?:Anual|A[nñ]o)[^0-9]{0,40}([0-9.,]+)\s*(?:mm|l/m)',
            r'Precipitaci[oó]n\s+anual[^0-9]{0,40}([0-9.,]+)\s*(?:mm|l/m)'
        ], min_val=0.0, max_val=3000.0)

        altitud_web = extraer_valor(html, [
            r'(?:Altitud|Elevaci[oó]n)[^0-9]{0,40}([0-9.,]+)\s*m\b'
        ], min_val=0.0, max_val=3000.0)

        presion = extraer_valor(html, [
            r'id=["\']presion["\'][^>]*>\s*([0-9.,]+)',
            r'Presi[oó]n[^0-9]{0,40}([0-9.,]+)\s*hPa'
        ], min_val=850.0, max_val=1080.0)

        radiacion = extraer_valor(html, [
            r'id=["\']rad["\'][^>]*>\s*([0-9.,]+)',
            r'Radiaci[oó]n[^0-9]{0,40}([0-9.,]+)\s*W/m'
        ], min_val=0.0, max_val=1600.0)

        uv = extraer_valor(html, [
            r'id=["\']uv["\'][^>]*>\s*([0-9.,]+)',
            r'\bUV\b[^0-9]{0,30}([0-9.,]+)'
        ], min_val=0.0, max_val=18.0)

        altitud_final = est.get("altitud")
        if altitud_final is None and altitud_web is not None:
            altitud_final = int(round(altitud_web))

        online = es_temp_valida(temp)
        return {
            "id": eid,
            "nombre": est["nombre"],
            "zona": est.get("zona", "Sorbas"),
            "altitud": altitud_final,
            "online": online,
            "temp": temp if online else None,
            "temp_max_dia_web": temp_max_dia_web,
            "temp_min_dia_web": temp_min_dia_web,
            "temp_max_anual_web": temp_max_anual_web,
            "temp_min_anual_web": temp_min_anual_web,
            "muestra_debug": muestra_debug,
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
        datos_previos = {"historial": {}, "acumulado_anual": {}, "extremos_anuales": {}}

    historial = datos_previos.get("historial", {})
    acumulado_anual = datos_previos.get("acumulado_anual", {})
    extremos_anuales = datos_previos.get("extremos_anuales", {})
    ahora_utc = datetime.now(timezone.utc)
    ahora_es = ahora_utc + timedelta(hours=1)
    anio_actual = str(ahora_es.year)
    hoy_prefix = ahora_es.strftime("%d/%m")
    fecha_iso_dia = ahora_es.strftime("%Y-%m-%d")
    marca_tiempo = ahora_es.strftime("%d/%m %H:%M")

    if datos_previos.get("anio_natural") != anio_actual:
        acumulado_anual = {}
        extremos_anuales = {}

    foto_fondo = obtener_foto_diaria(fecha_iso_dia, datos_previos)

    with ThreadPoolExecutor(max_workers=12) as pool:
        resultados = list(pool.map(consultar_estacion, estaciones))

    altitudes_unicas = {r.get("altitud") for r in resultados}
    mapa_predicciones = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futuros = {alt: pool.submit(obtener_prediccion_24h, alt) for alt in altitudes_unicas}
        for alt, fut in futuros.items():
            mapa_predicciones[alt] = fut.result()

    debug_muestra = ""

    for r in resultados:
        eid = r["id"]
        if eid not in historial:
            historial[eid] = []

        if not debug_muestra and r.get("muestra_debug"):
            debug_muestra = f"{eid}: {r['muestra_debug']}"
        r.pop("muestra_debug", None)

        historial[eid] = [
            p for p in historial[eid]
            if es_temp_valida(p.get("temp"))
        ]

        r["prediccion_24h"] = mapa_predicciones.get(r.get("altitud"))

        reg_anual = acumulado_anual.get(eid, {"total": 0.0, "ultima_diaria": 0.0})
        lluvia_hoy = r.get("lluvia") or 0.0
        if lluvia_hoy >= reg_anual["ultima_diaria"]:
            reg_anual["total"] += (lluvia_hoy - reg_anual["ultima_diaria"])
        else:
            reg_anual["total"] += lluvia_hoy
        reg_anual["ultima_diaria"] = lluvia_hoy
        acumulado_anual[eid] = reg_anual

        if r.get("lluvia_anual_web") is not None:
            r["lluvia_anual"] = round(r["lluvia_anual_web"], 1)
        else:
            r["lluvia_anual"] = round(reg_anual["total"], 1)
        r.pop("lluvia_anual_web", None)

        if r.get("online") and es_temp_valida(r.get("temp")):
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
            if p.get("t", "").startswith(hoy_prefix) and es_temp_valida(p.get("temp"))
        ]
        if es_temp_valida(r.get("temp")):
            temps_hoy.append(r["temp"])
        if es_temp_valida(r.get("temp_max_dia_web")):
            temps_hoy.append(r["temp_max_dia_web"])
        if es_temp_valida(r.get("temp_min_dia_web")):
            temps_hoy.append(r["temp_min_dia_web"])

        r["temp_max"] = max(temps_hoy) if temps_hoy else None
        r["temp_min"] = min(temps_hoy) if temps_hoy else None

        ext_reg = extremos_anuales.get(eid, {"max": None, "min": None})
        web_max = r.get("temp_max_anual_web") if es_temp_valida(r.get("temp_max_anual_web")) else None
        web_min = r.get("temp_min_anual_web") if es_temp_valida(r.get("temp_min_anual_web")) else None
        prev_max = ext_reg.get("max") if es_temp_valida(ext_reg.get("max")) else None
        prev_min = ext_reg.get("min") if es_temp_valida(ext_reg.get("min")) else None

        temps_hist = [p["temp"] for p in historial[eid] if es_temp_valida(p.get("temp"))]

        candidatas_max = [v for v in [web_max, prev_max, r.get("temp_max")] + temps_hist if es_temp_valida(v)]
        candidatas_min = [v for v in [web_min, prev_min, r.get("temp_min")] + temps_hist if es_temp_valida(v)]

        max_anual_val = round(max(candidatas_max), 1) if candidatas_max else None
        min_anual_val = round(min(candidatas_min), 1) if candidatas_min else None

        extremos_anuales[eid] = {"max": max_anual_val, "min": min_anual_val}
        r["temp_max_anual"] = max_anual_val
        r["temp_min_anual"] = min_anual_val
        r.pop("temp_max_dia_web", None)
        r.pop("temp_min_dia_web", None)
        r.pop("temp_max_anual_web", None)
        r.pop("temp_min_anual_web", None)

    salida = {
        "actualizado_iso": ahora_utc.isoformat(),
        "actualizado_texto": ahora_es.strftime("%H:%M"),
        "anio_natural": anio_actual,
        "foto_fecha": fecha_iso_dia,
        "foto_fondo": foto_fondo,
        "debug_ametse": debug_muestra,
        "acumulado_anual": acumulado_anual,
        "extremos_anuales": extremos_anuales,
        "estaciones": resultados,
        "historial": historial
    }

    with open(ARCHIVO_SALIDA, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
