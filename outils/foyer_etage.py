#!/usr/bin/env python3
"""Reconstruit en DAO un étage courant du foyer (R+2, identique aux R+3 et R+4)
à partir des cotes relevées sur le plan DOE Ex10a (scan 200 dpi, échelle 1/100).

Sortie : plans/cad/r2.dxf, avec les mêmes calques que les plans des RDC
(A-MURS, A-MURS-HACHURES, A-PORTES, A-FENETRES, A-ESCALIERS, A-SALLES-TEXTE,
A-SALLES-SURFACES, A-CARTOUCHE). Unité : mètre.

Méthode :
- les mesures sont en pixels du scan (200 dpi) ; 79,2 px = 1 m, vérifié sur les
  cotes 577, 426 et 310 du plan et sur la trame de 3,10 m entre axes ;
- chaque mur est un axe + une épaisseur ; les murs sont fusionnés, puis les baies
  (portes, fenêtres) y sont découpées ;
- les salles sont trouvées dans le vide entre les murs, leur surface est calculée.
Les éléments relevés de façon approximative sont listés dans A_VERIFIER.

Usage : python3 outils/foyer_etage.py [2|3|4]   (numéro d'étage, 2 par défaut)
"""
import math, sys
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment
from shapely.geometry import LineString, Point, Polygon, box, MultiPolygon
from shapely.ops import unary_union
from shapely import affinity

RACINE = Path(__file__).resolve().parent.parent
ETAGE = int(sys.argv[1]) if len(sys.argv) > 1 else 2
LOGEMENTS = ETAGE in (2, 3)   # R+2 et R+3 : chambres réunies en logements ; R+1 et R+4 : structure conservée
PX = 79.2            # pixels du scan par mètre
X0, Y0 = 250, 2720   # origine du repère (pixels du scan)

A_VERIFIER = [
    "Aile est (chambres 229 à 231 et local) : murs biais relevés à ±0,3 m.",
    "Dégagement de la façade ouest et accès à l'escalier sud-ouest : simplifiés.",
    "Aménagements intérieurs : proposition architecturale, non validée techniquement (réseaux à relever).",
    "Chambres de l'aile est (murs biais) : aménagement dessiné dans un repère approché, à ajuster sur relevé.",
    "Partie est de la barre (axes 10 à 23) : le DOE ne dessine aucune gaine hachurée ; aucune n'a été ajoutée.",
    "R+2 / R+3 (grands studios) : le refend du noyau entre deux anciennes chambres est démoli, seul le bloc des descentes "
    "est conservé (principe du dossier du groupe, plans R+3/R+4) : rôle porteur à vérifier par un BET (linteau ou poutre).",
    "Gaines des descentes EU/EV/EP : en flèche, 0,80 m de large, côtés droits jusqu'à 1,30 m du mur du couloir puis pointe "
    "à 1,73 m (relevé du DOE) ; le dossier du groupe donne 0,80 x 1,40 m hors tout : pointe à confirmer sur site.",
    "Portes palières des studios : baies existantes réutilisées, près de la cloison opposée au noyau (dossier du groupe) ; "
    "aile est et bloc ouest : position à vérifier.",
    "Numérotation : celle du dossier du groupe (ouest, rangée sud, rangée nord, aile est).",
]


def m(x, y):
    """pixels du scan → mètres (y vers le haut)."""
    return ((x - X0) / PX, (Y0 - y) / PX)


# ------------------------------------------------------------------ relevés (pixels du scan)
Y_A = 1231          # façade nord, partie ouest (axe A)
Y_B = 1567          # cloison entre les deux chambres ouest (axe B)
Y_CN = 1685         # mur nord du couloir (= façade nord à l'est de l'escalier central)
Y_CS = 1810         # mur sud du couloir (axe C)
Y_S = 2260          # façade sud
X_1 = 414           # façade ouest (axe 1)
X_DEG = 877         # mur du dégagement ouest
CLOISONS_SUD = [1004, 1253, 1498, 1744, 1989, 2234, 2486, 2738, 2982, 3227, 3474, 3718, 3964,
                4210, 4455, 4699, 4953, 5204, 5448, 5690]
NOYAUX = {1253, 1744, 2234, 2738, 3227, 3718, 4210, 4699, 5204}   # cloisons avec cellules sanitaires en miroir
CLOISONS_NORD = [1004, 1253, 1498, 1744, 1989, 2234, 2486]

EP_FACADE, EP_REFEND, EP_CLOISON = 0.30, 0.20, 0.15

murs = []       # (LineString en mètres, épaisseur, porteur)
baies = []      # polygones à découper dans les murs
portes = []     # (charnière, direction du vantail, sens d'ouverture, largeur)
fenetres = []   # (point a, point b, épaisseur)
escaliers = []  # lignes
salles = []     # (nom, point en pixels, id d'étude)
boites = []     # gaines et ascenseurs : (calque, nom, x0, y0, x1, y1, fiabilité) en pixels
equip = []      # mobilier / équipements dessinés (polylignes en pixels)
# gaines techniques relevées sur le DOE Ex10a (carrés hachurés et blocs « GAINES »)
# G1 (1022, 1815) et G2 (2005, 1812) : supprimées à la demande du groupe (plus nécessaires avec les gaines des descentes).
# G3 (1505, 1617) : supprimée à la demande du groupe.
GAINES = {4: (2401, 1495, 2484, 1680), 5: (5707, 1950, 5795, 2190)}
for i, (x0, y0, x1, y1) in GAINES.items():
    boites.append(("A-GAINES", f"Gaine G{i}", x0, y0, x1, y1, "C"))
# Gaines techniques des noyaux sanitaires, relevées par le groupe (annotations bleues étage 1, jaunes étage 2) :
# l'espace entre les deux kitchenettes d'origine, dos à dos sur l'axe du noyau, du mur du couloir jusqu'à la pointe
# des cellules sanitaires. Identiques aux 4 niveaux de logement ; elles ne peuvent pas être déplacées.
# Forme réelle (DOE, annotations roses du groupe) : une FLÈCHE, pas un rectangle. 0,80 m de large, côtés droits jusqu'à
# 1,30 m de l'axe du mur du couloir, puis pointe sur l'axe du noyau à 1,73 m : elle déborde dans les salles d'eau.
G_DEMI, G_DROIT, G_POINTE = 0.40, 1.30, 1.73
GW, GD = G_DEMI, G_POINTE
GP = G_DEMI - EP_REFEND / 2  # débord de la gaine dans chaque logement (m) depuis la face du refend
GAINE_POLY = {}              # nom → contour en pixels


