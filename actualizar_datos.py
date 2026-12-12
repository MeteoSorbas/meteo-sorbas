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

        prioridad = {95: 90, 96: 95, 99: 99, 71: 80, 73: 82, 75: 85, 85: 81, 86: 84, 65: 75, 82: 74, 63: 70, 81: 69, 61: 65, 80: 64, 51: 55, 53: 56, 55: 57, 45: 45, 48: 46, 3: 30, 2: 20, 1: 10, 0: 5}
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
