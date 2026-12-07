# Plan de test et de vérification — Améliorateur MP3

Deux volets complémentaires :

1. **Tests automatiques** (`Tester.bat`) : 126 contrôles, ~2 min, rapport `rapport_tests.html`.
   Ils vérifient ce qu'une machine sait mesurer : justesse du son, stabilité, vitesse.
2. **Vérifications manuelles** (ci-dessous) : ce qu'il faut écouter et voir de ses yeux,
   en particulier **sur d'autres PC avant de partager l'application**.

---

## 1. Tests automatiques — `Tester.bat`

Double-clic → test rapide. Taper `C` → endurance longue (3 min). Glisser un MP3 sur
`Tester.bat` → test avec un vrai morceau. Ne pas toucher à la fenêtre pendant le test.

| # | Famille | Contrôles | Critère de réussite |
|---|---|---|---|
| 1 | Environnement | FFmpeg, carte graphique, sortie audio | présents (GPU facultatif) |
| 2 | Traitement du son | décodage, séparation en 6 instruments, somme des pistes = original, cache, préréglage Neutre, élargissement stéréo, compatibilité mono, basse centrée, volume A/B, crêtes, lecture = export, intensité, export MP3/FLAC et tags, fichier corrompu | écart somme < −90 dB ; A/B < 0,6 dB ; crêtes ≤ −1 dBFS ; perte mono < 1,5 dB |
| 3 | Interface (Améliorer) | fenêtre, chargement, lecture temps réel, bouton Lecture/Pause + Espace, A/B + Tab, ambiances, intensité, glisser/molette/double-clic sur les bulles, navigation, réglages avancés, export | vitesse de lecture ×0,9–1,1 ; chaque action a l'effet attendu |
| 3b | Studio : édition | envoi depuis Améliorer, 24 sons, ajout sur la ligne de temps, couper/raccourcir/déplacer/fondus, 20 annulations exactes, retirer une plage, fusion de pistes, clavier et souris dans la ligne de temps, lecture du Studio | contenu audio exact après chaque édition ; annuler revient à l'état précédent à l'identique |
| 3c | Voix | autotune sur une voix fausse, transposition, détection de tonalité, 9 préréglages d'effets, autotune depuis l'interface + annulation | écart aux notes < 10 centièmes ; transposition ±0,02 ; pas de saturation |
| 3d | Mastering | réglages automatiques, 4 volumes cibles, avant/après à volume égal, export du Studio | volume cible ±1 LUFS ; crêtes ≤ −1 dBFS ; avant/après < 0,6 dB |
| 3e | Formats | les 27 formats s'encodent et se relisent, sans perte vérifié bit à bit, fenêtre d'export | durée ±0,4 s ; 24 bits < −130 dB d'écart |
| 3f | Matériel & partage | détection GPU/CPU, repli processeur, adaptation des animations, Paramètres, installateur | GPU utilisé s'il existe ; PC lent → animations réduites |
| 3h | Composer | justesse des synthés, coups au pas près, swing, tempo, crénelage, boucle sans coupure, 42 combinaisons style×synthé, mesures/tonalité/gamme ; lecture en boucle, grille, piano-roll, son modifié en direct, envoi au Studio, export | justesse < 20 centièmes ; 0 échantillon d'écart ; crêtes ≤ −1 dBFS |
| 3i | Corrections tour 1 | saturation sans mastering, dither, import 48 kHz, séparation maximale, export 48 kHz, projet enregistré/rouvert, sauvegarde auto et restauration, titre « • », garde-fou mémoire, sécurité PyTorch, accueil | chaque défaut mesuré corrigé |
| 3j | Corrections tour 2 | traitement par lot, morceau complet, MIDI, grille de tempo, tempo/hauteur, sauvegarde incrémentale | — |
| 3k | Hi-Fi et normes | crête réelle BS.1770-5, conformité après encodage (30 formats), cibles LUFS, LRA, composante continue, Hi-Res 96/192 kHz, rapport qualité | ≤ plafond dBTP ; ±1 LUFS ; Hi-Res 24 bits ≥ 96 kHz |
| 3l | Optimisation matérielle | profil du poste, WASAPI, bit-perfect, mixage parallèle (identique, plus rapide), Composer parallèle, réglage de l'IA | WASAPI si présent ; résultat identique bit à bit |
| 3g | Écran & aide | fenêtre normale, ultra-large, portrait, étroite, petit portable ; taille de départ ; aide (F1, recherche) | tout élément visible, entier, sans chevauchement ; fenêtre dans l'écran |
| 4 | Stabilité | endurance avec actions au hasard (Améliorer et Studio), rafale de sauts, fichier corrompu en pleine lecture, changement de morceau, mémoire | 0 erreur, 0 coupure audio, mémoire < +80 Mo |
| 5 | Efficacité | vitesse séparation, autotune, mixage Studio, moteur, export ; marge du calcul audio ; fluidité ; démarrage | marge audio < 50 % ; animation ≥ 25 img/s ; démarrage < 5 s |