def fleche(xn, y_c, sg):
    return [(xn + u * PX, y_c + sg * v * PX) for u, v in
            [(-G_DEMI, 0.0), (G_DEMI, 0.0), (G_DEMI, G_DROIT), (0.0, G_POINTE), (-G_DEMI, G_DROIT)]]


for i, xn in enumerate([1253, 1744, 2234, 2738, 3227, 3718, 4210, 4699, 5204], 1):
    GAINE_POLY[f"Gaine S{i}"] = fleche(xn, Y_CS, 1)
    boites.append(("A-GAINES", f"Gaine S{i}", xn - GW * PX, Y_CS, xn + GW * PX, Y_CS + GD * PX, "C"))
for i, xn in enumerate([1253, 1744], 1):
    GAINE_POLY[f"Gaine N{i}"] = fleche(xn, Y_CN, -1)
    boites.append(("A-GAINES", f"Gaine N{i}", xn - GW * PX, Y_CN - GD * PX, xn + GW * PX, Y_CN, "C"))


def forme_boite(b):
    """Contour (mètres) d'une gaine ou d'un ascenseur : flèche pour les gaines des noyaux, rectangle sinon."""
    if b[1] in GAINE_POLY:
        return Polygon([m(*p) for p in GAINE_POLY[b[1]]])
    return box(*m(b[2], b[5]), *m(b[4], b[3]))
# le refend s'arrête au droit de la gaine (la gaine est un vide continu sur toute sa largeur, comme sur le DOE)
GAINES_NOYAUX = [b for b in boites if b[1].startswith(("Gaine S", "Gaine N"))]
boites.append(("A-ASCENSEURS", "Ascenseur nord", 2305, 1241, 2476, 1354, "C"))
boites.append(("A-ASCENSEURS", "Ascenseur est", 5620, 2530, 5788, 2620, "C"))
boites.append(("A-GAINES", "Vide-ordures", 5620, 2280, 5788, 2505, "C"))
# Paires réunies (R+2, R+3) : cloison du milieu = cloison « gaine » (non porteuse de cellules), entre deux noyaux
SDE = {}        # index de l'unité → contour de sa salle d'eau (pixels), pour le calcul pièce / SdE
legers = []     # cloisons d'aménagement (dessinées, mais exclues du contour des unités)
unites = []     # (nom affiché, numéro, point pixels) : chaque chambre / logement = une zone cliquable
PORTE_DEPUIS_CLOISON = 0.15   # m : porte palière existante, contre la cloison opposée au noyau (dossier du groupe, R+4)


def unite(nom, pt, sde=None):
    if sde:
        SDE[len(unites)] = sde
    unites.append((nom, "", pt))


def mur_leger(pts, ep=0.08):
    legers.append((LineString([m(*p) for p in pts]), ep))


def cote_vers(seg, vec):
    """Sens d'ouverture (+1 / -1) pour qu'une porte posée sur seg (pixels) ouvre dans la direction vec (pixels)."""
    (x0, y0), (x1, y1) = seg[0], seg[-1]
    ux, uy = x1 - x0, -(y1 - y0)                 # en mètres, y vers le haut
    nx, ny = -uy, ux
    return 1 if nx * vec[0] + ny * (-vec[1]) > 0 else -1


def cercle(c, r):
    return [(c[0] + r * PX * math.cos(t * math.pi / 6), c[1] + r * PX * math.sin(t * math.pi / 6)) for t in range(13)]


