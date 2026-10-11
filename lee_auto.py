#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lee_auto.py — Barrido LEE automático (rúbrica v11) sobre el Boletín Oficial de
Salta, pensado para correr días enteros sin supervisión en la máquina propia.

Qué HACE (la parte mecánica de la rúbrica):
  §1/§2   inventario, detección del contenedor (PDF real o ZIP de la plataforma),
          capa de texto previa, conteo de la marca de corte U+0002
  §3      OCR propio (tesseract, spa, psm 3, txt+tsv) sobre TODAS las hojas,
          en paralelo, reanudable, con escritura atómica y confianza por hoja
  §2.5bis tapas: número, fecha, día de la semana, páginas declaradas vs presentes,
          días hábiles sin edición, feriados/asuetos/adhesiones
  §2.3    cotejo sumario/cuerpo (números del sumario del texto previo)
  §5      las cuatro pasadas (literal, normalizada, laxa, difusa) sobre la UNIÓN
          de versiones; anillo 2; anillo de actores (laxo, inicial, apellido);
          números arrastrados; fórmulas de reemplazo; extracción de destinos
  §2.5bis autoridad: fórmulas de firmantes e interinatos por edición
  §8.15   lista de decretos (número, ministerio, fecha) y régimen de numeración
  §6      md5 de imágenes, dhash perceptual, tinta
  salida  pre-informe .txt a 80 columnas + CSV de resultados + recortes de imagen
          de cada resultado para mirar, MÁS la hoja entera de cada hallazgo del
          anillo 1 (HOJA_<edicion>_h<hoja>.jpg). Las hojas de capa nativa no se
          rasterizan en la etapa 1, pero sí a demanda al recortar: una hoja con
          hallazgo nunca se queda sin facsímil

Qué NO hace (y el pre-informe lo dice): mirar con los ojos. Confirmar la columna
perdida, transcribir para citar, recalcular tablas, decidir falsos positivos y
redactar §A/§B definitivos siguen siendo trabajo humano (o de Claude) sobre la
lista de trabajo y los recortes que deja el script.

Uso (con lee_auto.py guardado junto a las carpetas 'boletines' y 'salidas txt'):
  python lee_auto.py --anios 1947 --workers 6
  python lee_auto.py --anios 1947 1948 1949
  python lee_auto.py                              (todos los años)
  python lee_auto.py --anios 1947 --solo-busqueda (sin OCR propio)
Todas las rutas son relativas a la carpeta del script.

