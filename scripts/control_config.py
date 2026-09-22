#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""control_config.py — coteja el lee_config.json del barrido contra la
toponimia canónica de «El dispositivo caldereño», y comprueba los recuentos que
el propio informe LEE declara sobre las listas que transcribe.

Su insumo es el config y los informes, no el manuscrito: por eso vive acá y no
con el libro. Contesta dos preguntas que ningún otro control hace:

  1. ¿El anillo 2 busca todos los topónimos que el libro ya estableció?
     Un término que el libro tiene y el config no lleva es un lugar que el
     barrido no ve pasar.
  2. ¿El anillo 2 está limpio? Mezclados con los lugares suelen quedar
     apellidos, variantes de grafía del mismo lugar y topónimos de otros
     departamentos: los tres producen ruido en el §B de cada informe.

Y, con --informe, recuenta las listas que el informe transcribe (los parajes de
cada MESA) y las compara con el número que el informe declara. Los informes de
1922 y de 1923 declararon los dos «veinticinco parajes» cuando sus propias
transcripciones traen treinta y cuatro.

    python3 scripts/control_config.py lee_config.json \\
            --tabla /ruta/a/mapas_caldera/scripts/tabla_parajes.py \\
            [--informe BO-Salta-1923_...txt ...]

Sale con código 1 si falta algún topónimo del libro en el anillo 2, si hay
solapamiento entre anillos y falsos positivos, o si algún recuento del informe
no cierra.
"""
import json, re, sys, difflib, unicodedata, argparse
from collections import Counter

# ------------------------------------------------------------------ ayudas
def sd(s):
    """minúsculas sin diacríticos"""
    return ''.join(c for c in unicodedata.normalize('NFD', s.lower())
                   if unicodedata.category(c) != 'Mn')

ART = re.compile(r'^(el|la|los|las)\s+')
def clave(s):
    return ART.sub('', sd(s)).strip()

UNI = {'un':1,'uno':1,'una':1,'dos':2,'tres':3,'cuatro':4,'cinco':5,'seis':6,
 'siete':7,'ocho':8,'nueve':9,'diez':10,'once':11,'doce':12,'trece':13,
 'catorce':14,'quince':15,'dieciseis':16,'diecisiete':17,'dieciocho':18,
 'diecinueve':19,'veinte':20,'veintiun':21,'veintiuno':21,'veintidos':22,
 'veintitres':23,'veinticuatro':24,'veinticinco':25,'veintiseis':26,
 'veintisiete':27,'veintiocho':28,'veintinueve':29}
DEC = {'treinta':30,'cuarenta':40,'cincuenta':50,'sesenta':60,'setenta':70,
 'ochenta':80,'noventa':90}

def num(txt):
    t = sd(txt).replace('.', '').strip()
    if re.fullmatch(r'\d+', t):
        return int(t)
    p = [w for w in t.split() if w != 'y']
    if not p or len(p) > 3:
        return None
    tot = 0
    for w in p:
        if   w in DEC: tot += DEC[w]
        elif w in UNI: tot += UNI[w]
        else: return None
    return tot

def toponimos_del_libro(ruta_tabla):
    """Lee la lista T de tabla_parajes.py sin importar el módulo."""
    src = open(ruta_tabla, encoding='utf-8').read()
    m = re.search(r'^T = \[\n(.*?)^\]$', src, re.S | re.M)
    if not m:
        raise SystemExit(f'no encuentro la tabla T en {ruta_tabla}')
    ns = {}
    exec('T = [\n' + m.group(1) + ']', ns)
    return [n for n, *_ in ns['T']]

# ------------------------------------------------- 1. config contra libro
def cotejo(cfg, libro):
    a2 = {clave(x): x for x in cfg.get('anillo2', [])}
    a1 = {clave(x) for x in cfg.get('anillo1', [])}
    fp = {clave(x) for x in cfg.get('falsos_positivos', [])}
    apellidos = {sd(a[1]) for a in cfg.get('actores', []) if len(a) > 1}
    lib = {clave(x): x for x in libro}

    faltan = sorted(lib[k] for k in lib.keys() - a2.keys() - a1)

    sobra, variantes, personas, revisar = sorted(a2.keys() - lib.keys()), [], [], []
    canon = list(lib.keys())
    for k in sobra:
        if k in apellidos or any(k == sd(p) for p in apellidos):
            personas.append(a2[k]); continue
        cerca = difflib.get_close_matches(k, canon, n=1, cutoff=0.78)
        if cerca:
            variantes.append((a2[k], lib[cerca[0]])); continue
        revisar.append(a2[k])

    choques = sorted((a1 | set(a2)) & fp)
    return faltan, variantes, personas, revisar, choques

# ------------------------------------------- 2. recuentos de los informes
# el rótulo de la mesa y su circuito pueden ir en renglones distintos, y el
# separador entre nombres puede ser coma, punto o «y»: el original de 1923
# imprime «Cachanio. Despensa» y «El Monte Las Garrapatas» sin coma.
MESA = re.compile(r'MESA\s*(?:N[°º.]?|NUMERO|N\.)?\s*\d+\s*[.\-—]?\s*(.*?)'
                  r'(?=MESA\s*(?:N[°º.]?|NUMERO|N\.)?\s*\d|\nNOTA DE LECTURA|\n\n)',
                  re.S)
CIRC = re.compile(r'(?:CIRCUITO|Circuito)\s*:?\s*(.*)', re.S)

def parajes_del_informe(texto):
    nombres, pegados = [], []
    for m in MESA.finditer(texto):
        c = CIRC.search(m.group(1))
        if not c:
            continue
        bloque = re.sub(r'\[[^\]]*\]', '', re.sub(r'\s+', ' ', c.group(1)))
        for p in re.split(r',|\.|\sy\s', bloque):
            p = p.strip(' .-—')
            if 2 < len(p) < 40 and not re.match(r'MESA\s*(N|\d)', p, re.I):
                nombres.append(p)
                if len(p.split()) >= 4:
                    pegados.append(p)
    return nombres, pegados

def control_informe(ruta):
    t = open(ruta, encoding='utf-8', errors='replace').read()
    nombres, pegados = parajes_del_informe(t)
    declar = [(m.group(1), num(m.group(1)))
              for m in re.finditer(r'\b([a-záéíóúñ]+(?:\s+y\s+[a-záéíóúñ]+)?|\d+)\s+parajes\b',
                                   t, re.I)]
    declar = [(c, v) for c, v in declar if v is not None]
    return nombres, declar, pegados

# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('config')
    ap.add_argument('--tabla', required=True,
                    help='tabla_parajes.py del repositorio mapas_caldera')
    ap.add_argument('--informe', nargs='*', default=[])
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding='utf-8'))
    libro = toponimos_del_libro(a.tabla)
    faltan, variantes, personas, revisar, choques = cotejo(cfg, libro)

    print('=' * 78)
    print('COTEJO lee_config.json ↔ toponimia del libro')
    print(f'  anillo 1: {len(cfg.get("anillo1", []))}   '
          f'anillo 2: {len(cfg.get("anillo2", []))}   '
          f'actores: {len(cfg.get("actores", []))}   '
          f'topónimos del libro: {len(libro)}')
    print('=' * 78)

    print(f'\n1. EN EL LIBRO Y NO EN EL CONFIG — {len(faltan)}')
    print('   El barrido no los busca, de modo que no los ve pasar.')
    for x in faltan:
        print(f'     + {x}')

    print(f'\n2. VARIANTES DE GRAFÍA DE UN TOPÓNIMO QUE EL LIBRO YA TIENE — {len(variantes)}')
    print('   Sirven para buscar; conviene que el informe las colapse al canónico.')
    for v, c in variantes:
        print(f'     ~ {v:<28} -> {c}')

    print(f'\n3. PROBABLES APELLIDOS EN LA LISTA DE LUGARES — {len(personas)}')
    print('   Cada uno aparece también como apellido en «actores»: su acierto en')
    print('   el anillo 2 no prueba vecindad territorial.')
    for x in personas:
        print(f'     ! {x}')

    print(f'\n4. NI DEL LIBRO NI VARIANTE NI APELLIDO — {len(revisar)}')
    print('   Revisar a mano: suelen ser topónimos de otros departamentos.')
    for x in revisar:
        print(f'     ? {x}')

    if choques:
        print(f'\n5. TÉRMINOS QUE ESTÁN A LA VEZ EN UN ANILLO Y EN FALSOS POSITIVOS — {len(choques)}')
        for x in choques:
            print(f'     X {x}')

    anios = Counter(a[2] for a in cfg.get('actores', []) if len(a) > 2)
    raros = {k: v for k, v in anios.items() if not re.fullmatch(r'1[89]\d\d|20\d\d', str(k))}
    print(f'\n6. ACTORES POR AÑO DE ORIGEN')
    print('   ' + ', '.join(f'{k}: {v}' for k, v in sorted(anios.items())))
    if raros:
        print(f'   {sum(raros.values())} actores tienen por origen un número de edición '
              f'y no un año: {", ".join(sorted(raros))}.')
        print('   No es un error, pero conviene unificar el campo para poder')
        print('   medir cuánto aporta cada tramo al anillo de actores.')

    malos = 0
    for ruta in a.informe:
        nombres, declar, pegados = control_informe(ruta)
        print('\n' + '=' * 78)
        print(f'RECUENTO DE PARAJES DEL INFORME — {ruta.split("/")[-1]}')
        alto = len(nombres) + len(pegados)
        rango = (f'{len(nombres)}' if not pegados
                 else f'entre {len(nombres)} y {alto}')
        print(f'  nombres separados en los bloques MESA: {len(nombres)}'
              + (f'  (+{len(pegados)} pegados: el total real es {rango})'
                 if pegados else ''))
        if not declar:
            print('  el informe no declara ningún número de parajes')
        for crudo, v in declar:
            if len(nombres) <= v <= alto:
                print(f'  ok  «{crudo} parajes» cae en el rango de la transcripción')
            else:
                malos += 1
                print(f'  X   «{crudo} parajes» dice {v}, la transcripción trae '
                      f'{rango}')
        if pegados:
            print('  posibles nombres pegados por falta de separador en el '
                  'original (cada uno puede ser más de un paraje):')
            for p in pegados:
                print(f'     ~ {p}')
        if nombres:
            print('  ' + ', '.join(nombres))

    print('\n' + '=' * 78)
    mal = bool(faltan) or bool(choques) or malos
    if mal:
        print('HAY QUE TOCAR EL CONFIG (o el informe) antes del próximo barrido.')
    else:
        print('El config cubre la toponimia del libro y los recuentos cierran.')
    return 1 if mal else 0


if __name__ == '__main__':
    sys.exit(main())
