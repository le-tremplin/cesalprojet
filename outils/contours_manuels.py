#!/usr/bin/env python3
"""Contours corrigés à la main pour les espaces ouverts que le calcul automatique fusionne
(salle des fêtes, entrée du foyer). Les contours sont découpés dans la pièce réelle (vide entre
les murs du DXF) : ils suivent exactement les murs. Les locaux concernés reçoivent
« contour_fixe » : outils/integrer_cad.py ne les recalcule plus.

Usage : python3 outils/contours_manuels.py   (après outils/dxf_vers_svg.py et outils/integrer_cad.py)
"""
import importlib.util, json
from pathlib import Path

import ezdxf
from shapely.geometry import Point, box, MultiPolygon, Polygon
from shapely.ops import unary_union

RACINE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("c", RACINE / "outils" / "dxf_vers_svg.py")
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


def cellule(cv, murs, x, y, f=0.25):
    cadre = box(cv.x0, cv.y0, cv.x1, cv.y1)
    v = cadre.difference(murs.buffer(f, join_style=2))
    for q in (v.geoms if isinstance(v, MultiPolygon) else [v]):
        if q.contains(Point(x, y)):
            g = q.buffer(f, join_style=2).difference(murs)
            return max(g.geoms, key=lambda z: z.area) if isinstance(g, MultiPolygon) else g
    raise ValueError(f"pas de pièce en ({x}, {y})")