**Quand le relancer :** après chaque modification du code, et sur chaque nouveau PC
après l'installation (il valide alors le matériel de ce PC).

---

## 2. Vérifications manuelles (à faire à l'écoute)

À faire avec un casque **et** des haut-parleurs, sur 3 morceaux de styles différents
(ex. ballade, électro, rock) dont un MP3 de mauvaise qualité (128 kbps).

### Onglet Améliorer
- [ ] « Naturel » : le son est plus large **sans** sonner faux ; la voix reste au centre.
- [ ] « Immersif » : effet nettement plus large ; noter tout artefact (chuintement, voix qui « bave »).
- [ ] Bascule A/B (Tab) : aucun clic ni saut de volume ; on entend seulement la différence d'espace.
- [ ] Glisser une bulle : l'instrument se déplace bien du côté choisi.
- [ ] Export MP3 : ouvrir le fichier dans un autre lecteur (VLC, Windows) ; titre et pochette présents.

### Onglet Studio
- [ ] Glisser un MP3 depuis l'explorateur Windows sur la ligne de temps.
- [ ] Glisser 3 sons de la bibliothèque ; double-clic sur un son pour l'écouter.
- [ ] Couper (S), raccourcir par les bords, déplacer, fondus : pas de clic audible aux raccords.
- [ ] Sélectionner une plage dans la règle → « Retirer la plage » : raccord propre.
- [ ] **Micro** : ⏺ Enregistrer en écoutant la musique ; vérifier que la voix est **calée** sur le rythme.
- [ ] Voix : préréglage « Voix pop claire », puis autotune « Style robot » : effet audible et propre.
- [ ] Fusionner deux pistes : le résultat sonne exactement pareil qu'avant la fusion.
- [ ] Mastering automatique puis Avant/Après : « Après » plus clair et équilibré, pas seulement plus fort.
- [ ] Exporter en 3 formats (MP3, FLAC, un format atypique) et les relire.
- [ ] Ctrl+Z / Ctrl+Y sur toutes ces actions.

### Simplicité (faire tester par quelqu'un qui découvre l'application)
- [ ] Sans explication, la personne arrive à améliorer un morceau et l'exporter en moins de 2 min.
- [ ] Elle trouve comment ajouter un son et couper un morceau dans le Studio.
- [ ] Noter chaque hésitation : c'est là qu'il faut simplifier.

---

## 3. Vérification sur d'autres PC (avant de partager)

Fabriquer le paquet avec **`Partager.bat`** (crée `AmeliorateurMP3_partage.zip` sur le Bureau),
puis sur chaque PC : décompresser → `Installer.bat` → `Tester.bat`.

| Configuration à couvrir | Ce qui doit se passer |
|---|---|
| PC avec carte **NVIDIA** récente (RTX) | Installation « version GPU » ; séparation en < 1 min |
| PC avec carte **NVIDIA ancienne** (GTX 10xx) ou pilote ancien | Fonctionne ; si le pilote est trop vieux, bascule automatique sur processeur |
| PC **sans NVIDIA** (AMD / Intel) | Installation « version processeur » (~200 Mo) ; séparation en quelques minutes, message d'attente affiché |
| **Portable modeste** (4 cœurs, 8 Go) | Animations réduites automatiquement ; pas de coupure audio |
| Écran **100 %** et écran **150–200 %** | Textes lisibles, rien de coupé |
| **Windows 10** et **Windows 11** | Installation et lancement OK |
| Compte **sans droits administrateur** | Installation OK (tout s'installe dans le profil de l'utilisateur) |
| **Sans micro** | Message clair en cliquant sur Enregistrer, rien ne plante |
| **Casque Bluetooth / USB** | Choisir la sortie dans ⚙ Paramètres ; pas de coupure |
| **Hors connexion** après installation | Tout fonctionne (le modèle d'IA est téléchargé pendant l'installation) |

Pour chaque PC, conserver `rapport_tests.html` (et `journal.txt` en cas de problème).

---

## 4. Critères pour déclarer une version « prête à partager »

1. `Tester.bat` : **0 échec** sur ce PC et sur au moins un PC sans carte NVIDIA.
2. Les vérifications manuelles de la section 2 sont cochées.
3. Le test de simplicité est passé par au moins une personne extérieure.
4. Aucune erreur dans `journal.txt` après une heure d'utilisation normale.