def amenager(O, U, V, W, D, lit=0.90, pmr=False, cuisine=True, gaine=True, decal=0.0):
    """Petit studio (principe du dossier du groupe, plan R+4) dans un repère local en mètres :
    O = coin côté entrée (cloison opposée au noyau) et côté couloir, en pixels ; U = vecteur unité (pixels / m) vers le
    noyau ; V = vecteur unité vers la façade ; W = largeur utile, D = profondeur utile.
    Salle d'eau 1,75 x 2,10 contre la gaine (douche 80 x 120 côté entrée, WC sous la gaine, vasque), kitchenette sous la
    salle d'eau, lit 90 côté façade, bureau et rangement côté gaine. Renvoie le contour de la salle d'eau (pixels)."""
    P0 = lambda u, v: (O[0] + u * U[0] + v * V[0], O[1] + u * U[1] + v * V[1])
    P = lambda u, v: P0(u, v + decal)          # bloc salle d'eau + kitchenette, décalé si la porte palière l'impose
    rect = lambda u0, v0, u1, v1: [P(u0, v0), P(u1, v0), P(u1, v1), P(u0, v1), P(u0, v0)]
    rect0 = lambda u0, v0, u1, v1: [P0(u0, v0), P0(u1, v0), P0(u1, v1), P0(u0, v1), P0(u0, v0)]
    if pmr:
        ls, ps = 1.70, 2.40          # salle d'eau PMR existante (~4,1 m²)
    elif gaine:
        ls, ps = 1.75, 2.10
    else:
        ls, ps = 1.50, 2.30          # unités sans gaine de noyau (bloc ouest, aile est)
    u0 = W - ls
    mur_leger(([P(W, 0.0)] if decal else []) + [P(u0, 0.0), P(u0, ps), P(W, ps)])
    lp = 0.90 if pmr else 0.70
    seg = [P(u0, ps), P(u0, 0.0)]
    # porte COULISSANTE en applique côté chambre (une porte battante balaierait la penderie et le placard à balais)
    baie_sur(seg[0], seg[-1], 0.12, lp, 0.08)
    v_h = ps - 0.12                                                                       # haut de la baie
    equip.append(rect(u0 - 0.07, v_h - 2 * lp + 0.05, u0 - 0.03, v_h - lp + 0.05))       # vantail ouvert
    equip.append([P(u0 - 0.09, v_h + 0.05), P(u0 - 0.09, v_h - 2 * lp)])                 # rail
    if pmr:
        equip.append(rect(W - 0.95, 0.05, W - 0.05, 0.95))                              # douche de plain-pied
        equip.append([P(W - 0.95, 0.05), P(W - 0.05, 0.95)])
        equip.append(rect(u0 + 0.05, 0.10, u0 + 0.45, 0.75))                            # WC
        equip.append(rect(W - 0.55, ps - 0.50, W - 0.05, ps - 0.05))                    # lavabo
        equip.append([P(u0 + ls / 2 + 0.75 * math.cos(t * math.pi / 12), 1.30 + 0.75 * math.sin(t * math.pi / 12)) for t in range(25)])
    else:
        equip.append(rect(u0 + 0.05, 0.05, u0 + 0.85, 1.25))                            # douche 80 x 120 côté entrée
        equip.append([P(u0 + 0.05, 0.05), P(u0 + 0.85, 1.25)])
        equip.append(rect(W - 0.75, ps - 0.65, W - 0.35, ps - 0.05))                    # WC sous la gaine
        if gaine:                                                                        # niche à étagères sous le biais
            e2 = EP_REFEND / 2
            vd = G_DROIT - e2
            pente = (G_POINTE - G_DROIT) / G_DEMI
            vb = vd + GP * pente                                                         # biais au nu du refend
            equip.append([P(W - GP, vd), P(W, vb), P(W, ps - 0.03), P(W - GP, ps - 0.03), P(W - GP, vd)])
            for f in (0.4, 0.75):
                vv = vd + f * (ps - 0.03 - vd)
                equip.append([P(W - GP, vv), P(min(W, W - GP + (vv - vd) / pente), vv)])
        equip.append(rect(W - 1.25, ps - 0.45, W - 0.80, ps - 0.05))                    # vasque
    if cuisine:                                                                          # kitchenette sous la salle d'eau
        k0, k1 = ps + 0.05, ps + 0.65
        equip.append(rect(u0, k0, W, k1))
        equip.append(rect(W - 0.55, k0 + 0.10, W - 0.15, k1 - 0.10))                    # évier
        for du in (0.30, 0.62):
            equip.append(cercle(P(u0 + du, (k0 + k1) / 2), 0.10))                       # 2 plaques
    equip.append(rect0(0.0, D - 1.95, lit, D - 0.05))                                    # lit côté façade
    equip.append(rect0(0.05, D - 0.50, lit - 0.05, D - 0.10))                            # oreiller
    # Rangements CÔTÉ GAINE (principe du dossier du groupe) : l'entrée reste libre, passage de 1,15 m le long de la salle
    # d'eau. Devant la kitchenette, 0,90 m de dégagement ; puis placard à balais (30 cm) et penderie (60 cm) dans un même
    # meuble de 60 cm de profondeur ; bureau dans l'angle de la façade.
    kfin = ps + decal + (0.65 if cuisine else 0.0)
    if D - kfin > 2.40:
        vr = kfin + 0.90
        equip.append(rect0(W - 0.60, vr, W, vr + 0.30))                                  # placard à balais
        equip.append([P0(W - 0.60, vr), P0(W, vr + 0.30)])
        equip.append([P0(W - 0.60, vr + 0.30), P0(W, vr)])
        equip.append(rect0(W - 0.60, vr + 0.30, W, min(vr + 0.90, D - 0.65)))           # penderie
        equip.append([P0(W - 0.60, vr + 0.30), P0(W, min(vr + 0.90, D - 0.65))])
        equip.append(rect0(W - 1.20, D - 0.60, W, D - 0.05))                             # bureau côté gaine
    else:                                                                                # unité trop courte : à l'entrée
        equip.append(rect0(0.0, 1.05, 0.60, 1.35))
        equip.append([P0(0.0, 1.05), P0(0.60, 1.35)])
        equip.append([P0(0.0, 1.35), P0(0.60, 1.05)])
    return rect(u0, 0.0, W, ps)


def repere_baie(a, b, y_c, y_f):
    """a, b : cloisons (pixels) ; origine contre la cloison qui n'est pas un noyau sanitaire (côté entrée)."""
    sg = 1 if y_f > y_c else -1
    xn, xk = (a, b) if b in NOYAUX else (b, a)
    d = 1 if xk > xn else -1
    O = (xn + d * 0.08 * PX, y_c + sg * 0.10 * PX)
    U, V = (d * PX, 0.0), (0.0, sg * PX)
    W = abs(xk - xn) / PX - 0.18
    D = abs(y_f - y_c) / PX - 0.25
    return O, U, V, W, D, xn, sg