Estructura esperada:
  <raiz>/boletines/<año>/*.pdf      ediciones (PDF real o ZIP con extensión .pdf)
  <raiz>/salidas txt/<año>/*.txt    (opcional) texto ya extraído, por edición
Crea:
  <raiz>/lee_trabajo/<año>/...      imágenes, OCR, estado (reanudable)
  <raiz>/lee_informes/<año>/...     pre-informe, CSV y recortes
"""
import argparse, csv, datetime as dt, difflib, hashlib, io, json, os, re, shutil
import subprocess, sys, textwrap, time, unicodedata, zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:
    import fitz  # PyMuPDF viejo
from PIL import Image
import numpy as np

csv.field_size_limit(10**9)

# ----------------------------------------------------------------------------
# CONFIGURACIÓN (editable). Se puede sobrescribir con lee_config.json en <raiz>.
# ----------------------------------------------------------------------------
CFG = {
    "tesseract": "tesseract",          # en Windows: r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    # §2 de la rubrica: decidir por hoja si hace falta OCR propio o alcanza la
    # capa previa. Una hoja con capa util no se rasteriza NI se ocriza.
    "umbral_capa": 400,                # caracteres por hoja para darla por nativa
    "min_alfa": 0.55,                  # proporcion minima de letras: filtra capa basura
    "forzar_ocr": False,               # True = comportamiento viejo, OCR de todo
    "lang": "spa",
    "psm": "3",
    "dpi": 300,                         # para rasterizar PDF reales (los ZIP traen su jpeg)
    "dpi_recorte": 200,                 # rasterizado a demanda de una hoja nativa, para mirarla
    "recorte_banda": 0.30,              # alto de la franja recortada, como fraccion de la hoja
    "hoja_entera_A1": True,             # ademas del recorte, guardar la hoja completa de cada hit A1
    "recortes": True,                   # False = no generar ninguna imagen (barrido masivo)
    "anillo1": ["caldera", "calderilla"],
    "anillo2": ["vaqueros", "yacones", "wierna", "mojotoro", "siancas", "trancas",
                "angostura", "lesser", "castellanos", "gallinato", "campo alegre",
                "cornisa", "mesa redonda", "durazno", "guaranguay", "santa rufina",
                "cuchimayo", "san alejo", "chunas", "bandurrias", "murua", "holleada",
                "chaile", "pacara", "teodolinda", "isasmendi", "quintin", "nogales",
                "el cajon", "manzano", "canada oeste", "lagunilla", "rio blanco",
                "betania", "las mesadas", "villar urquiza", "entre rios"],
    # (nombres, apellido, informe de origen)
    "actores": [
        ["teofilo", "reyes", "2465"], ["mariano", "sivila", "2465"],
        ["francisco", "mercado", "2465"], ["antonio", "vivas", "2465"],
        ["leonor", "vico gimena", "2465"], ["nicolas", "vico gimena", "2465"],
        ["liborio gerardo", "guerrero", "2465"],
        ["nicolas ramon", "oliva", "2514"], ["angel santos", "nunez", "2514"],
        ["norberto luis", "zerega", "2514"], ["arturo", "aleman", "2514"],
        ["manuel", "patron", "2514"], ["rosendo", "saravia", "2514"],
        ["nestor", "magno", "2514"], ["roberto clemente", "suarez", "2514"],
        ["jose luis", "alvarez", "2553"], ["dario", "arias", "2553"],
        ["santos lazaro", "barboza", "2553"], ["enrique", "garcia de las heras", "2553"],
        ["vicente paul", "prieto", "2553"],
        ["enrique alejandro", "pfister", "2584"], ["francisco mario", "lopez", "2584"],
        ["armando", "delgado", "2584"], ["tomas", "medrano", "2584"],
        ["pedro", "arevalo", "2584"], ["gumersindo", "puca", "2584"],
        ["abraham", "daher", "2614"], ["julia", "regis", "2614"],
        ["gerardo", "guerrero", "2614"], ["liborio", "castillo", "2614"],
        ["nicolas", "mejias", "2614"], ["santos", "sarapura", "2614"],
        ["silvano", "murua", "2675"], ["jose atilio", "bruzzo", "2675"],
        ["carlos", "ferrari sosa", "2702"], ["carlos", "ferrary sosa", "2730"],
        ["ramon rosa", "tapia", "2702"], ["marko", "vranjes", "2702"],
        ["juan moises", "flores", "2730"], ["jose", "godoy", "2730"],
        ["delfin", "chocobar", "2730"], ["segundo", "vega", "2730"],
    ],
    "numeros": ["9908", "10062", "10220", "10266", "10469", "10520", "10642",
                "10775", "10810", "10910", "11043", "11102", "11198", "11226",
                "11322", "11449", "745", "1392", "1668", "1797", "1914", "1922",
                "1966", "2000", "2027", "2201", "2220", "2386", "2422", "2440",
                "2472", "2479", "2489", "2535", "2574", "2575", "2599", "2617",
                "2644", "2652"],
    "reemplazo": ["plaza que ocupaba", "en reemplazo de", "vacante producida",
                  "vacante dejada", "y no en lugar de", "vacante por traslado",
                  "en la vacante por", "en su reemplazo"],
    # contextos ya juzgados como falsos positivos (§12): se marcan, no se borran
    "falsos_positivos": ["recalda", "calderon", "motores y calderas", "mercaderias",
                         "escalera", "cuadrilla", "caleras", "calera", "fiscal de",
                         "robles wierna", "alderete"],
}

DIAS = ["LUNES", "MARTES", "MIERCOLES", "JUEVES", "VIERNES", "SABADO", "DOMINGO"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "setiembre", "octubre", "noviembre", "diciembre"]

# ----------------------------------------------------------------------------
# Utilidades de texto (§5.2)
# ----------------------------------------------------------------------------
def unir(t):
    t = t.replace("\r", "")
    t = re.sub(r"\x02\s*", "", t)          # marca de corte, con el blanco que siga
    t = re.sub(r"-\n\s*", "", t)            # guion + salto
    return t

def norm(t):
    return "".join(c for c in unicodedata.normalize("NFD", t)
                   if unicodedata.category(c) != "Mn").lower()

def prep(t):
    return norm(unir(t))

def ctx(t, a, b, n=80):
    return t[max(0, a - n):b + n].replace("\n", " / ")

def log(msg, f=None):
    s = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(s, flush=True)
    if f:
        with open(f, "a", encoding="utf-8") as h:
            h.write(s + "\n")

# ----------------------------------------------------------------------------
# Etapa 1: extracción de páginas (imagen + texto previo) — reanudable
# ----------------------------------------------------------------------------
def tipo_contenedor(p):
    with open(p, "rb") as f:
        head = f.read(4)
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK"):
        return "zip"
    return "otro"

IMG_EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp")

def resolver_imagen_zip(nombres, pg, n):
    """Encuentra la entrada del ZIP que corresponde a la hoja n.

    El criterio anterior sólo aceptaba «n.jpg» o «n.jpeg» en la raíz del
    contenedor. Si la plataforma nombra las imágenes con ceros a la izquierda,
    dentro de una carpeta o en mayúsculas, la hoja quedaba sin imagen y sin
    aviso. Esto no cambia nada en los años que ya funcionaban; sólo deja de
    perder hojas en los que no.
    """
    for k in ("image", "img", "jpeg", "jpg", "scan", "raster"):
        v = pg.get(k)
        if isinstance(v, dict):
            v = v.get("path") or v.get("file") or v.get("name")
        if isinstance(v, str) and v in nombres:
            return v
    for x in nombres:
        base = x.rsplit("/", 1)[-1]
        stem, _, ext = base.rpartition(".")
        if ("." + ext.lower()) in IMG_EXT and stem.lstrip("0") == str(n):
            return x
    imgs = [x for x in nombres if x.lower().endswith(IMG_EXT)]
    imgs.sort(key=lambda x: [int(c) if c.isdigit() else c for c in re.split(r"(\d+)", x)])
    return imgs[n - 1] if len(imgs) >= n else ""

def capa_util(txt, umbral, min_alfa):
    """§2 · ¿la capa previa de esta hoja alcanza, o hay que ocrizarla?

    Dos condiciones, y las dos hacen falta:
      - suficiente texto: por debajo del umbral es una hoja escaneada con
        ruido, o una hoja en blanco;
      - suficientes letras: una capa que devuelve sobre todo simbolos es capa
        rota, y pasa el primer filtro sin servir para nada.

    Devuelve (bool, caracteres, proporcion de letras) para poder declararlo.
    """
    s = txt.strip()
    n = len(s)
    if n == 0:
        return False, 0, 0.0
    alfa = sum(c.isalpha() or c.isspace() for c in s) / n
    return (n >= umbral and alfa >= min_alfa), n, round(alfa, 3)


def extraer_edicion(pdf, dest, dpi, cfg=None):
    """Deja dest/N.jpg y dest/N.prev.txt por hoja; devuelve metadatos."""
    marca = dest / "EXTRAIDO.json"
    if marca.exists():
        return json.loads(marca.read_text(encoding="utf-8"))
    dest.mkdir(parents=True, exist_ok=True)
    tipo = tipo_contenedor(pdf)
    meta = {"archivo": pdf.name, "tipo": tipo, "bytes": pdf.stat().st_size, "hojas": 0}
    if tipo == "zip":
        with zipfile.ZipFile(pdf) as z:
            man = json.loads(z.read("manifest.json"))
            for pg in man["pages"]:
                n = pg["page_number"]
                img = resolver_imagen_zip(z.namelist(), pg, n)
                if img:
                    (dest / f"{n}.jpg").write_bytes(z.read(img))
                try:
                    txt = z.read(pg["text"]["path"]).decode("utf-8", "replace")
                except KeyError:
                    txt = ""
                (dest / f"{n}.prev.txt").write_text(txt, encoding="utf-8")
            meta["hojas"] = man["num_pages"]
    elif tipo == "pdf":
        cfg = cfg or {}
        umbral = cfg.get("umbral_capa", 400)
        min_alfa = cfg.get("min_alfa", 0.55)
        forzar = cfg.get("forzar_ocr", False)
        doc = fitz.open(pdf)
        nativas, escaneadas, detalle = 0, 0, {}
        for i, page in enumerate(doc, 1):
            txt = page.get_text("text")
            (dest / f"{i}.prev.txt").write_text(txt, encoding="utf-8")
            ok, n, alfa = capa_util(txt, umbral, min_alfa)
            detalle[str(i)] = {"chars": n, "alfa": alfa, "capa": "nativa" if ok else "escaneada"}
            if ok and not forzar:
                # la capa alcanza: NO se rasteriza y NO se ocriza. La imagen se
                # saca del PDF cuando haga falta mirarla (§4), que es barato.
                nativas += 1
                continue
            escaneadas += 1
            pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
            Image.frombytes("L", (pix.width, pix.height), pix.samples).save(
                dest / f"{i}.jpg", quality=90)
        meta["hojas"] = len(doc)
        meta["capa_nativa"] = nativas
        meta["capa_escaneada"] = escaneadas
        meta["umbral_capa"] = umbral
        meta["forzar_ocr"] = bool(forzar)
        meta["por_hoja"] = detalle
    else:
        # texto plano con extensión .pdf (caso 16306.pdf): sólo texto
        (dest / "1.prev.txt").write_text(pdf.read_bytes().decode("utf-8", "replace"),
                                         encoding="utf-8")
        meta["hojas"] = 1
    marca.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta

# ----------------------------------------------------------------------------
# Etapa 2: OCR propio — paralelo, atómico, reanudable (§3.6bis)
# ----------------------------------------------------------------------------
def ocr_hoja(args):
    img, tess, lang, psm = args
    base = img.with_suffix("")
    txt, tsv = Path(str(base) + ".prop.txt"), Path(str(base) + ".prop.tsv")
    if txt.exists() and tsv.exists() and tsv.stat().st_size > 0:
        return str(img), "ya"
    tmp = Path(str(base) + ".tmp")
    env = dict(os.environ, OMP_THREAD_LIMIT="1")   # varios tesseract con varios hilos se traban
    try:
        r = subprocess.run([tess, str(img), str(tmp), "-l", lang, "--psm", psm, "txt", "tsv"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env,
                           timeout=int(os.environ.get("LEE_OCR_TIMEOUT", "300")))
    except subprocess.TimeoutExpired:
        return str(img), "error: tesseract no termino en el tiempo limite; la hoja queda sin OCR propio"
    except Exception as ex:
        return str(img), f"error: {ex!r}"
    if r.returncode != 0 or not Path(str(tmp) + ".tsv").exists():
        return str(img), "error: codigo %s %s" % (r.returncode, (r.stderr or b"").decode("utf-8", "replace")[:200])
    os.replace(str(tmp) + ".txt", txt)
    os.replace(str(tmp) + ".tsv", tsv)
    return str(img), "ok"

def confianza(tsv):
    c = []
    with open(tsv, encoding="utf-8", errors="replace") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(r) > 11 and r[0] == "5" and r[11].strip():
                try:
                    v = float(r[10])
                except ValueError:
                    continue
                if v >= 0:
                    c.append(v)
    if not c:
        return 0.0, 100.0, "ojos"
    m = sum(c) / len(c)
    lo = 100 * sum(1 for x in c if x < 60) / len(c)
    cls = "pub" if (m >= 88 and lo <= 5) else ("ojos" if (m < 70 or lo > 30) else "ver")
    return round(m, 1), round(lo, 1), cls

# ----------------------------------------------------------------------------
# Etapa 3: carga de versiones
# ----------------------------------------------------------------------------
def cargar(trab):
    """Devuelve V[version][(ed, hoja)] = texto preparado, y crudo previo."""
    V = {"prev": {}, "prop": {}}
    crudo = {}
    for d in sorted(p for p in trab.iterdir() if p.is_dir()):
        for f in d.glob("*.prev.txt"):
            h = int(f.name.split(".")[0])
            t = f.read_text(encoding="utf-8", errors="replace")
            crudo[(d.name, h)] = t
            V["prev"][(d.name, h)] = prep(t)
        for f in d.glob("*.prop.txt"):
            h = int(f.name.split(".")[0])
            V["prop"][(d.name, h)] = prep(f.read_text(encoding="utf-8", errors="replace"))
    return V, crudo

def buscar(V, pat, tag, extra=None, n=80):
    """Corre un patrón sobre las versiones y devuelve resultados agrupados."""
    R = defaultdict(lambda: {"vers": set(), "ctx": "", "hit": ""})
    for ver, D in V.items():
        for k, t in D.items():
            for m in re.finditer(pat, t):
                key = (tag, k, m.start() // 400)  # agrupa por zona de la hoja
                R[key]["vers"].add(ver)
                if not R[key]["ctx"] or ver == "prev":
                    R[key]["ctx"] = ctx(t, m.start(), m.end(), n)
                    R[key]["hit"] = m.group(0)
                if extra:
                    R[key]["extra"] = extra
    return R

# ----------------------------------------------------------------------------
# Etapa 4: las pasadas (§5)
# ----------------------------------------------------------------------------
class Indice:
    """Prefiltro exacto para buscar(): por version, todas las hojas en un solo texto
    separado por \x00. paginas(lit) devuelve, en el orden original, las claves de
    las hojas que contienen el literal. Una hoja sin el literal no puede dar un
    resultado de un patron que lo exige, asi que el resultado de buscar() es identico."""
    def __init__(self, V):
        import bisect
        self._bisect = bisect
        self.V = V
        self.datos = {}
        for ver, D in V.items():
            claves = list(D.keys())
            partes, inicios, pos = [], [], 0
            for k in claves:
                t = D[k]
                inicios.append(pos)
                partes.append(t)
                pos += len(t) + 1
            self.datos[ver] = (claves, inicios, "\x00".join(partes))
        self.cache = {}

    def paginas(self, lit):
        if lit in self.cache:
            return self.cache[lit]
        out = {}
        for ver, (claves, inicios, todo) in self.datos.items():
            idx, i = set(), todo.find(lit)
            while i != -1:
                j = self._bisect.bisect_right(inicios, i) - 1
                idx.add(j)
                # saltar al comienzo de la hoja siguiente: ya sabemos que esta hoja lo tiene
                sig = inicios[j + 1] if j + 1 < len(inicios) else len(todo)
                i = todo.find(lit, sig)
            out[ver] = [claves[j] for j in sorted(idx)]
        self.cache[lit] = out
        return out

    def sub(self, lits):
        """Sub-corpus con las hojas que contienen TODOS los literales (orden original)."""
        lits = [l for l in lits if l]
        if not lits:
            return self.V
        res = {}
        for ver in self.V:
            comunes = None
            for l in sorted(lits, key=len, reverse=True):
                ks = self.paginas(l)[ver]
                comunes = set(ks) if comunes is None else comunes & set(ks)
                if not comunes:
                    break
            orden = self.paginas(max(lits, key=len))[ver]
            res[ver] = {k: self.V[ver][k] for k in orden if k in (comunes or set())}
        return res


def _literales(*partes):
    """Palabras sin metacaracteres de regex; None si alguna parte no es literal."""
    out = []
    for p in partes:
        for w in str(p).split():
            if not re.fullmatch(r"\w+", w):
                return None
            out.append(w)
    return out


def pasadas(V, cfg):
    res = []
    fp = [norm(x) for x in cfg["falsos_positivos"]]

    def agregar(R, capa, detalle):
        for (tag, k, _), v in R.items():
            marca_fp = next((x for x in fp if x in v["ctx"]), "")
            res.append({"capa": capa, "detalle": detalle, "edicion": k[0], "hoja": k[1],
                        "version": "+".join(sorted(v["vers"], reverse=True)),
                        "hallado": v["hit"], "contexto": v["ctx"], "fp_conocido": marca_fp})

    # Anillo 1: literal/normalizada, laxa y difusa
    agregar(buscar(V, r"cald", "a1lit"), "A1", "literal/normalizada")
    C = ["[gc]", "[ao]", "[l1i|]", "[dcl]", "[ec]", "[rnm]", "[ao]"]
    lax = "".join(C)
    agregar(buscar(V, lax, "a1lax"), "A1", "laxa")
    agregar(buscar(V, r"[gc][ao][l1i|]\s[dcl][ec][rnm][ao]", "a1lax2"), "A1", "laxa-espacio")
    for ver, D in V.items():
        for k, t in D.items():
            for m in re.finditer(r"[a-z]+", t):
                w = m.group(0)
                if len(w) < 5:
                    continue
                for term in cfg["anillo1"]:
                    if w == term or abs(len(w) - len(term)) > 3 or "cald" in w:
                        continue
                    r = difflib.SequenceMatcher(None, w, term).ratio()
                    if r >= 0.78:
                        res.append({"capa": "A1", "detalle": f"difusa {r:.2f} vs {term}",
                                    "edicion": k[0], "hoja": k[1], "version": ver,
                                    "hallado": w, "contexto": ctx(t, m.start(), m.end()),
                                    "fp_conocido": next((x for x in fp if x in w), "")})
    # Anillo 2
    log(f"  anillo 2: {len(cfg['anillo2'])} terminos; actores: {len(cfg['actores'])}")
    IX = Indice(V)
    for w in cfg["anillo2"]:
        lit = _literales(w)
        Vw = IX.sub(lit) if lit else V
        agregar(buscar(Vw, r"\b" + w.replace(" ", r"\s+"), "a2" + w), "A2", w)
    # Actores
    n_act = len(cfg["actores"])
    for i_act, act in enumerate(cfg["actores"], 1):
        if i_act % 100 == 0:
            log(f"  actores {i_act}/{n_act}")
        nom, ap = act[0], act[1]
        orig = " ".join(str(x) for x in act[2:]) or "?"
        ns = nom.split()
        aps = ap.split()
        if not aps:                      # actor sin apellido: no hay nada que buscar
            log(f"  actor sin apellido en la config, se salta: {act}")
            continue
        lit_ap = _literales(ap)          # el apellido es literal: prefiltro exacto
        Va = IX.sub(lit_ap) if lit_ap else V
        if ns:                           # con nombre de pila: completo e inicial
            full = r"\W{0,4}".join(ns) + r".{0,3}" + r"\s+".join(aps)
            ini = ns[0] + r"\W{1,3}" + ns[-1][0] + r"\W{1,3}" + aps[0]
            agregar(buscar(Va, full, "act" + ap), "ACT", f"{nom} {ap} ({orig}) completo")
            Vi = IX.sub([aps[0]]) if lit_ap else V
            agregar(buscar(Vi, ini, "acti" + ap), "ACT", f"{nom} {ap} ({orig}) inicial")
        Vl = IX.sub([aps[-1]]) if lit_ap else V
        agregar(buscar(Vl, r"\b" + aps[-1] + r"\b", "acta" + ap, n=40), "ACTAP",
                f"apellido {aps[-1]} ({orig})")
    # Números arrastrados
    for n in cfg["numeros"]:
        v = n if len(n) < 4 else n[:-3] + r"\.?" + n[-3:]
        # prefiltro exacto: los tramos alfanumericos del patron son literales y
        # tienen que estar en la hoja (un "." del numero es comodin en la regex)
        partes = [n] if len(n) < 4 else [n[:-3], n[-3:]]
        lits = [x for p in partes for x in re.findall(r"[0-9a-z]+", p)]
        Vn = IX.sub(lits) if lits else V
        agregar(buscar(Vn, r"(?<![\d.])" + v + r"(?!\d)", "num" + n, n=60), "NUM", n)
    # Fórmulas de reemplazo
    for f in cfg["reemplazo"]:
        lit = _literales(f)
        agregar(buscar(IX.sub(lit) if lit else V, f.replace(" ", r"\s+"), "rem" + f), "REEMP", f)
    return res

def destinos(V):
    pat = (r"(comisaria|sub.?comisaria|registro civil|juez de paz|jueces de paz|juzgado de paz"
           r"|receptor[a]? de rentas|comuna|municipalidad|comision municipal|oficina)"
           r"(?: de(?:l)?| en)?\s*[\"“”']?\s*([a-z][a-z .]{1,25})")
    C = defaultdict(set)
    for ver, D in V.items():
        for k, t in D.items():
            for m in re.finditer(pat, t):
                C[(m.group(1), " ".join(m.group(2).split()[:3]))].add(f"{k[0]}/{k[1]}")
    return C

# ----------------------------------------------------------------------------
# Etapa 5: tapas, calendario, sumario, autoridad, numeración
# ----------------------------------------------------------------------------
def leer_tapa(t):
    tn = norm(unir(t))
    out = {}
    m = re.search(r"n\S{0,3}\s?(\d{4,5})", tn)
    out["numero"] = m.group(1) if m else ""
    m = re.search(r"edicion de\s*(\d{1,3})", tn)
    out["pags_decl"] = int(m.group(1)) if m else None
    m = re.search(r"(lunes|martes|miercoles|jueves|viernes|sabado|domingo),?\s+"
                  r"(\d{1,2})\s+de\s+([a-z]+)\s+de\s+(\d{4})", tn)
    if not m:  # «SABADO, NOVIEMBRE 16 DE 1946»
        m2 = re.search(r"(lunes|martes|miercoles|jueves|viernes|sabado|domingo),?\s+"
                       r"([a-z]+)\s+(\d{1,2})\s+de\s+(\d{4})", tn)
        if m2:
            out.update(dia=m2.group(1), d=int(m2.group(3)), mes=m2.group(2), anio=int(m2.group(4)))
    else:
        out.update(dia=m.group(1), d=int(m.group(2)), mes=m.group(3), anio=int(m.group(4)))
    if "mes" in out and out["mes"] in MESES + ["septiembre"]:
        mi = (MESES.index(out["mes"]) if out["mes"] in MESES else 8) + 1
        try:
            f = dt.date(out["anio"], mi, out["d"])
            out["fecha"] = f.isoformat()
            out["dia_ok"] = norm(DIAS[f.weekday()]) == out["dia"]
        except ValueError:
            pass
    return out

def cotejo_sumario(crudo, V):
    """Números de sumario (texto previo, hojas 1-4, renglones con >=8 puntos)
    ausentes del cuerpo (unión, sin espacios)."""
    eds = sorted({k[0] for k in crudo})
    out = []
    for e in eds:
        nums = []
        cuerpo = ""
        for (b, h), t in crudo.items():
            if b != e:
                continue
            for l in unir(t).split("\n"):
                es_sum = h <= 4 and l.count(".") >= 8
                if es_sum and "palabras" not in l.lower() and not re.search(
                        r"\d{4,5}\s*(a|al)\s*\d{4,5}", l):
                    m = re.search(r"(?:N\S{0,3}\s?|^\W*\"?\s*)(\d{3,5})\b", l)
                    if m:
                        nums.append((m.group(1), h, l.strip()[:110]))
                if not es_sum:
                    cuerpo += l + "\n"
        for ver in ("prop",):
            cuerpo += "\n".join(t for (b, h), t in V[ver].items() if b == e)
        cp = re.sub(r"\s", "", norm(cuerpo))
        out += [(e, h, n, l) for n, h, l in nums if n not in cp]
    return out

FORMULAS = {
    "gobernador": r"el gobernador de la provincia",
    "vice_ejercicio": r"en ejercicio del poder ejecutivo",
    "interventor": r"el interventor federal",
    "interino_cartera": r"interinamente a cargo de la cartera",
    "encargase_int": r"encargase interinamente",
    "ausencia_titular": r"mientras dure la ausencia",
    "reintegro": r"reintegrase|posesion del mando|queda en ejercicio",
    "ministro_interino": r"ministro interino",
    "feriado": r"feriado|asueto|dia del pueblo|adhier|adhesion|adherir",
}

def autoridad(V):
    eds = sorted({k[0] for k in V["prev"]})
    tabla = {}
    for e in eds:
        fila = {}
        for f, p in FORMULAS.items():
            fila[f] = tuple(sum(len(re.findall(p, t)) for (b, h), t in V[v].items()
                                if b == e and h > 1) for v in ("prev", "prop"))
        tabla[e] = fila
    return tabla

def decretos(V):
    pat = (r"decret\w?\s*n\S{0,3}\s?['\".]?\s?(\d{1,5})\s?[-|/ ]?\s?([ghm])\b\W{0,12}"
           r"salta,?\s*(?:(\d{1,2}) de )?(" + "|".join(MESES + ["septiembre"]) + r")(?: (\d{1,2}))?")
    D = defaultdict(list)
    for ver, P in V.items():
        for k, t in P.items():
            for m in re.finditer(pat, t):
                D[int(m.group(1))].append((m.group(2), m.group(3) or m.group(5) or "?",
                                           m.group(4), f"{k[0]}/{k[1]}", ver))
    return D

def regimen(D):
    """¿G y H intercalados en una sucesión (común) o dos series?"""
    seq = []
    for n in sorted(D):
        mins = Counter(x[0] for x in D[n])
        seq.append((n, mins.most_common(1)[0][0]))
    cambios = sum(1 for a, b in zip(seq, seq[1:]) if a[1] != b[1] and b[0] - a[0] <= 3)
    pares = [(a, b) for a, b in zip(seq, seq[1:]) if a[1] != b[1] and b[0] - a[0] == 1][:6]
    return cambios, pares

# ----------------------------------------------------------------------------
# Etapa 6: imagen — dhash, tinta, md5; recortes de resultados
# ----------------------------------------------------------------------------
def dhash_tinta(img):
    im = Image.open(img)
    im.draft("L", (im.size[0] // 2, im.size[1] // 2))
    im = im.convert("L")
    a = np.asarray(im)
    s = np.asarray(im.resize((17, 16))).astype(int)
    return (s[:, 1:] > s[:, :-1]).flatten(), float((a < 200).mean() * 100)

def abrir_doc(pdf):
    """Abre la edición, venga como PDF real o como ZIP con un PDF adentro."""
    if tipo_contenedor(pdf) == "zip":
        with zipfile.ZipFile(pdf) as z:
            interno = next((x for x in z.namelist() if x.lower().endswith(".pdf")), None)
            if not interno:
                return None
            return fitz.open(stream=z.read(interno), filetype="pdf")
    return fitz.open(pdf)

def asegurar_hoja(trab, pdfmap, ed, hoja, dpi):
    """Devuelve el jpg de la hoja, rasterizándolo del PDF si no existe.

    Ésta es la promesa que hacía el comentario de la etapa 1 ---«la imagen se
    saca del PDF cuando haga falta mirarla (§4), que es barato»--- y que hasta
    ahora no estaba cumplida en ninguna parte: una hoja de capa nativa no se
    rasterizaba, y `recorte` devolvía cadena vacía sin decir nada. Resultado:
    en los años que vienen como PDF real, los recortes salían sólo de las
    hojas escaneadas ---sumario e índice--- y nunca de las hojas de cuerpo,
    que son las que llevan los actos.
    """
    img = trab / ed / f"{hoja}.jpg"
    if img.exists():
        return img
    pdf = pdfmap.get(ed)
    if not pdf:
        return None
    try:
        doc = abrir_doc(pdf)
        if doc is None or not (1 <= hoja <= len(doc)):
            return None
        pix = doc[hoja - 1].get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        img.parent.mkdir(parents=True, exist_ok=True)
        Image.frombytes("L", (pix.width, pix.height), pix.samples).save(img, quality=90)
        return img
    except Exception:
        return None

def caja_por_capa_pdf(pdfmap, ed, hoja, contexto, hallado):
    """Ubica el hallazgo en la capa de texto del PDF; devuelve (y0, y1) en [0,1].

    Es la vía natural para los hits [prev] y para toda hoja de capa nativa,
    que es justamente donde no hay tsv del OCR propio. Se busca primero una
    frase de cuatro palabras del contexto y sólo después la palabra suelta,
    para no caer en el primer «calderas» de la cabecera.
    """
    pdf = pdfmap.get(ed)
    if not pdf:
        return None
    try:
        doc = abrir_doc(pdf)
        if doc is None or not (1 <= hoja <= len(doc)):
            return None
        pag = doc[hoja - 1]
        alto = pag.rect.height or 1
        limpio = re.sub(r"\s*/\s*", " ", contexto or "").strip()
        palabras = limpio.split()
        agujas = [" ".join(palabras[i:i + 4])
                  for i in range(0, max(1, len(palabras) - 3), 2)] if len(palabras) >= 4 else []
        if hallado:
            agujas.append(hallado)
        for a in agujas:
            try:
                r = pag.search_for(a, quads=False)
            except Exception:
                r = None
            if r:
                return (r[0].y0 / alto, r[0].y1 / alto)
        return None
    except Exception:
        return None