def main():
    d = json.loads((RACINE / "data" / "donnees.json").read_text(encoding="utf-8"))
    cv = c.Conv(ezdxf.readfile(RACINE / "plans" / "cad" / "rdc-haut.dxf"))
    murs = cv.murs()
    loc = {l["id"]: l for l in d["locaux"]}
    poly_m = lambda l: Polygon([((a / c.ECHELLE) + cv.x0, cv.y1 - b / c.ECHELLE) for a, b in l["forme"]["points"]]).buffer(0)

    # --- salle des fêtes : une seule pièce ouverte, partagée selon l'aménagement du projet
    sdf = cellule(cv, murs, 30, 54)
    fixes = {i: poly_m(loc[i]) for i in ("sanit-vest-rdc-haut", "bureau-rdc-haut", "sanitaires-rdc-haut", "sanitaires-pmr-rdc-haut") if i in loc}
    menage = fixes.get("bureau-rdc-haut", box(0, 0, 0, 0))
    vest = fixes.get("sanit-vest-rdc-haut", box(0, 0, 0, 0))
    zones = {
        "cuisine": box(31.60, 61.80, 37.02, 65.10),                    # entre le mur du bar et le mur de la réserve
        "reserve-cuisine-rdc-haut": box(37.10, 61.80, 41.70, 65.20),
        "bar-rdc-haut": box(31.50, 59.60, 38.75, 61.70),               # derrière le comptoir
        "rangement-mobilier-rdc-haut": box(24.20, 57.95, 28.25, 61.65),
        "degagement-de-service-rdc-haut": unary_union([box(24.20, 61.75, 31.55, 62.65), box(28.30, 62.65, 31.55, 65.20)]).difference(menage).difference(vest),
    }
    pris = unary_union(list(fixes.values()))
    for i, z in zones.items():
        g = z.intersection(sdf).difference(pris)
        zones[i] = max(g.geoms, key=lambda q: q.area) if isinstance(g, MultiPolygon) else g
        pris = pris.union(zones[i])
    salle = sdf.difference(pris.buffer(0.01))
    zones["salle-restaurant"] = max(salle.geoms, key=lambda q: q.area) if isinstance(salle, MultiPolygon) else salle

    # --- entrée du foyer : la pièce d'entrée et le local poubelles sont séparés par le mur x ≈ 47,65 m
    ent = cellule(cv, murs, 45.5, 29.0)
    # (au-dessus du mur du hall, y > 26,27 : les vantaux qui ouvrent sur le hall restent au hall ; les débattements
    #  de porte intérieurs sont rendus à la pièce, sans triangle blanc)
    secteurs = [sc for sc, _ in cv.secteurs_portes()]
    # local poubelles : tout le sol libre entre ses murs (portes ignorées), donc débattement compris
    libre = box(cv.x0, cv.y0, cv.x1, cv.y1).difference(cv.murs(portes=False)).intersection(box(47.68, 26.27, 48.93, 99))
    lp = next((q for q in (libre.geoms if isinstance(libre, MultiPolygon) else [libre]) if q.contains(Point(48.3, 29.0))), None)
    for i, clip in (("entree-rdc-haut", box(0, 26.27, 47.62, 99)),) + ((("local-poubelles-rdc-haut", box(47.68, 26.27, 48.93, 99)),) if lp is None else ()):
        z = ent.intersection(clip)
        z = unary_union([z] + [sc.buffer(0.02) for sc in secteurs if clip.contains(sc.centroid) and sc.distance(z) < 0.3]).intersection(clip)
        zones[i] = max(z.geoms, key=lambda q: q.area) if isinstance(z, MultiPolygon) else z
    if lp is not None:
        zones["local-poubelles-rdc-haut"] = lp

    # --- bar du restaurant (bât. 1) : angle nord-ouest, contre le mur nord, hors débattement des portes
    # salle entière du restaurant = hachure « Restaurant » du DXF (208 m²), recalculée à chaque fois
    meta = json.loads((RACINE / "plans" / "rdc-haut.salles.json").read_text(encoding="utf-8"))
    sr = next(x for x in meta["salles"] if x["nom"] == "Restaurant")
    resto = Polygon([((a / c.ECHELLE) + cv.x0, cv.y1 - b / c.ECHELLE) for a, b in sr["contour"]]).buffer(0)
    bar = resto.intersection(box(0.0, 27.85, 4.55, 31.2))
    zones["bar-du-restaurant-rdc-haut"] = bar
    zones["restaurant-rdc-haut"] = resto.difference(bar.buffer(0.01))

    # --- RDC bas : local technique 6 (soufflage) = compartiment sud du local de rangement (cloisons du DXF)
    cvb = c.Conv(ezdxf.readfile(RACINE / "plans" / "cad" / "rdc-bas.dxf"))
    mb = cvb.murs()
    px = lambda X, Y: ((X / c.ECHELLE) + cvb.x0, cvb.y1 - Y / c.ECHELLE)
    mb_ = json.loads((RACINE / "plans" / "rdc-bas.salles.json").read_text(encoding="utf-8"))
    sr = next(x for x in mb_["salles"] if x["nom"] == "Local de rangement")
    rang = Polygon([px(a, b) for a, b in sr["contour"]]).buffer(0)          # zone complète du plan (44 m²)
    (ax, ay), (bx, by) = px(100, 1725), px(340, 1845)                         # compartiment sud, entre cloisons
    lt6 = rang.intersection(box(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)))
    zones_b = {"local-techn-6": lt6, "local-de-rangement-rdc-bas": rang.difference(lt6.buffer(0.02))}
    for i, g in zones_b.items():
        if isinstance(g, MultiPolygon):
            g = max(g.geoms, key=lambda q: q.area)
        g = g.simplify(0.03)
        loc[i]["forme"] = {"type": "poly", "points": [[round(a, 1), round(b, 1)] for a, b in (cvb.P(*q) for q in list(g.exterior.coords)[:-1])]}
        loc[i]["surface"] = f"{g.area:.1f} m²".replace(".", ",")
        loc[i]["contour_fixe"] = True
        loc[i]["remarques"] = (loc[i].get("remarques") or "").replace("Contour recalé automatiquement : à vérifier en mode édition.", "").strip()
        print(f"{i:34s} {g.area:6.1f} m²")

    for i, g in zones.items():
        if i not in loc:
            print("absent :", i)
            continue
        if isinstance(g, MultiPolygon):
            g = max(g.geoms, key=lambda q: q.area)
        g = g.simplify(0.03)
        loc[i]["forme"] = {"type": "poly", "points": [[round(a, 1), round(b, 1)] for a, b in (cv.P(*q) for q in list(g.exterior.coords)[:-1])]}
        loc[i]["surface"] = f"{g.area:.1f} m²".replace(".", ",")
        loc[i]["contour_fixe"] = True
        print(f"{i:34s} {g.area:6.1f} m²")
    (RACINE / "data" / "donnees.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