def grand_studio(a, xc, c, y_c, y_f, seg_couloir, cote_porte):
    """Grand studio (principe du dossier du groupe, plan R+3) : deux anciennes chambres [a, xc] et [xc, c] réunies
    autour du bloc des descentes (gaine du noyau xc), refend du noyau démoli. Entrée créée à droite de la kitchenette
    (anciennes portes rebouchées). Renvoie (point de l'unité, contour de la salle d'eau).

    Angle salle d'eau / gaine / kitchenette (cotes depuis le nu du mur du couloir) :
    - la gaine a ses côtés droits jusqu'à vd = 1,20 m puis sa pointe à vt = 1,63 m, sur l'axe du noyau ;
    - un débord maçonné (8 cm de large, 5 cm au-delà de la pointe) prolonge la flèche : c'est lui qui reçoit la cloison
      basse de la salle d'eau (on ne fixe pas de cloison neuve sur la gaine existante). La cloison (7 cm) part de la
      cloison a et vient mourir sur le débord ; son nu côté pièce affleure le bout du débord (vp = 1,68 m) ;
    - côté kitchenette : plus aucune cloison. Le plan de travail (60 cm) longe le côté droit de la gaine, puis son
      dosseret suit le biais de la pointe : l'angle s'élargit (≈ 1 m de profondeur utile) et reçoit les 2 plaques ;
      le plan s'arrête sur l'alignement du nu de la cloison de la salle d'eau, un seul front droit vers la pièce ;
    - côté salle d'eau : WC suspendu contre le côté droit de la gaine (raccordement direct sur la chute), vasque,
      douche 90 x 140 contre la cloison a, niche à étagères dans le triangle sous le biais de la pointe."""
    sg = 1 if y_f > y_c else -1
    O = (a + 0.08 * PX, y_c + sg * 0.10 * PX)
    P = lambda u, v: (O[0] + u * PX, O[1] + sg * v * PX)
    rect = lambda u0, v0, u1, v1: [P(u0, v0), P(u1, v0), P(u1, v1), P(u0, v1), P(u0, v0)]
    uc = (xc - a) / PX - 0.08                 # axe du noyau
    W = (c - a) / PX - 0.16
    D = abs(y_f - y_c) / PX - 0.25
    e2 = EP_REFEND / 2
    vd, vt = G_DROIT - e2, G_POINTE - e2      # fin des côtés droits, pointe (depuis le nu du couloir)
    ug, ul = uc + G_DEMI, uc - G_DEMI         # nus de la gaine côté kitchenette / côté salle d'eau
    pente = (vt - vd) / G_DEMI                # biais de la pointe (m par m)
    biais = lambda u: vt - abs(u - uc) * pente
    DEB, EPC = 0.20, 0.07                     # débord en pointe : 20 cm dans l'axe de la flèche
    vp = vt + DEB                             # nu de la cloison côté pièce = bout du débord
    # débord en bout de flèche (pris dans le biais) et cloison basse de la salle d'eau
    mur_leger([P(uc, vt - 0.01), P(uc, vp)], ep=0.08)
    mur_leger([P(0.0, vp - EPC / 2), P(uc, vp - EPC / 2)], ep=EPC)
    # côté kitchenette : joue en plaque de plâtre (5 cm) dans le prolongement du côté droit de la gaine, refermée sur le
    # débord : la kitchenette s'adosse à un mur droit sur toute sa longueur ; le vide triangulaire derrière sert de
    # gaine de cuisine (évacuation de l'évier, conduit de la hotte vers la VMC).
    mur_leger([P(ug - 0.025, vd + 0.03), P(ug - 0.025, vp - EPC / 2)], ep=0.05)
    # le petit volume entre le débord, la joue et la pointe s'ouvre sur le séjour : placard à balais (porte de 30)
    seg_pl = [P(uc + 0.04, vp - EPC / 2), P(ug - 0.05, vp - EPC / 2)]
    mur_leger([P(uc, vp - EPC / 2), P(ug, vp - EPC / 2)], ep=EPC)
    porte(seg_pl, 0.0, larg=(ug - 0.05) - (uc + 0.04), ep=EPC, cote=cote_vers(seg_pl, (0.0, sg)))
    seg = [P(0.0, vp - EPC / 2), P(uc, vp - EPC / 2)]
    porte(seg, 1.05, larg=0.73, ep=EPC, cote=cote_vers(seg, (0.0, sg)))                 # ouvre vers la pièce
    vi = vp - EPC                                                                         # nu intérieur de la cloison
    # salle d'eau
    equip.extend([rect(0.03, 0.03, 0.93, min(1.40, vi - 0.03)), [P(0.03, 0.03), P(0.93, min(1.40, vi - 0.03))],   # douche 90 x 140
                  rect(1.10, 0.03, 1.65, 0.45), cercle(P(1.375, 0.22), 0.12),                                    # vasque
                  rect(ul - 0.42, 0.03, ul - 0.02, 0.58), rect(ul - 0.40, 0.03, ul - 0.04, 0.13)])               # WC suspendu contre la gaine
    # niche à étagères dans le triangle sous le biais (côté salle d'eau)
    niche = [P(ul, vd), P(uc - 0.04, biais(uc - 0.04)), P(uc - 0.04, vi), P(ul, vi), P(ul, vd)]
    equip.append(niche)
    for f in (0.35, 0.65):
        vv = vd + f * (vi - vd)
        equip.append([P(ul, vv), P(min(uc - 0.04, ul + (vv - vd) / pente), vv)])
    # kitchenette linéaire de 1,80 m, profondeur 60 cm, adossée à la gaine puis à la joue, arrêtée sur l'alignement de la
    # cloison de la salle d'eau : réfrigérateur sous plan côté entrée, évier au centre, domino 2 plaques côté pièce
    k1 = ug + 0.60
    equip.append(rect(ug, 0.03, k1, vp))
    equip.append(rect(ug + 0.04, 0.07, k1 - 0.04, 0.60))                               # réfrigérateur sous plan
    equip.append(rect(ug + 0.08, 0.11, k1 - 0.08, 0.20))
    equip.append(rect(ug + 0.08, 0.70, k1 - 0.10, 1.10))                               # évier
    equip.append(cercle(P(ug + 0.28, 0.90), 0.04))
    equip.append(rect(ug + 0.06, vp - 0.62, k1 - 0.06, vp - 0.08))                     # domino 2 plaques
    for cv in (vp - 0.48, vp - 0.22):
        equip.append(cercle(P(ug + 0.30, cv), 0.10))
    d0 = (a - seg_couloir[0][0]) / PX + 0.08 + k1 + 0.10                               # entrée à droite de la kitchenette
    porte(seg_couloir, d0, larg=0.85, ep=EP_REFEND, cote=cote_porte)
    equip.extend([rect(0.05, 2.95, 2.05, 4.40), rect(0.10, 3.00, 0.50, 4.35),          # lit 140 contre la cloison a
                  rect(uc - 0.50, D - 1.15, uc + 0.30, D - 0.45),                      # table et 2 chaises
                  cercle(P(uc - 0.70, D - 0.80), 0.18), cercle(P(uc + 0.50, D - 0.80), 0.18),
                  rect(W - 0.60, D - 1.30, W, D - 0.05),                               # bureau
                  rect(W - 0.85, 2.30, W - 0.05, 3.95),                                # canapé
                  rect(W - 0.60, 0.05, W, 1.20), [P(W - 0.60, 0.05), P(W, 1.20)]])     # penderie
    return ((a + c) / 2, y_c + sg * 3.4 * PX), [P(0.0, 0.0), P(uc, 0.0), P(uc, vi), P(0.0, vi), P(0.0, 0.0)]


def mur(pts, ep, porteur=False):
    murs.append((LineString([m(*p) for p in pts]), ep, porteur))


def baie_sur(p1, p2, d0, larg, ep):
    """Découpe une baie le long du segment p1→p2 (pixels), à d0 m de p1, largeur larg (m)."""
    a, b = Point(m(*p1)), Point(m(*p2))
    L = a.distance(b)
    ux, uy = (b.x - a.x) / L, (b.y - a.y) / L
    s = (a.x + ux * d0, a.y + uy * d0)
    e = (a.x + ux * (d0 + larg), a.y + uy * (d0 + larg))
    nx, ny = -uy, ux
    k = ep / 2 + 0.02
    baies.append(Polygon([(s[0] + nx * k, s[1] + ny * k), (e[0] + nx * k, e[1] + ny * k),
                          (e[0] - nx * k, e[1] - ny * k), (s[0] - nx * k, s[1] - ny * k)]))
    return s, e, (ux, uy), (nx, ny)


def porte(seg, d0, larg=0.83, ep=EP_CLOISON, cote=1, charniere="debut"):
    s, e, u, n = baie_sur(seg[0], seg[-1], d0, larg, ep)
    h = s if charniere == "debut" else e
    autre = e if charniere == "debut" else s
    portes.append((h, autre, (n[0] * cote, n[1] * cote), larg))


