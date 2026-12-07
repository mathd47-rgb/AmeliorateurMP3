# Améliorateur MP3

Application Windows 10/11 pour **améliorer** des morceaux (son plus large et plus vivant grâce à
l'IA) et les **retravailler** dans un petit studio : couper, assembler, ajouter des sons ou sa voix,
autotune, remastering, export dans 27 formats. Tout fonctionne en local, sur le PC : aucun compte,
aucun envoi de vos fichiers.

*English summary [below](#english).*

![Onglet Améliorer : l'IA sépare les instruments, chacun devient une bulle à placer dans l'espace](docs/captures/1_ameliorer.png)

| 🎛 Studio : montage, voix, effets, mastering | 🥁 Composer : batterie, basse, mélodie, synthés |
|---|---|
| ![Onglet Studio](docs/captures/2_studio.png) | ![Onglet Composer](docs/captures/3_composer.png) |

**[⬇ Télécharger la dernière version](../../releases/latest)** · gratuit · open source · tout se passe sur votre PC

## ⬇ Télécharger

Page **[Releases](../../releases/latest)**, au choix :

| Vous avez… | Téléchargez | Taille |
|---|---|---|
| Internet pendant l'installation (le plus simple) | **`Installer_AmeliorateurMP3.exe`**, puis double-clic | 360 Ko (+ 1,5 à 4 Go téléchargés selon la carte) |
| besoin d'installer **sans Internet** (ou sur plusieurs PC) | **`AmeliorateurMP3_HorsLigne.zip`** → clic droit › *Extraire tout* → **`Installer.exe`** | 1,4 Go |
| … et une carte **NVIDIA** | en plus, les deux parties `AmeliorateurMP3_Pack_NVIDIA.zip.001` et `.002` | 3,2 Go |
| … et une **AMD Radeon RX 7000 / 9000** | en plus, `AmeliorateurMP3_Pack_AMD.zip.001` et `.002` | 2 Go |
| … et une **Intel Arc** | en plus, `AmeliorateurMP3_Pack_Intel.zip` | 1,7 Go |

Les packs se mettent dans **Téléchargements** ou à côté du dossier extrait : `Installer.exe` les trouve,
les réassemble et les installe tout seul. Sans pack, l'édition hors ligne utilise DirectML (toute carte
DirectX 12) ou le processeur. Empreintes de vérification : `SHA256SUMS.txt`.

Configuration : Windows 10/11 64 bits, 8 Go de mémoire (16 conseillés), ~12 Go d'espace disque.

## Installer

Double-cliquez sur l'installateur : tout s'installe (5 à 15 min) — Python 3.12, FFmpeg, runtime Visual C++,
bibliothèques, les deux modèles d'IA et le **moteur d'IA adapté à la carte graphique** — puis l'application
s'ouvre. Aucun droit administrateur n'est nécessaire (sauf, éventuellement, pour le runtime Visual C++).

| Matériel | Moteur d'IA |
|---|---|
| NVIDIA GeForce / RTX (GTX 16xx et plus récentes) | CUDA 12.8 |
| AMD Radeon RX 7000 / 9000, Radeon PRO W7000 | ROCm 7.2 (AMD) |
| Intel Arc, Core Ultra | XPU (Intel) |
| Toute autre carte DirectX 12 (Radeon intégrées, Iris Xe…) | DirectML |
| Sinon | processeur Intel ou AMD (oneDNN/MKL) |

Chaque moteur est **testé sur le PC** pendant l'installation : il n'est retenu que s'il produit **le même son
que le processeur** (écart ≥ 60 dB) **et plus vite** ; sinon l'installateur passe au suivant. Le test est fait
par tâche (séparation, restauration) et peut être relancé dans ⚙ Paramètres.

Ensuite : raccourci **« Améliorateur MP3 »** sur le Bureau et dans le menu Démarrer. Désinstallation :
Paramètres Windows › Applications installées. Relancer l'installateur = reprise ou réparation.
Programme non signé : si Windows affiche « Windows a protégé votre ordinateur », cliquez sur
*Informations complémentaires* → *Exécuter quand même*.

**Fabriquer les installateurs depuis le code** : **`Partager.bat`** → choix **1** (dossier hors ligne complet,
~8,5 Go) ou **2** (`Installer_AmeliorateurMP3.exe`, ~360 Ko) ; `outils\creer_publication.ps1` produit les
fichiers de la page Releases (découpés à moins de 2 Go ; `-CodeSeulement` si les paquets n'ont pas changé).

**Publier une nouvelle version** : augmenter `VERSION` dans `app/__init__.py` (ex. `1.1.0`), refaire les fichiers,
puis créer la version `v1.1.0` sur GitHub avec ces fichiers. Les applications déjà installées la signalent
d'elles-mêmes (au plus une fois par semaine, si Internet est disponible).

**Mises à jour** : si le PC a Internet, l'appli vérifie au plus une fois par semaine les nouvelles versions de
ses outils (bibliothèques, FFmpeg). Rien n'est installé sans accord ; le son produit est mesuré avant/après et
tout est **annulé automatiquement** s'il change. PyTorch et les modèles sont seulement signalés.

## Onglet ✨ Améliorer

1. **Glissez un MP3** dans la fenêtre (ou cliquez sur la scène). La première fois, l'IA sépare
   les instruments (~20 s à 1 min sur carte graphique, quelques minutes sur processeur) ; ensuite
   c'est instantané.
2. **▶ Lecture** (ou `Espace`), puis comparez **A · Original** / **B · Amélioré** (`Tab`) :
   les deux sont joués au même volume.
3. Choisissez une **ambiance** (Naturel, Immersif, Original) et son **intensité**.
   Pour un MP3, cochez **✨ Restauration IA** : l'IA Apollo recrée les aigus et détails perdus à la
   compression (sans effet sur WAV/FLAC). Apollo — K. Li, Y. Luo, licence CC BY-SA 4.0.
4. Sur la **scène**, chaque instrument est une bulle qui vit avec la musique : **glisser** = gauche /
   droite, **molette** = plus ou moins large, **double-clic** = recentrer.
5. **Exporter** (27 formats), ou **➜ Envoyer vers le Studio** pour le retravailler.

## Onglet 🎛 Studio

| Pour… | Faites… |
|---|---|
| Ajouter un fichier | glissez-le depuis l'explorateur, ou **📂 Importer** |
| Ajouter un son | glissez-le depuis la bibliothèque **Sons** (double-clic = écouter) |
| Vous enregistrer | **⏺ Enregistrer** (ou `R`) : la musique joue, votre voix est calée dessus |
| Déplacer un morceau | glissez-le (il s'aimante aux autres ; `Maj` = sans aimant), même vers une autre piste |
| Raccourcir | tirez son bord gauche ou droit |
| Couper en deux | placez la tête de lecture puis **✂ Couper** (ou `S`) |
| Retirer un passage | glissez dans la règle du haut pour sélectionner, puis **⌫ Retirer la plage** |
| Fondus | poignées rondes en haut du morceau sélectionné, ou clic droit › Fondus doux |
| Réunir des pistes | **🔗 Fusionner** (ou clic droit sur une piste) |
| Annuler / rétablir | `Ctrl+Z` / `Ctrl+Y` |
| Zoomer | `Ctrl` + molette, ou **－ ＋ ⤢** |

**🎤 Voix** (pour la piste sélectionnée) :
- effets **en direct** : préréglages (pop claire, rap, grande salle, doublée, radio, téléphone, robot,
  lo-fi), compression, chaleur, brillance, doubleur, écho, réverb, nettoyage du souffle ;
- **autotune** : tonalité (automatique ou choisie), gamme, intensité, style (robot ↔ naturel),
  **transposition** ±12 demi-tons sans effet « voix de souris ». `Ctrl+Z` pour revenir à l'original.

**✨ Mastering** : **Remasteriser automatiquement** analyse le morceau et propose des réglages
(chaleur, présence, clarté, punch, largeur) ; choisissez le **volume final** (streaming, podcast,
CD, club) et comparez **Avant / Après** (`Tab`) à volume égal.

## Onglet 🥁 Composer

Pour créer votre propre musique, en boucle :
- **Motifs prêts** (Drum & bass 174, Neurofunk, Halftime, Hip-hop, House, Trap) pour démarrer, **🎲 Varier**.
- **🥁 Batterie** : grille à cliquer (clic droit = accent, glisser = peindre), sons au choix ou les vôtres.
- **🎸 Basse / 🎹 Mélodie** : piano-roll ; avec « notes justes seulement », impossible de jouer faux.
- **Synthés** : Reese et Growl (sons neuro / drum & bass), Sub, 808, Pluck, Nappe, Lead ; curseurs Filtre,
  Résonance, Grain, Wobble (synchronisé au tempo), Glisse, Réverb.
- Tempo, mesures (1, 2, 4), swing, tonalité et gamme ; `Ctrl+Z` / `Ctrl+Y`.
- **➜ Envoyer au Studio** : batterie, basse et mélodie en pistes séparées, prêtes pour la voix et le mastering.

## Exporter

Une seule fenêtre, trois familles :
- **Standards** : MP3 (320, V0, 192), AAC/M4A, OGG, Opus, WMA ;
- **Sans perte** : WAV 16/24/32 bits, FLAC, ALAC, AIFF, WavPack, TTA ;
- **Atypiques** : Dolby AC-3 / E-AC-3, DTS, MP2, AU, CAF, Wave64, WAV 8 bits rétro,
  téléphone, AMR (mémo vocal), Speex, RealAudio 1.0.

Titre, artiste et pochette sont conservés quand le format le permet ; la taille est estimée avant.

## Qualité Hi-Fi et normes

Chaque export est vérifié sur le fichier réellement écrit, et un **rapport qualité** s'affiche :
crête réelle ≤ −1 dBTP (ITU-R BS.1770-5, EBU R128 ; plus bas pour MP3/AAC), volume cible ±1 LUFS
(Spotify/YouTube −14, Apple Music −16, AES −18, radio/TV −23), plage dynamique (EBU Tech 3342), pas de
saturation ni de composante continue, dither en 16 bits, rééchantillonnage SoX. Formats **Hi-Res**
(FLAC/WAV 24 bits, 96 et 192 kHz, définition de la Japan Audio Society). Lecture **bit-perfect** possible
(⚙ Paramètres › Pilote audio). Détails et limites : [ANALYSE_ET_PLAN.md](ANALYSE_ET_PLAN.md).

Le limiteur final est un limiteur « true-peak » **à anticipation** (pas d'écrêtage, distorsion ≈ −83 dB).
Un fichier source **Hi-Res** (88,2 à 192 kHz) exporté en Hi-Res garde tout son contenu au-dessus de 20 kHz.

## Thèmes

⚙ Paramètres › **Thème** : Nuit, Clair, Néon, Studio analogique, Océan, Contraste élevé (lisibilité vérifiée
selon la norme WCAG). Appliqué après le redémarrage proposé.

## Projets

Menu **🗂 Projet** : enregistrer (`Ctrl+S`), ouvrir (`Ctrl+O`), nouveau. Le fichier `.amp` contient le
Studio et le Composer, audio sans perte. Sauvegarde automatique toutes les 2 minutes et restauration
proposée après une fermeture anormale.

## ❓ Aide

Bouton **❓ Aide** en haut à droite, ou touche **F1** (ouvre directement le sujet de l'onglet affiché) :
30 fiches pas à pas, avec une recherche (« couper », « micro », « autotune », « format »…).

## S'adapte à votre écran

- **Écran normal** : scène et réglages côte à côte.
- **Écran ultra-large** : panneaux plus larges, plus de place pour la ligne de temps.
- **Écran vertical ou fenêtre étroite** : les réglages passent sous la scène (sur deux colonnes),
  la barre d'outils du Studio passe sur deux lignes en icônes, et les Sons deviennent un onglet.
- Si la fenêtre est trop basse, la page défile : rien n'est jamais écrasé.

## ⚙ Paramètres

- **Calcul de l'IA** : Automatique (recommandé), une carte graphique précise, ou processeur ;
  **🧪 Tester les cartes graphiques** affiche le verdict par tâche (✔ retenue, ≈ plus lente, ✘ son différent).
- **Mises à jour** : recherche au démarrage (oui/non), **⬆ Rechercher maintenant**.
- **Animations** : Automatique (se réduisent seules sur un PC modeste), complètes, réduites, désactivées.
- **Sortie audio** : choisir un casque ou des enceintes précis.

## Tester

**`Tester.bat`** lance 136 contrôles (fonctionnalités, interface, stabilité, efficacité) et ouvre
un rapport. Le plan de test complet, y compris les vérifications à l'écoute et sur d'autres PC,
est dans **[PLAN_DE_TEST.md](PLAN_DE_TEST.md)**.

## Architecture

```
installer.ps1                   installation (hors ligne si paquets fournis) : Python, FFmpeg, VC++, moteur d'IA testé, modèles
Partager.bat → outils/creer_hors_ligne.ps1     édition hors ligne (preparer_paquets.ps1 + lanceur/Installer.cs)
             → outils/creer_installateur.ps1   édition en ligne Installer_AmeliorateurMP3.exe (IExpress)
Lancer.bat · Tester.bat · Desinstaller.bat
app/
  ia.py              passerelles IA : NVIDIA CUDA, AMD ROCm, Intel XPU, DirectML, processeur ; choix par tâche
  ia_qualif.py       test d'une carte (processus séparé) : même son que le processeur et plus rapide ?
  verif.py           empreinte du son produit (FFmpeg, LUFS, limiteur, Demucs, Apollo) avant/après mise à jour
  mises_a_jour.py    recherche des mises à jour, assistant d'application avec retour arrière automatique
  restore/           restauration IA des MP3 (Apollo, CC BY-SA 4.0) : chargement sûr, traitement par tranches
  main.py            fenêtre, onglets, adaptation des animations
  separation.py      décodage (FFmpeg) + séparation IA (Demucs htdemucs_6s), cache, repli CPU
  engine.py          spatialisation par instrument + limiteur de crêtes transparent
  player.py          lecture temps réel, A/B sans clic
  exporter.py        rendu Améliorer · formats.py : 27 formats · export_dialog.py : fenêtre d'export
  hardware.py        détection GPU/CPU, réglages · settings_dialog.py : ⚙ Paramètres
  widgets.py         scène, spectre, forme d'onde, cartes (animés, mis en cache)
  studio/
    model.py         pistes, morceaux, édition non destructive, annuler/rétablir
    engine.py        mixage temps réel, enregistrement micro, fusion
    voice.py         autotune (YIN + PSOLA), effets de voix
    mastering.py     chaîne de mastering + réglage automatique
    sounds.py        24 sons générés par synthèse
    timeline.py      ligne de temps · panel.py : onglet Studio
tests/run_tests.py   programme de test
```

## Limites connues

- La séparation IA n'est pas parfaite : légers artefacts possibles si l'on écarte fortement un
  instrument d'un MP3 très compressé.
- Sur processeur seul, la séparation prend quelques minutes par morceau (le Studio, la voix et le
  mastering restent fluides).
- Les moteurs AMD ROCm et Intel XPU n'ont pas pu être essayés sur une carte officiellement prise en charge
  (pas de matériel) ; le test à l'installation les écarte sans risque s'ils ne conviennent pas.
- L'autotune est conçu pour une voix seule (pas pour un morceau complet).
- Le traitement interne est à 44,1 kHz : les exports Hi-Res sont suréchantillonnés (voir ANALYSE_ET_PLAN.md).

## Licence

Code sous **GPL-3.0** ([LICENSE](LICENSE)) : libre d'utiliser, d'étudier, de modifier et de redistribuer, à
condition que les versions modifiées restent sous la même licence. Fichier adapté d'Apollo : CC BY-SA 4.0.
Composants tiers (FFmpeg, PyTorch, Demucs, Apollo, Qt…) : [LICENCES_TIERS.md](LICENCES_TIERS.md).

---

## English

**Améliorateur MP3** ("MP3 Enhancer") is a free Windows 10/11 desktop app, *in French*, that runs entirely
on your PC:

- **Enhance**: AI separates a song into 6 stems (Demucs htdemucs_6s) and places each instrument in a wider,
  livelier stereo image; optional **AI restoration** of MP3 compression losses (Apollo).
- **Studio**: cut, arrange, record your voice, live vocal effects, autotune, one-click mastering.
- **Composer**: drum grid, bass and melody piano-roll, drum & bass / neurofunk synths.
- **Export** to 27 formats, each file checked against loudness and true-peak standards (ITU-R BS.1770, EBU R128).

**GPU support**, tested on the user's own PC at install time: NVIDIA (CUDA), AMD Radeon RX 7000/9000 (ROCm),
Intel Arc (XPU), any DirectX 12 GPU (DirectML), or CPU. A GPU is only used if it produces **the same sound as
the CPU** (≥ 60 dB SNR) **and** is faster.

**Download** from [Releases](../../releases/latest): `Installer_AmeliorateurMP3.exe` (online, 360 KB) or the
offline edition `AmeliorateurMP3_HorsLigne.zip` (+ the optional pack for your GPU brand; `Installer.exe`
reassembles it automatically). The installer is not code-signed: on "Windows protected your PC", click
*More info* → *Run anyway*.

Licence: GPL-3.0; Apollo-derived file CC BY-SA 4.0; third-party components: [LICENCES_TIERS.md](LICENCES_TIERS.md).