def caja_por_tsv(trab, ed, hoja, contexto, hallado):
    """Ubica el hallazgo en el tsv del OCR propio, eligiendo la mejor fila.

    El criterio anterior tomaba la PRIMERA fila que contuviera «cald», de modo
    que un «calderas» o un «Calderón» de otra columna se llevaba el recorte.
    Ahora se puntúa cada candidata por cuántas palabras del contexto aparecen
    cerca, y gana la de mejor puntaje.
    """
    tsv = trab / ed / f"{hoja}.prop.tsv"
    if not tsv.exists():
        return None
    clave = norm(hallado)[:4]
    if not clave:
        return None
    filas = []
    with open(tsv, encoding="utf-8", errors="replace") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(r) > 11 and r[0] == "5" and r[11].strip():
                try:
                    filas.append((int(r[6]), int(r[7]), int(r[9]), norm(r[11])))
                except ValueError:
                    continue
    if not filas:
        return None
    vecinos = {w for w in norm(re.sub(r"\s*/\s*", " ", contexto or "")).split() if len(w) > 3}
    mejor, mejor_p = None, -1
    for i, (l, t, h, w) in enumerate(filas):
        if clave not in w:
            continue
        ventana = {x[3] for x in filas[max(0, i - 25):i + 25]}
        p = len(vecinos & ventana)
        if p > mejor_p:
            mejor, mejor_p = (t, h), p
    if not mejor:
        return None
    alto = max(t + h for _, t, h, _ in filas) or 1
    t, h = mejor
    return (t / alto, (t + h) / alto)