def fenetre(seg, d0, larg=1.20, ep=EP_FACADE):
    s, e, u, n = baie_sur(seg[0], seg[-1], d0, larg, ep)
    fenetres.append((s, e, n, ep))


def tour_escalier(x0, y0, x1, y1, cote_arrondi, nb_marches=9):
    """Cage d'escalier rectangulaire fermée par un demi-cercle (relevé DOE)."""
    if cote_arrondi in ("est", "ouest"):
        r = (y1 - y0) / 2
        cx = x1 if cote_arrondi == "est" else x0
        cy = (y0 + y1) / 2
        arc = [(cx + (1 if cote_arrondi == "est" else -1) * r * math.sin(t * math.pi / 16),
                cy - r * math.cos(t * math.pi / 16)) for t in range(17)]
        if cote_arrondi == "est":
            mur([(x0, y0), (x1, y0)] + arc[1:-1] + [(x1, y1), (x0, y1)], EP_REFEND, True)
        else:
            mur([(x1, y0), (x0, y0)] + arc[1:-1] + [(x0, y1), (x1, y1)], EP_REFEND, True)
        # deux volées de marches de part et d'autre d'un mur d'échiffre
        ym = (y0 + y1) / 2
        xa, xb = (x0 + 10, x1 - 10)
        for k in range(nb_marches + 1):
            x = xa + (xb - xa) * k / nb_marches
            escaliers.append(LineString([m(x, y0 + 8), m(x, ym - 6)]))
            escaliers.append(LineString([m(x, ym + 6), m(x, y1 - 8)]))
        escaliers.append(LineString([m(xa, ym), m(xb, ym)]))
        return r


# ------------------------------------------------------------------ barre principale
# façades et couloir
mur([(X_1, Y_A), (2486, Y_A)], EP_FACADE, True)                       # façade nord ouest
mur([(X_1, Y_A), (X_1, Y_CS)], EP_FACADE + 0.02, True)                # pignon ouest
mur([(X_1, Y_CS), (1004, Y_CS)], EP_FACADE, True)                     # façade sud du bloc ouest
mur([(1004, Y_S), (5690, Y_S)], EP_FACADE, True)                      # façade sud
mur([(1004, Y_CS), (1004, Y_S)], EP_FACADE, True)                     # retour façade sud ouest
mur([(2640, Y_CN), (5695, Y_CN)], EP_FACADE, True)                    # façade nord du couloir
mur([(1004, Y_CN), (2486, Y_CN)], EP_REFEND, True)                    # mur nord du couloir (côté chambres)
mur([(1004, Y_CS), (5690, Y_CS)], EP_REFEND, True)                    # mur sud du couloir
mur([(2486, Y_A), (2486, Y_CN)], EP_REFEND, True)                     # refend axe 8
# bloc ouest (2 chambres + dégagement)
mur([(X_1, Y_B), (X_DEG, Y_B)], EP_REFEND, True)
mur([(X_DEG, 1436), (X_DEG, Y_CS)], EP_CLOISON)
mur([(X_DEG, 1436), (1004, 1436)], EP_CLOISON)
mur([(1004, Y_A), (1004, Y_CN)], EP_REFEND, True)
porte([(X_DEG, 1436), (X_DEG, Y_CS)], 0.25, cote=-1)                  # logement couple
porte([(X_DEG, 1436), (X_DEG, Y_CS)], 3.40, cote=-1)                  # studio ouest
s1 = amenager((X_DEG - 6, Y_B - 8), (0.0, -PX), (-PX, 0.0), (Y_B - Y_A) / PX - 0.25, (X_DEG - X_1) / PX - 0.25, lit=1.40, gaine=False)
s2 = amenager((X_DEG - 6, Y_CS - 8), (0.0, -PX), (-PX, 0.0), (Y_CS - Y_B) / PX - 0.25, (X_DEG - X_1) / PX - 0.25, gaine=False)
unite("Logement couple", (640, 1400), s1)
unite("Studio", (640, 1690), s2)
COULOIR_S, COULOIR_N = [(1004, Y_CS), (5690, Y_CS)], [(1004, Y_CN), (2486, Y_CN)]
# portes d'accès aux gaines, depuis le couloir
def porte_gaine(seg, d0, sg):
    """Porte de visite de la gaine (0,60 m) : baie dans le mur du couloir ; vantail et arc dessinés sur le calque des
    équipements pour ne pas recouper le couloir en plusieurs pièces."""
    s0, e0, u, n = baie_sur(seg[0], seg[-1], d0, 0.60, EP_REFEND)
    ip = lambda q: (q[0] * PX + X0, Y0 - q[1] * PX)
    h, r = s0, 0.60
    pts = [(h[0] + r * (u[0] * math.cos(t * math.pi / 12) + n[0] * sg * math.sin(t * math.pi / 12)),
            h[1] + r * (u[1] * math.cos(t * math.pi / 12) + n[1] * sg * math.sin(t * math.pi / 12))) for t in range(7)]
    equip.append([ip(h)] + [ip(q) for q in pts])


for nom, pts in GAINE_POLY.items():
    xn = (pts[0][0] + pts[1][0]) / 2
    if nom.startswith("Gaine S"):
        porte_gaine(COULOIR_S, (xn - 1004) / PX - 0.30, 1)
    else:
        porte_gaine(COULOIR_N, (xn - 1004) / PX - 0.30, -1)

# rangée sud (19 travées)
for c in CLOISONS_SUD[1:-1]:
    if LOGEMENTS and c in NOYAUX:                     # grands studios : refend du noyau démoli (bloc des descentes conservé)
        continue
    mur([(c, Y_CS), (c, Y_S)], EP_REFEND if c in NOYAUX else EP_CLOISON, c in NOYAUX)
mur([(5690, Y_CS), (5690, Y_S)], EP_FACADE, True)
for a, b in zip(CLOISONS_SUD, CLOISONS_SUD[1:]):
    fenetre([(1004, Y_S), (5690, Y_S)], ((a + b) / 2 - 1004) / PX - 0.6)
    if LOGEMENTS and b in NOYAUX:
        continue
    if LOGEMENTS and a in NOYAUX:
        a0 = CLOISONS_SUD[CLOISONS_SUD.index(a) - 1]
        pt, sde = grand_studio(a0, a, b, Y_CS, Y_S, COULOIR_S, -1)
        unite("Grand studio", pt, sde)
        continue
    xn = a if b in NOYAUX else b
    d0 = (xn - 1004) / PX + (PORTE_DEPUIS_CLOISON if xn == a else -PORTE_DEPUIS_CLOISON - 0.83)
    porte(COULOIR_S, d0, ep=EP_REFEND, cote=-1)
    O, U, V, W, D, _, _ = repere_baie(a, b, Y_CS, Y_S)
    unite("Studio", ((a + b) / 2, (Y_CS + Y_S) / 2 + 40), amenager(O, U, V, W, D, gaine=(b in NOYAUX or a in NOYAUX)))

# rangée nord (axes 2 à 8)
for a, b in zip(CLOISONS_NORD, CLOISONS_NORD[1:]):
    if a != 1004 and not (LOGEMENTS and a in (1253, 1744)):
        mur([(a, Y_A), (a, Y_CN)], EP_REFEND if a in NOYAUX else EP_CLOISON, a in NOYAUX)
noms_nord = ["Studio", "Studio", "Studio", "Studio", "Studio PMR", "Office"]
for (a, b), nom in zip(zip(CLOISONS_NORD, CLOISONS_NORD[1:]), noms_nord):
    if nom != "Office":
        fenetre([(X_1, Y_A), (2486, Y_A)], ((a + b) / 2 - X_1) / PX - 0.6)
    if nom == "Office":
        porte(COULOIR_N, (2234 - 1004) / PX + 0.15, ep=EP_REFEND, cote=1)
        salles.append((nom, ((a + b) / 2, (Y_A + Y_CN) / 2 + 60), None))
        continue
    if LOGEMENTS and b in (1253, 1744):
        continue
    if LOGEMENTS and a in (1253, 1744):
        a0 = CLOISONS_NORD[CLOISONS_NORD.index(a) - 1]
        pt, sde = grand_studio(a0, a, b, Y_CN, Y_A, COULOIR_N, 1)
        unite("Grand studio", pt, sde)
        continue
    larg = 0.90 if "PMR" in nom else 0.83
    xn = a if b in NOYAUX else b
    d0 = (xn - 1004) / PX + (PORTE_DEPUIS_CLOISON if xn == a else -PORTE_DEPUIS_CLOISON - larg)
    porte(COULOIR_N, d0, larg=larg, ep=EP_REFEND, cote=1)
    O, U, V, W, D, _, _ = repere_baie(a, b, Y_CN, Y_A)
    unite(nom, ((a + b) / 2, (Y_A + Y_CN) / 2),
          amenager(O, U, V, W, D, pmr="PMR" in nom, gaine=(b if b in NOYAUX else a) in (1253, 1744)))
# fenêtres du couloir (façade nord, partie est)
for a, b in zip(CLOISONS_SUD[7:], CLOISONS_SUD[8:]):
    fenetre([(2640, Y_CN), (5695, Y_CN)], ((a + b) / 2 - 2640) / PX - 0.6, larg=0.80)
salles.append(("Couloir", (3600, (Y_CN + Y_CS) / 2), None))

# ------------------------------------------------------------------ escaliers
tour_escalier(2613, 1213, 2893, 1480, "est")                         # escalier central nord
mur([(2493, 1213), (2613, 1213)], EP_REFEND, True)
mur([(2493, 1480), (2493, Y_CN)], EP_REFEND, True)
mur([(2640, 1480), (2640, Y_CN)], EP_REFEND, True)
mur([(2486, Y_CN), (2640, Y_CN)], EP_REFEND, True)
porte([(2486, Y_CN), (2640, Y_CN)], 0.25, larg=1.40, ep=EP_REFEND, cote=1)           # porte du palier
salles.append(("Escalier", (2700, 1346), None))

tour_escalier(695, 2127, 877, 2409, "ouest")                         # escalier sud-ouest
mur([(X_DEG, Y_CS), (X_DEG, 2127)], EP_REFEND, True)
mur([(1004, Y_S), (1004, 2127)], EP_REFEND, True)
mur([(877, 2127), (1004, 2127)], EP_CLOISON)
porte([(877, 2127), (1004, 2127)], 0.20, larg=1.20, cote=-1)
salles.append(("Escalier", (790, 2268), None))
salles.append(("Dégagement escalier sud-ouest", (940, 1980), None))

# ------------------------------------------------------------------ jonction et aile est
mur([(5690, Y_CS), (5705, Y_CS)], EP_REFEND, True)
mur([(5705, 1945), (5795, 1945), (5795, 2250), (5705, 2250), (5705, 1945)], EP_CLOISON)   # gaines
mur([(5690, Y_S), (5705, Y_S), (5705, 2633)], EP_REFEND, True)
mur([(5608, 2267), (5608, 2633), (5933, 2633)], EP_REFEND, True)                     # V.O. + ascenseur
mur([(5608, 2267), (5800, 2267)], EP_REFEND, True)
mur([(5608, 2517), (5800, 2517)], EP_CLOISON)
mur([(5800, 2267), (5800, 2633)], EP_REFEND, True)

tour_escalier(5933, 2383, 6075, 2633, "est")                                          # escalier sud-est
mur([(5933, 2250), (5933, 2383)], EP_REFEND, True)
salles.append(("Escalier", (6010, 2508), None))
mur([(5800, 2250), (5933, 2250)], EP_CLOISON)
porte([(5800, 2250), (5933, 2250)], 0.10, larg=1.40, cote=-1)

# aile est (murs biais)
N1, N2 = (5695, Y_CN), (7250, 1462)          # façade nord de l'aile
R1, R2 = (5947, 1766), (6790, 1650)          # mur nord des chambres de l'aile
S = [(5947, 2234), (6300, 2162), (6553, 2132), (6895, 2134)]   # façade sud de l'aile
mur([N1, N2], EP_FACADE, True)
mur([R1, R2], EP_REFEND, True)
mur([(5942, 1766), (5947, 2234)], EP_REFEND, True)
mur(S, EP_FACADE, True)
P1, P2 = [(6232, 1729), (6300, 2162)], [(6500, 1692), (6553, 2132)]
mur(P1, EP_REFEND, True)
if not LOGEMENTS:
    mur(P2, EP_CLOISON)                      # R+2 / R+3 : cloison déposée, grand studio
mur([(6790, 1650), (6800, 2134)], EP_REFEND, True)
porte([R1, R2], 0.25, ep=EP_REFEND, cote=-1)
porte([R1, R2], 3.95, ep=EP_REFEND, cote=-1)
if not LOGEMENTS:
    porte([R1, R2], 7.45, ep=EP_REFEND, cote=-1)