def recorte(trab, pdfmap, ed, hoja, hallado, contexto, destino, cfg):
    """Recorta la franja del hallazgo. No devuelve vacío si la hoja existe."""
    img = asegurar_hoja(trab, pdfmap, ed, hoja, cfg.get("dpi_recorte", 200))
    if not img:
        return ""
    caja = (caja_por_capa_pdf(pdfmap, ed, hoja, contexto, hallado)
            or caja_por_tsv(trab, ed, hoja, contexto, hallado))
    im = Image.open(img)
    W, H = im.size
    if caja:
        banda = max(0.10, min(0.60, float(cfg.get("recorte_banda", 0.30))))
        ch = int(H * banda)
        centro = int(H * (caja[0] + caja[1]) / 2)
        y0 = max(0, min(H - ch, centro - ch // 2))
        im = im.crop((0, y0, W, min(H, y0 + ch)))
    else:
        im = im.resize((W // 2, H // 2))
    destino.parent.mkdir(parents=True, exist_ok=True)
    im.save(destino, quality=85)
    return destino.name

def hoja_entera(trab, pdfmap, ed, hoja, destino, cfg):
    """Guarda la hoja completa de cada hallazgo del anillo 1.

    Una franja alcanza para leer el renglón, no para saber a qué acto
    pertenece. El sumario de la edición 3062 de 1948 es el caso: el renglón de
    La Caldera y su número de decreto están a dos líneas del decreto
    siguiente, y sin la hoja entera el barrido atribuyó el número equivocado
    ---8202 en lugar de 8176---.
    """
    if destino.exists():
        return destino.name
    img = asegurar_hoja(trab, pdfmap, ed, hoja, cfg.get("dpi_recorte", 200))
    if not img:
        return ""
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(img, destino)
    return destino.name

# ----------------------------------------------------------------------------
# Salida: pre-informe a 80 columnas
# ----------------------------------------------------------------------------
def envolver(lineas):
    out = []
    for l in lineas:
        if len(l) <= 80:
            out.append(l)
            continue
        ind = len(l) - len(l.lstrip(" "))
        m = re.match(r"(\s*)(- |\d+\. )", l)
        sub = " " * (ind + (len(m.group(2)) if m else 0))
        out += textwrap.wrap(l, 80, subsequent_indent=sub, break_long_words=False,
                             break_on_hyphens=False)
    return out

def informe(anio, raiz, trab, sal, metas, tapas, conf, res, dest, cot, aut, D, reg,
            dup, tinta, salidas_hits):
    L = []
    R = "-" * 80
    L += ["=" * 80, f"PRE-INFORME AUTOMÁTICO LEE (rúbrica v11) — Boletín Oficial de Salta, {anio}",
          f"Generado por lee_auto.py el {time.strftime('%d/%m/%Y %H:%M')}.",
          "ATENCIÓN: nada de este archivo se miró con los ojos. Es la parte mecánica del",
          "barrido; §A y §B definitivos requieren mirar los recortes y las hojas listadas.",
          "=" * 80, ""]
    # §0 inventario
    L += [R, "§0 · INVENTARIO Y CONTROLES", R, ""]
    tipos = Counter(m["tipo"] for m in metas.values())
    hojas = sum(m["hojas"] for m in metas.values())
    L.append(f"Archivos: {len(metas)} ({dict(tipos)}); hojas: {hojas}.")
    marca = Counter()
    for f in trab.glob("*/*.prev.txt"):
        t = f.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer("\x02", t):
            s = t[m.start() + 1:m.start() + 2]
            marca["salto" if s == "\n" else "blanco" if s.isspace() else
                  "letra" if s.isalpha() else "otro"] += 1
    L.append(f"Marca de corte U+0002 en el texto previo: {dict(marca) or 'ninguna'}.")
    L.append("Columna perdida: NO se verifica automáticamente. Hay que confirmar un renglón "
             "cortado sobre la imagen (§2.3.3); el OCR propio se corrió igual sobre todo.")
    L += ["", "Tapas (número, fecha, día, páginas declaradas / presentes):"]
    presentes = {}
    for e in sorted(tapas):
        tp = tapas[e]
        pres = metas[e]["hojas"]
        presentes[e] = pres
        dif = "" if tp.get("pags_decl") in (None, pres) else f"  <-- DIFERENCIA {tp.get('pags_decl')}/{pres}"
        dia = "" if tp.get("dia_ok", True) else "  <-- DÍA NO COINCIDE"
        L.append(f"  {e:>12}  N° {tp.get('numero',''):>6}  {tp.get('fecha','¿fecha?'):>10}  "
                 f"{tp.get('dia','?'):>9}  {str(tp.get('pags_decl','?')):>3}/{pres:<3}{dif}{dia}")
    fechas = sorted({dt.date.fromisoformat(t["fecha"]) for t in tapas.values() if "fecha" in t})
    if fechas:
        huecos, d = [], fechas[0]
        while d <= fechas[-1]:
            if d.weekday() < 6 and d not in fechas:
                huecos.append(DIAS[d.weekday()].lower()[:3] + d.strftime(" %d/%m"))
            d += dt.timedelta(days=1)
        L += ["", f"Días hábiles (lun-sáb) sin edición entre {fechas[0]} y {fechas[-1]}: "
              + (", ".join(huecos) or "ninguno") + ". El motivo no se infiere."]
    L += ["", "Cotejo sumario/cuerpo (sumario del previo; cuerpo = previo sin sumario + propio):",
          f"  discrepancias: {len(cot)} (mirar en la imagen; suelen ser ruido de dígitos)"]
    for e, h, n, l in cot[:200]:
        L.append(f"  - {e} h{h} N° {n}: {l}")
    # §1 confianza
    L += ["", R, "§1 · CONFIANZA DEL OCR PROPIO (tesseract, psm 3)", R, ""]
    porcls = Counter(v[2] for v in conf.values())
    if conf:
        L.append(f"Media: {sum(v[0] for v in conf.values())/len(conf):.1f}; "
                 f"publicables {porcls['pub']}, a verificar {porcls['ver']}, a ojos {porcls['ojos']}.")
    ojos = sorted(k for k, v in conf.items() if v[2] == "ojos")
    L.append("Hojas a ojos (mirarlas enteras, §4.8): " + (", ".join(f"{e} h{h}" for e, h in ojos) or "ninguna"))
    # autoridad, numeración
    L += ["", R, "§0bis · AUTORIDAD Y NUMERACIÓN (conteos por edición, prev/prop)", R, ""]
    for e in sorted(aut):
        f = aut[e]
        L.append(f"  {e}: " + "; ".join(f"{k} {v[0]}/{v[1]}" for k, v in f.items() if any(v)))
    cambios, pares = reg
    L += ["", f"Decretos detectados: {len(D)} números distintos. Cambios de ministerio entre "
          f"números cercanos: {cambios} (muchos = numeración común; pocos = series separadas). "
          "Pares contiguos para mirar: " + ", ".join(f"{a[0]}{a[1].upper()}/{b[0]}{b[1].upper()}" for a, b in pares)]
    # resultados
    L += ["", R, "§A · CANDIDATOS DEL ANILLO 1 (sin mirar)", R, ""]
    a1 = [r for r in res if r["capa"] == "A1"]
    if not a1:
        L.append("Ninguno en ninguna versión con las cuatro pasadas.")
    for r in a1:
        L.append(f"- {r['edicion']} h{r['hoja']} [{r['version']}] {r['detalle']} «{r['hallado']}»"
                 + (f" (FP conocido: {r['fp_conocido']})" if r['fp_conocido'] else "")
                 + (f" recorte: {r.get('recorte','')}" if r.get('recorte') else "  [SIN IMAGEN]")
                 + (f" | hoja: {r.get('hoja_entera','')}" if r.get('hoja_entera') else ""))
        L.append(f"    {r['contexto']}")
    for capa, tit in [("A2", "ANILLO 2"), ("ACT", "ACTORES (nombre completo o con inicial)"),
                      ("NUM", "NÚMEROS ARRASTRADOS"), ("REEMP", "FÓRMULAS DE REEMPLAZO")]:
        L += ["", R, f"§B · CANDIDATOS — {tit} (sin mirar)", R, ""]
        sel = [r for r in res if r["capa"] == capa]
        vistos = set()
        for r in sel:
            clave = (r["detalle"], r["contexto"][40:100])
            if clave in vistos:
                continue
            vistos.add(clave)
            L.append(f"- {r['edicion']} h{r['hoja']} [{r['version']}] {r['detalle']}"
                     + (f" (FP conocido: {r['fp_conocido']})" if r['fp_conocido'] else ""))
            L.append(f"    {r['contexto']}")
        if not sel:
            L.append("Ninguno.")
    ap = Counter(r["detalle"] for r in res if r["capa"] == "ACTAP")
    L += ["", "Apellidos sueltos (resultados; agrupar por contexto en el CSV y filtrar homónimos): "
          + ", ".join(f"{k.split()[1]} {v}" for k, v in sorted(ap.items()))]
    L += ["", R, "E.2 · DESTINOS NOMBRADOS EN EL CUERPO (§4.7)", R, ""]
    for (r_, d), ks in sorted(dest.items()):
        L.append(f"  {r_} | {d} | {' '.join(sorted(ks))[:60]}")
    L += ["", R, "E.1 · DUPLICACIÓN Y TINTA", R, ""]
    L.append(f"Pares dhash ≤ 16 (tapas incluidas): {len(dup)}")
    for a, b, d in dup[:100]:
        L.append(f"  {a} ~ {b} ({d})")
    L.append("Hojas con tinta < 5 % (mirar; < 0,5 % = blanco): "
             + ", ".join(f"{k} {v:.2f}%" for k, v in sorted(tinta.items()) if v < 5))
    if salidas_hits:
        L += ["", R, "ANEXO · RESULTADOS EN «salidas txt» (texto externo, sin hoja)", R, ""]
        L += [f"- {a}: {b}" for a, b in salidas_hits]
    L += ["", R, "LISTA DE TRABAJO PARA COMPLETAR EL INFORME (lo que el script no hace)", R, "",
          "1. Confirmar la columna perdida en una hoja (repr del renglón + imagen).",
          "2. Mirar cada recorte de §A y de §B; transcribir desde la imagen.",
          "3. Mirar enteras las hojas a ojos y las de tinta < 5 %.",
          "4. Recalcular a mano balances y listas con total (buscar «balance», «total»).",
          "5. Mirar las discrepancias sumario/cuerpo y los pares de numeración.",
          "6. Redactar §A, §B, §E y §F con la rúbrica."]
    return "\n".join(envolver(L)) + "\n"

# ----------------------------------------------------------------------------
# Programa principal
# ----------------------------------------------------------------------------
def procesar_anio(raiz, anio, cfg, workers, solo_busqueda, base_trab=None):
    ent = raiz / "boletines" / str(anio)
    sal_dir = raiz / "salidas txt" / str(anio)
    trab = (base_trab or raiz / "lee_trabajo") / str(anio)
    outd = raiz / "lee_informes" / str(anio)
    trab.mkdir(parents=True, exist_ok=True)
    outd.mkdir(parents=True, exist_ok=True)
    lg = outd / "log.txt"
    pdfs = sorted(ent.glob("*.pdf"), key=lambda p: (len(p.stem), p.stem))
    if not pdfs:
        log(f"{anio}: no hay .pdf en {ent}", lg)
        return
    log(f"{anio}: {len(pdfs)} archivos. Etapa 1: extracción.", lg)
    metas = {}
    for i, p in enumerate(pdfs, 1):
        try:
            metas[p.stem] = extraer_edicion(p, trab / p.stem, cfg["dpi"], cfg)
        except Exception as ex:
            log(f"  ERROR extrayendo {p.name}: {ex}", lg)
        if i % 25 == 0:
            log(f"  extraídos {i}/{len(pdfs)}", lg)
    nat = sum(m.get("capa_nativa", 0) for m in metas.values())
    esc = sum(m.get("capa_escaneada", 0) for m in metas.values())
    tot = nat + esc
    if tot:
        log(f"{anio}: capa previa util en {nat}/{tot} hojas ({100*nat/tot:.0f} %); "
            f"se ocrizan {esc}.", lg)
    imgs = sorted(trab.glob("*/*.jpg"))
    if not solo_busqueda:
        log(f"{anio}: Etapa 2: OCR de {len(imgs)} hojas con {workers} procesos.", lg)
        t0, hechas = time.time(), 0
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(ocr_hoja, (i, cfg["tesseract"], cfg["lang"], cfg["psm"])) for i in imgs]
            for f in as_completed(futs):
                img, st = f.result()
                hechas += 1
                if st.startswith("error"):
                    log(f"  {img}: {st}", lg)
                if hechas % 10 == 0 or hechas == len(imgs):
                    el = time.time() - t0
                    log(f"  OCR {hechas}/{len(imgs)}; faltan unos {el/hechas*(len(imgs)-hechas)/60:.0f} min", lg)
    for t in trab.glob("*/*.tmp*"):
        t.unlink(missing_ok=True)
    log(f"{anio}: Etapa 3-5: búsquedas y controles.", lg)
    V, crudo = cargar(trab)
    conf = {}
    for f in trab.glob("*/*.prop.tsv"):
        conf[(f.parent.name, int(f.name.split(".")[0]))] = confianza(f)
    tapas = {e: leer_tapa(crudo.get((e, 1), "") + "\n" + open(trab / e / "1.prop.txt", encoding="utf-8",
             errors="replace").read() if (trab / e / "1.prop.txt").exists() else crudo.get((e, 1), ""))
             for e in metas}
    log(f"{anio}:   pasadas de busqueda ...", lg)
    res = pasadas(V, cfg)
    log(f"{anio}:   destinos, cotejo del sumario, autoridades y decretos ...", lg)
    dest = destinos(V)
    cot = cotejo_sumario(crudo, V)
    aut = autoridad(V)
    D = decretos(V)
    reg = regimen(D)
    log(f"{anio}: Etapa 6: dhash, tinta y recortes.", lg)
    H, tinta, md = {}, {}, defaultdict(list)
    for i in imgs:
        k = f"{i.parent.name}/{i.stem}"
        md[hashlib.md5(i.read_bytes()).hexdigest()].append(k)
        H[k], tinta[k] = dhash_tinta(i)
    ks = [k for k in H if tinta[k] >= 5]
    dup = []
    arr = np.array([H[k] for k in ks]) if ks else np.zeros((0, 256), bool)
    for i in range(len(ks)):
        d = (arr[i + 1:] != arr[i]).sum(axis=1)
        for j in np.where(d <= 16)[0]:
            dup.append((ks[i], ks[i + 1 + j], int(d[j])))
    dup += [(v[0], v[1], 0) for v in md.values() if len(v) > 1]
    rec = outd / "recortes"
    pdfmap = {p.stem: p for p in pdfs}
    vistos, sin_imagen = defaultdict(int), set()
    hacer_recortes = cfg.get("recortes", True)
    if not hacer_recortes:
        n_hits = sum(1 for r in res
                     if r["capa"] in ("A1", "A2", "ACT", "NUM") and not r["fp_conocido"])
        log(f"{anio}: recortes DESACTIVADOS; {n_hits} hallazgos quedan sin imagen. "
            f"Para generarlas despues: --anios {anio} --solo-busqueda --rehacer-recortes", lg)
    for r in res:
        if not hacer_recortes:
            break
        if r["capa"] not in ("A1", "A2", "ACT", "NUM") or r["fp_conocido"]:
            continue
        # nombre estable: no depende del orden en que salieron los resultados,
        # de modo que una cita a un recorte sobrevive al reprocesamiento
        k = (r["capa"], r["edicion"], r["hoja"])
        vistos[k] += 1
        r["recorte"] = recorte(trab, pdfmap, r["edicion"], r["hoja"], r["hallado"],
                               r.get("contexto", ""),
                               rec / f"{r['capa']}_{r['edicion']}_h{r['hoja']}_{vistos[k]:02d}.jpg",
                               cfg)
        if not r["recorte"]:
            sin_imagen.add((r["edicion"], r["hoja"]))
            continue
        if r["capa"] == "A1" and cfg.get("hoja_entera_A1", True):
            r["hoja_entera"] = hoja_entera(trab, pdfmap, r["edicion"], r["hoja"],
                                           rec / f"HOJA_{r['edicion']}_h{r['hoja']}.jpg", cfg)
    if sin_imagen:
        log(f"{anio}: {len(sin_imagen)} hojas con hallazgo y SIN imagen recuperable: "
            + ", ".join(f"{e} h{h}" for e, h in sorted(sin_imagen)[:40]), lg)
    salidas_hits = []
    if sal_dir.exists():
        for f in sorted(sal_dir.glob("*.txt")):
            t = prep(f.read_text(encoding="utf-8", errors="replace"))
            for m in re.finditer(r"cald", t):
                salidas_hits.append((f.name, ctx(t, m.start(), m.end(), 60)))
    with open(outd / f"resultados_{anio}.csv", "w", newline="", encoding="utf-8-sig") as f:
        cols = ["capa", "detalle", "edicion", "hoja", "version", "hallado", "fp_conocido",
                "recorte", "hoja_entera", "contexto"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(res)
    with open(outd / f"decretos_{anio}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["numero", "ministerio", "dia", "mes", "hoja", "version"])
        for n in sorted(D):
            for x in sorted(set(D[n])):
                w.writerow([n, *x])
    txt = informe(anio, raiz, trab, sal_dir, metas, tapas, conf, res, dest, cot, aut, D, reg,
                  dup, tinta, salidas_hits)
    nombre = outd / f"BO-Salta-{anio}_la-caldera_PRE-INFORME-LEE_{time.strftime('%Y-%m-%d')}.txt"
    nombre.write_text(txt, encoding="utf-8")
    log(f"{anio}: listo -> {nombre}", lg)

def main():
    ap = argparse.ArgumentParser(description="Barrido LEE automático (rúbrica v11)")
    ap.add_argument("raiz", nargs="?", default=None,
                    help="(opcional) carpeta que contiene 'boletines' y 'salidas txt';"
                         " por omisión, la carpeta donde está este script")
    ap.add_argument("--anios", nargs="*", help="años a procesar (por omisión, todos)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--solo-busqueda", action="store_true", help="no correr OCR propio")
    ap.add_argument("--trabajo", help="carpeta para imágenes y OCR (por omisión <raiz>/lee_trabajo);"
                    " conviene que esté fuera de OneDrive")
    ap.add_argument("--sin-recortes", action="store_true",
                    help="no generar imagenes: solo pre-informe y CSV. Para barrer muchos anios"
                         " sin llenar el disco; las imagenes se generan despues, ano por ano,"
                         " con --solo-busqueda --rehacer-recortes")
    ap.add_argument("--rehacer-recortes", action="store_true",
                    help="borra lee_informes/<año>/recortes antes de empezar, para"
                         " regenerar los recortes de un año ya procesado")
    a = ap.parse_args()
    raiz = Path(a.raiz).resolve() if a.raiz else Path(__file__).resolve().parent
    if not (raiz / "boletines").is_dir():
        sys.exit(f"No encuentro la carpeta '{raiz / 'boletines'}'. La raíz tiene que ser la carpeta"
                 " que CONTIENE 'boletines' y 'salidas txt'. Poné lee_auto.py en esa carpeta y corré:"
                 " python lee_auto.py --anios 1947")
    base_trab = Path(a.trabajo).resolve() if a.trabajo else None
    cfgf = raiz / "lee_config.json"
    if cfgf.exists():
        CFG.update(json.loads(cfgf.read_text(encoding="utf-8")))
    if a.sin_recortes:
        CFG["recortes"] = False
    else:
        cfgf.write_text(json.dumps(CFG, ensure_ascii=False, indent=1), encoding="utf-8")
    if not a.solo_busqueda and not shutil.which(CFG["tesseract"]) and not Path(CFG["tesseract"]).exists():
        sys.exit(f"No encuentro tesseract ({CFG['tesseract']}). Editá 'tesseract' en {cfgf}.")
    anios = a.anios or sorted(p.name for p in (raiz / "boletines").iterdir() if p.is_dir())
    for anio in anios:
        try:
            if a.rehacer_recortes:
                shutil.rmtree(raiz / "lee_informes" / str(anio) / "recortes", ignore_errors=True)
            procesar_anio(raiz, anio, CFG, a.workers, a.solo_busqueda, base_trab)
        except Exception as ex:  # un año roto no frena los demás
            import traceback
            lgf = raiz / "lee_informes" / str(anio) / "log.txt"
            log(f"{anio}: ERROR {ex!r}\n" + traceback.format_exc(), lgf if lgf.parent.exists() else None)

if __name__ == "__main__":
    main()