fenetre(S[:2], 1.5)
fenetre(S[1:3], 1.0)
fenetre(S[2:4], 1.0)
def repere_biais(gauche, droite, y_couloir_g, prof):
    """Repère d'une chambre de l'aile (murs biais) : origine sur le mur de couloir, contre la cloison gauche."""
    (gx0, gy0), (gx1, gy1) = gauche
    ux, uy = R2[0] - R1[0], R2[1] - R1[1]
    n = math.hypot(ux, uy)
    U = (ux / n * PX, uy / n * PX)
    V = (-U[1], U[0]) if (-U[1]) * 0 + U[0] > 0 else (U[1], -U[0])
    V = (abs(V[0]) * (1 if V[0] >= 0 else -1), abs(V[1]))          # vers la façade sud
    t = (y_couloir_g - gy0) / (gy1 - gy0)
    O = (gx0 + (gx1 - gx0) * t + U[0] * 0.12, y_couloir_g + 0.12 * PX)
    W = (droite - O[0]) / PX - 0.15
    return O, U, V, W, prof


for (g, xd, yg, prof, lit, nom) in [([(5942, 1766), (5947, 2234)], 6250, 1770, 5.3, 1.40, "Chambre couple"),
                                     ([(6232, 1729), (6300, 2162)], 6510, 1735, 5.0, 0.90, "Chambre"),
                                     ([(6500, 1692), (6553, 2132)], 6785, 1700, 5.0, 0.90, "Chambre")]:
    O, U, V, W, D = repere_biais(g, xd, yg, prof)
    if LOGEMENTS and nom == "Chambre" and g[0][0] == 6500:
        continue
    sde = amenager(O, U, V, W, D, lit=lit, gaine=False)
    if nom == "Chambre couple":
        unite("Logement couple", (6090, 2000), sde)
    elif LOGEMENTS:
        unite("Grand studio", (6500, 1950), sde)
    else:
        unite("Studio", (6400, 1950) if g[0][0] == 6232 else (6660, 1920), sde)
# bloc est : 2 chambres de part et d'autre d'un refend
E = [(6805, 1505), (7250, 1462), (7333, 1929), (6790, 1960)]
mur([E[1], E[2], E[3]], EP_FACADE, True)
mur([(6790, 1650), E[0]], EP_REFEND, True)
mur([(6790, 1960), (6895, 1955), (6895, 2134)], EP_CLOISON)
if not LOGEMENTS:
    mur([(6798, 1750), (7300, 1696)], EP_REFEND, True)
porte([(6790, 1650), E[0]], 0.30, ep=EP_REFEND, cote=-1)
if not LOGEMENTS:
    porte([(6798, 1750), (6790, 1960)], 0.60, ep=EP_REFEND, cote=1)
fenetre([E[1], E[2]], 1.0)
fenetre([E[1], E[2]], 3.5)
s1 = amenager((6812, 1742), (0.0, -PX), (PX, -0.09 * PX), (1742 - 1515) / PX - 0.15, (7240 - 6812) / PX - 0.3, gaine=False, decal=1.30)
if LOGEMENTS:
    unite("Grand studio", (7050, 1730), s1)
else:
    s2 = amenager((6806, 1762), (0.0, PX), (PX, -0.06 * PX), (1955 - 1762) / PX - 0.12, (7300 - 6806) / PX - 0.4, gaine=False, decal=1.30)
    unite("Studio", (7050, 1600), s1)
    unite("Studio", (7050, 1840), s2)
salles.append(("Local", (6845, 2050), None))

# ------------------------------------------------------------------ assemblage
def murs_polygones():
    for b in GAINES_NOYAUX:                       # la gaine (vide) traverse le refend ; le mur du couloir reste
        nom = b[1]
        cote_couloir = Y_CS if nom.startswith("Gaine S") else Y_CN
        sgn = 1 if nom.startswith("Gaine S") else -1
        ya = cote_couloir + sgn * (EP_REFEND / 2 + 0.01) * PX
        yb = cote_couloir + sgn * 3 * PX
        baies.append(forme_boite(b).buffer(-0.02).intersection(box(*m(b[2] - 50, max(ya, yb)), *m(b[4] + 50, min(ya, yb)))))
    geo = []
    for l, ep, _ in murs:
        geo.append(l.buffer(ep / 2, cap_style=2, join_style=2, mitre_limit=3))
    for l, ep in legers:
        geo.append(l.buffer(ep / 2, cap_style=2, join_style=2, mitre_limit=3))
    g = unary_union(geo).buffer(0.005).buffer(-0.005)
    return g.difference(unary_union(baies))


def ecrire(etage=2):
    # numérotation d'étude continue, d'ouest en est
    n = etage * 100 + 1
    for i, (nom, numero, pt) in enumerate(unites):
        unites[i] = (nom, str(n), pt)
        n += 1
    doc = ezdxf.new("R2013", setup=True)
    doc.header["$INSUNITS"] = 6
    for nom, col in [("A-MURS", 7), ("A-MURS-HACHURES", 8), ("A-PORTES", 4), ("A-FENETRES", 5),
                     ("A-ESCALIERS", 7), ("A-SALLES-TEXTE", 7), ("A-SALLES-SURFACES", 9), ("A-CARTOUCHE", 7),
                     ("A-GAINES", 1), ("A-ASCENSEURS", 3), ("A-EQUIPEMENTS", 8), ("A-LOGEMENTS", 6)]:
        doc.layers.add(nom, color=col)
    msp = doc.modelspace()
    W = murs_polygones()
    polys = list(W.geoms) if isinstance(W, MultiPolygon) else [W]
    porteurs = unary_union([l.buffer(ep / 2 + 0.01, cap_style=2) for l, ep, p in murs if p])
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            msp.add_lwpolyline(list(ring.coords)[:-1], close=True, dxfattribs={"layer": "A-MURS"})
        if p.intersection(porteurs).area > 0.5 * p.area:
            h = msp.add_hatch(color=8, dxfattribs={"layer": "A-MURS-HACHURES"})
            h.paths.add_polyline_path(list(p.exterior.coords)[:-1], is_closed=True, flags=1)
            for r in p.interiors:
                h.paths.add_polyline_path(list(r.coords)[:-1], is_closed=True, flags=0)
    for h, autre, n, larg in portes:
        bout = (h[0] + n[0] * larg, h[1] + n[1] * larg)
        msp.add_line(h, bout, dxfattribs={"layer": "A-PORTES"})
        a0 = math.degrees(math.atan2(autre[1] - h[1], autre[0] - h[0]))
        a1 = math.degrees(math.atan2(n[1], n[0]))
        d = (a1 - a0) % 360
        if d > 180:
            a0, a1 = a1, a0
        msp.add_arc(h, larg, a0, a1, dxfattribs={"layer": "A-PORTES"})
    for s, e, n, ep in fenetres:
        for k in (-ep / 2, -0.03, 0.03, ep / 2):
            msp.add_line((s[0] + n[0] * k, s[1] + n[1] * k), (e[0] + n[0] * k, e[1] + n[1] * k), dxfattribs={"layer": "A-FENETRES"})
    for l in escaliers:
        msp.add_line(*l.coords, dxfattribs={"layer": "A-ESCALIERS"})
    for pts in equip:
        msp.add_lwpolyline([m(*p) for p in pts], dxfattribs={"layer": "A-EQUIPEMENTS"})
    # gaines et ascenseurs : un contour fermé chacun, cliquable sur le site
    for bt in boites:
        calque, nom, x0, y0, x1, y1, fia = bt
        a, b = m(x0, y1), m(x1, y0)
        rect = list(forme_boite(bt).exterior.coords)[:-1] if nom in GAINE_POLY else [a, (b[0], a[1]), b, (a[0], b[1])]
        msp.add_lwpolyline(rect, close=True, dxfattribs={"layer": calque})
        if calque == "A-GAINES":
            h = msp.add_hatch(color=1, dxfattribs={"layer": calque})
            h.set_pattern_fill("ANSI31", scale=0.25)
            h.paths.add_polyline_path(rect, is_closed=True)
        else:
            msp.add_line(rect[0], rect[2], dxfattribs={"layer": calque})
            msp.add_line(rect[1], rect[3], dxfattribs={"layer": calque})
        t = msp.add_text(nom.replace("Gaine ", "").replace("Ascenseur", "Asc.").replace("Vide-ordures", "V.O."),
                         height=0.16, dxfattribs={"layer": calque})
        c0 = forme_boite(bt).centroid
        t.set_placement((c0.x, c0.y), align=TextEntityAlignment.MIDDLE_CENTER)
    # salles : surface calculée dans le vide entre les murs (baies refermées)
    plein = unary_union([l.buffer(ep / 2, cap_style=2, join_style=2) for l, ep, _ in murs]
                        + [forme_boite(bt) for bt in boites])
    xs, ys = zip(*[c for l, _, _ in murs for c in l.coords])
    cadre = box(min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2)
    vide = cadre.difference(plein.buffer(0.45, join_style=2))
    cel = list(vide.geoms) if isinstance(vide, MultiPolygon) else [vide]
    total = 0
    # chambres et logements : UNE zone par unité (contour intérieur complet, salle d'eau comprise, gaines exclues)
    surfaces = {}
    for iu, (nom, numero, (px, py)) in enumerate(unites):
        pt = Point(m(px, py))
        c = next((c for c in cel if c.contains(pt)), None)
        if c is None:
            print("  unité sans contour :", nom, numero)
            continue
        env = c.buffer(0.45, join_style=2).difference(plein)
        if isinstance(env, MultiPolygon):
            env = max(env.geoms, key=lambda q: q.area)
        env = env.simplify(0.02)
        msp.add_lwpolyline(list(env.exterior.coords)[:-1], close=True, dxfattribs={"layer": "A-LOGEMENTS"})
        texte = f"{nom} {numero}"
        sde = Polygon([m(*p) for p in SDE[iu]]).buffer(0).intersection(env).area if iu in SDE else 0.0
        contre_gaine = iu in SDE and any(Polygon([m(*p) for p in SDE[iu]]).distance(forme_boite(bt)) < 0.2
                                          for bt in GAINES_NOYAUX)
        surfaces[texte] = {"type": nom, "total": round(env.area, 1), "sde": round(sde, 1), "piece": round(env.area - sde, 1),
                           "gaine": contre_gaine}
        q = env.representative_point() if not env.contains(pt) else pt
        t = msp.add_text(texte, height=0.26 if len(texte) > 12 else 0.30, dxfattribs={"layer": "A-LOGEMENTS"})
        t.set_placement((q.x, q.y + 0.12), align=TextEntityAlignment.MIDDLE_CENTER)
        sfc = msp.add_text(f"{env.area:.1f} m²".replace(".", ","), height=0.2, dxfattribs={"layer": "A-SALLES-SURFACES"})
        sfc.set_placement((q.x, q.y - 0.25), align=TextEntityAlignment.MIDDLE_CENTER)
        total += 1
    for nom, (px, py), numero in salles:
        pt = Point(m(px, py))
        c = next((c for c in cel if c.contains(pt)), None)
        aire = c.buffer(0.45, join_style=2).difference(plein).area if c is not None else None
        t = msp.add_text(nom, height=0.30 if len(nom) < 14 else 0.24, dxfattribs={"layer": "A-SALLES-TEXTE", "style": "Standard"})
        t.set_placement((pt.x, pt.y + 0.12), align=TextEntityAlignment.MIDDLE_CENTER)
        if aire and aire < 600:
            s = msp.add_text(f"{aire:.1f} m²".replace(".", ","), height=0.2, dxfattribs={"layer": "A-SALLES-SURFACES"})
            s.set_placement((pt.x, pt.y - 0.25), align=TextEntityAlignment.MIDDLE_CENTER)
    for i, t in enumerate(["ENSEMBLE D'ACCUEIL POUR ÉTUDIANTS — FOYER", (f"R+{etage} — PROJET : grands studios, deux chambres réunies autour du bloc des descentes (refend démoli, à valider BET)" if LOGEMENTS
                            else f"R+{etage} — PROJET : petits studios, structure existante conservée"),
                           "Échelle 1/100 — unités : mètres",
                           "Redessiné d'après plan DOE Ex10a (1990) — 26/11/2026",
                           f"{total} logements"]):
        msp.add_text(t, height=0.4, dxfattribs={"layer": "A-CARTOUCHE"}).set_placement((0, -2 - i * 0.6))
    import json
    (RACINE / "plans" / "cad" / f"r{etage}-surfaces.json").write_text(json.dumps(surfaces, ensure_ascii=False, indent=1))
    out = RACINE / "plans" / "cad" / f"r{etage}.dxf"
    doc.saveas(out)
    print(f"{out.relative_to(RACINE)} : {len(polys)} murs, {len(portes)} portes, {len(fenetres)} fenêtres, "
          f"{len(salles)} salles dont {total} chambres")
    print("À vérifier :", *A_VERIFIER, sep="\n - ")


if __name__ == "__main__":
    ecrire(ETAGE)
