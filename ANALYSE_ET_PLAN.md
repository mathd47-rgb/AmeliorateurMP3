# Analyse critique et plan de correction — Améliorateur MP3

Principes directeurs fixés par le propriétaire du projet : **la qualité audio passe en premier**,
l'application doit rester **intuitive et simple**, tout en laissant **la liberté** d'aller plus loin.
Chaque critique ci-dessous est classée selon ces principes, avec sa gravité et, quand c'est possible,
la mesure qui la prouve.

---

## Tour 1 — État des lieux (après l'ajout du Composer, 90 tests réussis)

### Ce qui fonctionne bien
- Chaîne Améliorer : rien ne se perd (somme des pistes = original à −153 dB), A/B à volume égal (0,00 dB),
  compatibilité mono vérifiée, crêtes ≤ −1 dBFS.
- Studio, voix, autotune (39 → 4 centièmes), mastering (cible ±0,5 LUFS), 27 formats, Composer
  (justesse ±0,2 Hz, placement à l'échantillon près).
- Adaptation au matériel (GPU/CPU, animations) et à l'écran, aide intégrée, installateur testé.

### Critiques et limites

| # | Domaine | Problème | Gravité | Preuve / constat |
|---|---|---|---|---|
| Q1 | Qualité audio | Studio avec mastering désactivé : **aucune limitation des crêtes** → saturation numérique à la lecture et à l'export | **Élevée** | crête mesurée ×2,84 (+9 dB au-dessus du maximum) |
| Q2 | Qualité audio | Exports 16 bits et moins (WAV CD, AIFF, AU, 8 bits) **sans dither** → distorsion dans les fins de fondus | Élevée | distorsion harmonique 81× le bruit de fond sur un fondu à −80 dB |
| Q3 | Qualité audio | Rééchantillonnage par défaut de FFmpeg à l'import (fichiers 48/96 kHz) et vers Opus/AMR, alors qu'un rééchantillonneur de qualité studio (SoX) est disponible | Moyenne | `libsoxr` présent mais non utilisé |
| Q4 | Qualité audio | Séparation IA en un seul passage : la qualité « maximale » (passages multiples) n'est pas proposée, même sur une carte graphique qui le permet | Moyenne | réglage `shifts=1` figé |
| Q5 | Liberté | Export uniquement en 44,1 kHz : pas de 48 kHz (standard de la vidéo) | Moyenne | — |
| F1 | Fiabilité / liberté | **Les projets (Studio, Composer, mastering) ne peuvent pas être enregistrés** ; tout est perdu à la fermeture ou en cas de plantage | **Élevée** | limite écrite dans le README |
| F2 | Fiabilité | Un morceau très long (≥ 45 min) peut **épuiser la mémoire** et faire planter l'application, sans prévenir | Élevée | 60 min ≈ 9 Go de mémoire |
| F3 | Sécurité | Une protection de PyTorch (chargement de fichiers non sûrs) était désactivée **sans nécessité** | Moyenne | le modèle se charge avec la protection active |
| F4 | Fiabilité | Le journal d'erreurs grossit sans limite | Faible | — |
| U1 | Simplicité | Aucun accueil au premier lancement : un nouvel utilisateur découvre 3 onglets sans repère | Moyenne | test de simplicité non encore passé |
| L1 | Liberté | Composer : une seule boucle répétée, pas de sections (intro, refrain, drop), pas d'export MIDI | Moyenne | — |
| L2 | Liberté | Studio : pas de grille de tempo, ni de changement de tempo/hauteur d'un morceau | Moyenne | — |
| L3 | Liberté | Améliorer : un fichier à la fois, impossible de traiter un dossier entier | Moyenne | — |
| L4 | Liberté | Pas de greffons externes (VST), pas de MIDI en entrée | Faible (hors cible) | choix de simplicité |
| P1 | Partage | Fichiers `.bat` non signés : Windows SmartScreen / antivirus peuvent avertir | Moyenne | non corrigeable sans certificat payant |
| T1 | Tests | Enregistrement micro et autres PC non testés automatiquement | Moyenne | liste manuelle dans PLAN_DE_TEST.md |

### Plan de correction — tour 1 (priorité : qualité audio, puis fiabilité, puis simplicité)

| Correction | Traite | Comment |
|---|---|---|
| Limiteur de crêtes **toujours actif** en sortie du Studio | Q1 | même avec le mastering désactivé (le mastering ne change plus que la couleur et le volume) |
| **Dither triangulaire** + rééchantillonnage **SoX** à l'export | Q2, Q3 | appliqués par FFmpeg à tous les formats (sans effet sur le flottant, indispensable en 16 et 8 bits) |
| Rééchantillonnage **SoX** à l'import | Q3 | fichiers 48/96 kHz convertis en qualité studio |
| Réglage **Qualité de la séparation** (Standard / Maximale) | Q4 | Maximale par défaut sur carte graphique ; mise en cache séparée |
| Option **48 kHz** dans la fenêtre d'export | Q5 | rééchantillonnage SoX |
| **Enregistrer / ouvrir un projet** (`.amp`) + **sauvegarde automatique** et **restauration** après plantage | F1 | Studio + Composer + mastering, audio en FLAC 24 bits dans le fichier |
| **Garde-fou mémoire** pour les longs morceaux | F2 | estimation, comparaison avec la mémoire libre, message clair |
| Protection PyTorch **réactivée** | F3 | suppression du contournement (code et installateur) |
| **Rotation** du journal | F4 | au-delà de 2 Mo |
| **Accueil** au premier lancement | U1 | 3 cartes « que voulez-vous faire ? », F1, « ne plus afficher » |

Reporté au tour 2 (analyse après corrections) : L1, L2, L3. Hors cible assumée : L4. Non corrigeable
techniquement sans coût : P1 (documenté). T1 : couvert par la liste de vérification manuelle.

### Résultat du tour 1 — vérifié par 11 nouveaux tests (100 réussis, 0 échec)

| Correction | Avant | Après |
|---|---|---|
| Q1 limiteur toujours actif | crête ×2,84 (+9 dB) | **−1,00 dBFS** |
| Q2 dither 16 bits | distorsion 81× le bruit | **2,6×** (au niveau du bruit : inaudible) |
| Q3 import 48 kHz (SoX) | convertisseur par défaut | 1000 Hz → 1000,0 Hz, résidu **−142 dB** |
| Q4 séparation maximale | indisponible | disponible, par défaut sur carte graphique, cache séparé |
| Q5 export 48 kHz | impossible | 48 000 Hz vérifié |
| F1 projets | rien n'était enregistrable | projet rouvert à l'identique (**−128 dB**), sauvegarde auto, restauration, « • » dans le titre |
| F2 longs morceaux | risque de plantage | message clair avec la mémoire nécessaire et des solutions |
| F3 sécurité | protection désactivée | protection active (code + installateur) |
| F4 journal | sans limite | remplacé au-delà de 2 Mo |
| U1 accueil | aucun | 3 choix au premier lancement |

---

## Tour 2 — Nouvelle analyse (après corrections)

### Ce que le tour 1 a révélé ou laissé
| # | Domaine | Problème | Gravité |
|---|---|---|---|
| L1 | Liberté | Composer : une boucle répétée ne fait pas un **morceau** (pas d'intro, de montée, de drop, de fin) ; pas d'**export MIDI** pour continuer dans un autre logiciel | Moyenne |
| L2 | Liberté / qualité | Studio : pas de **grille de tempo** (impossible d'aligner proprement sur les temps) ; impossible de **changer le tempo ou la hauteur** d'un morceau pour l'accorder au reste | Moyenne |
| L3 | Liberté | Améliorer : **un fichier à la fois** ; traiter un album demande de tout refaire à la main | Moyenne |
| E1 | Efficacité | La sauvegarde automatique **réencode tout l'audio** toutes les 2 minutes (11 Mo pour le projet de test), alors que l'audio ne change jamais une fois importé | Faible à moyenne |
| E2 | Fluidité | Scène animée : 16,5 ms par image dans une grande fenêtre (avertissement du test) | Faible — l'adaptation automatique réduit déjà les animations si besoin |
| R1 | Fiabilité | Deux fenêtres de l'application ouvertes en même temps partagent la même sauvegarde automatique | Faible |
| A1 | Liberté | L'état de l'onglet Améliorer (morceau, réglages) n'est pas inclus dans le projet | Faible — on peut l'envoyer au Studio, qui, lui, est enregistré |

### Plan de correction — tour 2
| Correction | Traite |
|---|---|
| **Traitement par lot** dans Améliorer : plusieurs fichiers ou un dossier, mêmes réglages, export dans le format choisi | L3 |
| **Structure automatique** dans le Composer : « Boucle répétée » ou « Morceau complet » (intro, montée, drop, pause, drop, fin) | L1 |
| **Export MIDI** de la composition (batterie, basse, mélodie) | L1 |
| **Grille de tempo** dans le Studio : tempo réglable, règle en mesures, aimant sur les temps | L2 |
| **Changer le tempo / la hauteur** d'un morceau du Studio (clic droit), en haute qualité | L2 |
| **Sauvegarde incrémentale** : l'audio déjà encodé est réutilisé, seule la structure est réécrite | E1 |
| E2 : conservé sous surveillance (l'adaptation automatique existe et est testée) ; R1, A1 : documentés | — |

Deux exigences ajoutées en cours de tour 2 : **qualité Hi-Fi selon les normes** et **optimisation
matérielle** (carte son, multicœur, carte graphique, adaptation au poste).

### Résultat du tour 2 — 119 tests réussis, 0 échec, 1 avertissement assumé

| Correction | Résultat mesuré |
|---|---|
| L3 traitement par lot | 2 fichiers exportés, le fichier corrompu signalé sans bloquer ; exports en parallèle de la séparation |
| L1 morceau complet | 6 sections (intro → fin), la basse attend le drop, fondu final, crête ≤ −1 dBTP |
| L1 export MIDI | 4 pistes, nombre de notes exact, tempo exact, relu par un lecteur indépendant |
| L2 grille de tempo | aimant sur les temps (Maj = libre), mesures affichées, tempo repris du Composer |
| L2 tempo / hauteur | ×1,5 → 2,00 s à 440 Hz exact ; +3 demi-tons → 523 Hz ; annulable |
| E1 sauvegarde incrémentale | 0,56 s → **0,03 s** (×19) |

---

## Qualité Hi-Fi — normes de référence et conformité

Sources : [Japan Audio Society — Hi-Res Audio](https://www.jas-audio.or.jp/english/hi-res-logo-en),
[ITU-R BS.1770-5](https://www.itu.int/rec/R-REC-BS.1770-5-202311-I),
[EBU R128](https://tech.ebu.ch/docs/r/r128-2014.pdf), [EBU Tech 3341](https://tech.ebu.ch/docs/tech/tech3341.pdf),
[EBU R128 s2 (streaming)](https://knowledgehub.ebu.ch/files/live/sites/tech/files/shared/r/r128s2.pdf).

| Exigence | Norme | État | Preuve (test) |
|---|---|---|---|
| Mesure du volume intégré (LUFS) | ITU-R BS.1770-5 | ✔ | cibles −14/−16/−18/−23 atteintes à ±0,2 LU |
| Mesure de la crête réelle (dBTP, ×4) | BS.1770-5 annexe 2 | ✔ | sinus fs/4 : +3,01 dB mesuré (théorie 3,01) |
| Crête réelle ≤ −1 dBTP | EBU R128 | ✔ | limiteur « true-peak » qui conserve le volume |
| Plafond plus bas pour les formats compressés | EBU R128 s2 / Tech 3344 | ✔ | mesuré **après encodage** dans les 30 formats |
| Plage dynamique LRA | EBU Tech 3342 | ✔ | bruit constant 0 LU ; alternance 10 dB → ≈ 10 LU |
| Pas de saturation, pas de composante continue | bonnes pratiques mastering | ✔ | rapport qualité |
| Dither en 16 bits, rééchantillonnage de qualité | bonnes pratiques | ✔ | distorsion d'arrondi ÷30 ; SoX 28 bits |
| Fichiers 24 bits / 96 kHz et plus (FLAC, WAV) | JAS Hi-Res Audio | ✔ | FLAC/WAV 96 kHz, FLAC 192 kHz vérifiés |
| Lecture sans modification par le système | pratique Hi-Fi « bit-perfect » | ✔ | WASAPI exclusif, 44,1 kHz, 49 ms |
| **Chaîne de traitement entièrement en haute résolution** | JAS (enregistrement ≥ 96 kHz) | ⚠ **partiel** | le traitement interne est à 44,1 kHz (fréquence du modèle d'IA) : les exports 96 kHz sont **suréchantillonnés** — fichiers conformes, contenu limité à ~22 kHz |
| Certification officielle (logo) | JAS, Dolby, etc. | ✖ hors portée | une certification concerne un produit testé en laboratoire et payante ; l'application respecte les mesures, elle n'est pas « certifiée » |

## Optimisation matérielle — mesures sur ce poste (8 cœurs, RTX 5060, 31 Go)

| Domaine | Avant | Après |
|---|---|---|
| Pilote audio | MME, latence 186 ms | **WASAPI** 93 ms (partagé) · **bit-perfect** exclusif 49 ms · repli automatique |
| Blocs audio | 4096 fixes | adaptés au profil : 2048 (puissant) / 4096 / 8192 (modeste) |
| Cœurs | 1 cœur pour le mixage | mixage Studio **×3,0** (7 fils, résultat identique bit à bit) ; Composer et lots en parallèle |
| Processeur pour l'IA | fils logiques (hyper-threading) | **cœurs physiques** (plus rapide pour les calculs lourds) |
| Carte graphique | — | algorithmes cuDNN optimisés ; repli processeur si mémoire graphique insuffisante |
| Profil du poste | — | Puissant / Standard / Modeste, détecté sans ralentir le démarrage |
| Robustesse | sortie audio « morte » si une autre appli prend la carte | **surveillance** : réouverture automatique ; un seul onglet utilise la carte |

---

## Tour 3 — Analyse critique de ce qui reste

| # | Domaine | Limite actuelle | Gravité |
|---|---|---|---|
| H1 | Hi-Fi | Traitement interne à 44,1 kHz : un fichier source 96 kHz perd ce qui est au-dessus de 22 kHz ; les exports Hi-Res sont suréchantillonnés | Moyenne |
| H2 | Hi-Fi | Limiteur « true-peak » sans anticipation : pour des volumes extrêmes (−8 LUFS) il plafonne pour ne pas distordre (avertissement du test) | Faible |
| H3 | Hi-Fi | Encodeur AAC de FFmpeg moins bon que ceux d'Apple ou FDK (non distribuables librement) | Faible |
| P1 | Performance | Pas d'ASIO (cartes son professionnelles) dans la bibliothèque audio fournie | Faible à moyenne |
| P2 | Performance | Cartes graphiques AMD / Intel non utilisées pour l'IA (seules les NVIDIA le sont) | Moyenne |
| P3 | Performance | Animations dessinées par le processeur (pas d'accélération graphique) ; démarrage passé de 0,8 à 2 s | Faible |
| U1 | Simplicité | L'application a beaucoup grandi : il faut un **test réel avec des débutants** | Moyenne |
| U2 | Partage | Interface uniquement en français ; fichiers `.bat` non signés (alertes Windows) | Moyenne |
| F1 | Liberté | Pas d'automatisation (volume, filtre qui évoluent dans le temps), pas de greffons VST | Faible |
| T1 | Tests | Écoute humaine, micro et autres PC : à faire manuellement (PLAN_DE_TEST.md) | Moyenne |

### Plan du tour 3 (réalisé — résultats plus bas)
1. **H1** — chaîne haute résolution : Studio, Composer et mastering à 96 kHz ; dans l'onglet Améliorer,
   réinjecter la **bande au-dessus de 20 kHz** de l'original après traitement (rien n'est perdu d'un fichier Hi-Res).
2. **H2** — limiteur à anticipation suréchantillonné (masters forts plus propres).
3. **P2 / P3** — accélération graphique des animations ; IA sur cartes AMD/Intel (DirectML, expérimental).
4. **U1 / U2** — session de test avec 3 débutants, puis traduction anglaise et installateur signé (.exe).
5. **F1** — courbes d'automatisation de volume et de filtre dans le Studio.

### Résultat du tour 3 — 126 tests réussis, 0 échec, 0 avertissement

| Correction | Avant | Après (mesuré) |
|---|---|---|
| H2 limiteur à anticipation suréchantillonné | écrêteur : distorsion −52 dB ; cible −8 LUFS inatteignable (−10,4) | distorsion **−83 dB** (≈ ×34 moins) ; −8 LUFS atteint (**−8,2**), crête ≤ −1 dBTP |
| H1 préservation Hi-Res (onglet Améliorer) | tout ce qui dépasse 22 kHz perdu | note de 30 kHz conservée (−30,0 → −29,2 dB), bande passante **30 kHz** |
| F1 automatisation du volume | absente | courbes par piste (bouton A), précises à 0,2 dB, enregistrées, annulables |
| P3 dessin par la carte graphique | — | **mesuré plus lent** (16,3 ms contre 13,7 ms/image) : abandonné ; fond pré-fusionné : 14,6 → 13,4 ms |
| U1 revue d'ergonomie (critères de Nielsen) | état peu visible, jargon | indicateur d'activité ; 17 termes expliqués au survol (ⓘ) |
| Thèmes (demande ajoutée) | un seul thème | **6 thèmes**, contraste WCAG ≥ 4,5:1 vérifié pour le texte **et les boutons** (blanc sur jaune à 1,4:1 corrigé → 13,4:1) |
| R1 deux fenêtres ouvertes (révélé par le test des thèmes) | la 2e fenêtre croyait à un plantage et pouvait écraser la sauvegarde de la 1re | marqueur de session lié au processus : restauration proposée **seulement** après un vrai plantage |

Non réalisé, avec raison :
- **H1 complet** (Studio et Composer à 96 kHz) : refonte profonde du moteur ; le cas principal (améliorer un fichier
  Hi-Res) est couvert par la préservation de la bande haute.
- **P2** cartes AMD/Intel : DirectML exige une autre version de PyTorch, incompatible avec l'accélération NVIDIA.
- **U1 test avec de vrais débutants** et **U2** traduction / installateur signé : nécessitent des personnes et un
  certificat payant ; la revue d'ergonomie a été faite en attendant.

---

## Tour 4 — Analyse critique (état actuel) et pistes

| # | Domaine | Limite | Gravité |
|---|---|---|---|
| A1 | Qualité audio | Un MP3 a **perdu** une partie de l'information (aigus coupés vers 16 kHz, artefacts) : la séparation et le mastering ne la recréent pas | **Élevée** pour l'objectif « améliorer des MP3 » |
| A2 | Qualité audio | Séparation par Demucs htdemucs_6s : bon, mais dépassé pour les voix par les modèles RoFormer récents | Moyenne |
| H1b | Hi-Fi | Studio et Composer restent à 44,1 kHz | Faible |
| P1 | Performance | Pas d'ASIO ; cartes AMD/Intel non utilisées pour l'IA | Moyenne |
| U2 | Partage | Français seulement, `.bat` non signés | Moyenne |
| T1 | Tests | Écoute humaine et autres PC non automatisables | Moyenne |

### IA open source pour restaurer ce que la compression a perdu (A1, A2)

| Outil | Ce qu'il fait | Intérêt | Points d'attention |
|---|---|---|---|
| **Apollo** (Tsinghua / Tencent, 2024) | restauration de musique **compressée en MP3** : recrée les aigus coupés et corrige les artefacts, à 44,1 kHz | **le plus adapté** à l'objectif de l'application | poids sous licence **CC BY-SA 4.0** (partage à l'identique, usage commercial à vérifier) ; variantes non officielles en circulation |
| **AudioSR** (2023) | super-résolution par diffusion : étend n'importe quel son jusqu'à 48 kHz | polyvalent (musique, voix) | lent (diffusion), lourd ; résultat sensible à la fréquence de coupure ; licence à vérifier |
| **Mel-Band / BS-RoFormer** | séparation des instruments de nouvelle génération | voix plus propres que Demucs | licences **variables selon les poids** (certains non commerciaux) |

Ces outils **devinent** de façon plausible ce qui manque : ils ne retrouvent pas l'original exact et peuvent
créer de légers artefacts. Il faut donc les **mesurer** (référence sans perte → MP3 → restauration → comparaison) et
les proposer en **option avec écoute A/B**, jamais imposés.

### Plan proposé pour le tour 4
1. **A1** — intégrer Apollo en option « Restauration IA des MP3 » avant la séparation, avec mesure objective
   (écart spectral face à la source sans perte) et A/B à volume égal ; vérifier la licence avant tout partage.
2. **A2** — proposer un modèle RoFormer pour la voix (sous licence permissive uniquement), comparé à Demucs.
3. **U2** — traduction anglaise ; **T1** — session d'écoute et de test avec des utilisateurs.

### Résultat du tour 4 — Apollo intégré et mesuré

Mesure : morceau de référence sans perte → MP3 → Apollo → comparaison avec la référence
(distance spectrale logarithmique, plus bas = plus fidèle).

| Source | Écart total à l'original | Écart 12–20 kHz (aigus) | Énergie > 16 kHz (réf. −14,7 dB) | Vitesse (RTX 5060) |
|---|---|---|---|---|
| MP3 64 kb/s | 60,0 → **10,7 dB** | 84,4 → **12,0 dB** | −77,9 → **−24,4 dB** | ~6× temps réel |
| MP3 128 kb/s | 40,8 → **12,4 dB** | 51,6 → **13,3 dB** | −25,7 → −25,3 dB | 6,5× temps réel |
| Fichier **sans perte** | — | — | — | SNR 11,7 dB : **Apollo modifie un son déjà complet** |

Conséquences intégrées :
- la restauration n'est appliquée **qu'aux sources compressées** (MP3, AAC, OGG, Opus, WMA…, détection par le codec) ;
- elle est **optionnelle** (case « ✨ Restauration IA »), appliquée avant la séparation ; A reste l'original exact,
  B profite de la restauration, A/B au même volume perçu ; résultat mis en cache ;
- sur processeur : 0,46× temps réel (un morceau de 4 min ≈ 9 min) → durée estimée affichée ;
- sécurité : le fichier de poids officiel (pickle) est vérifié par **SHA-256**, lu par un lecteur restreint
  (aucun code exécuté), converti une fois en **safetensors** ; seule cette copie est ensuite chargée ;
- licence **CC BY-SA 4.0** : attribution dans l'infobulle, l'aide et le code ; adaptation du code sous la même licence
  (`app/restore/LICENSE-APOLLO.txt`).

---

## Tour 5 — Analyse globale (après Apollo)

Axes de priorité demandés : **qualité audio**, **stabilité et optimisation**, **simplicité**, puis partage.

### Ce qui n'était pas cohérent, manquait ou ne marchait pas aussi bien que prévu

| # | Axe | Constat (vérifié) | Gravité |
|---|---|---|---|
| Q1 | Qualité | Apollo dégrade les fichiers sans perte (SNR 11,7 dB) : l'appliquer partout aurait **abîmé** les WAV/FLAC | Élevée |
| Q2 | Qualité / cohérence | Un MP3 importé dans le **Studio** ne pouvait pas être restauré (seulement dans Améliorer) | Moyenne |
| S1 | Stabilité | Bascule « mémoire graphique insuffisante » d'Apollo : relançait sur la carte graphique → **boucle sans fin** | Élevée |
| S2 | Stabilité | 1re restauration **sans Internet** : le morceau ne s'ouvrait pas du tout | Élevée |
| S3 | Stabilité | Réglages oui/non : le registre Windows renvoie le texte « false », lu comme **vrai** par `hardware.get` | Moyenne (latent) |
| S4 | Partage | `requirements.txt` ne listait pas **scipy**, **safetensors**, **huggingface_hub** : sur un PC neuf, l'appli aurait pu ne pas démarrer | **Critique** |
| S5 | Partage | Installateur : pas de runtime **Visual C++** (exigé par PyTorch sur un Windows neuf), aucune solution sans **winget**, cartes NVIDIA anciennes non prévues | Élevée |
| U1 | Simplicité | Partage = zip à décompresser + `Installer.bat` ; lancé depuis le zip ou Téléchargements, l'appli s'installait n'importe où ; pas de désinstallation, pas de menu Démarrer | Élevée |
| O1 | Optimisation | `Lancer.bat` importait PyTorch à **chaque** démarrage pour vérifier l'installation : **+5,6 s** | Moyenne |
| O2 | Optimisation | Mémoire graphique d'Apollo non libérée avant la séparation des instruments | Faible |
| U2 | Simplicité | Restauration sur processeur longue sans indication de durée | Faible |

### Plan d'action du tour 5 (réalisé)

1. **Qualité** : restauration limitée aux sources compressées (Q1) ; menu « ✨ Restauration IA » sur un morceau du
   Studio, annulable (Q2).
2. **Stabilité** : bascule processeur réelle (S1) ; sans connexion, le morceau s'ouvre sans restauration avec un
   message clair (S2) ; lecture correcte des réglages oui/non (S3) ; dépendances complètes et figées (S4).
3. **Installateur en un seul fichier** (S5, U1) : `Installer_AmeliorateurMP3.exe`, fabriqué par `Partager.bat`
   avec IExpress (outil de Windows). Double-clic → copie dans `%LOCALAPPDATA%\Programs\AmeliorateurMP3` → installation de
   tout ce qui manque (Python, FFmpeg, runtime Visual C++, PyTorch adapté à la carte graphique, bibliothèques, 2 modèles
   d'IA) → raccourcis Bureau + menu Démarrer → entrée « Applications installées » avec désinstalleur → l'appli s'ouvre.
   Solutions de secours sans winget (téléchargement direct python.org / gyan.dev), reprise après coupure, journal
   `installation.log`, mode `-Simulation`.
4. **Optimisation** : vérification complète des bibliothèques une seule fois après installation (O1) ; libération
   de la mémoire graphique après restauration (O2) ; durée estimée sur processeur (U2).

### Résultat du tour 5

| Correction | Avant | Après (mesuré) |
|---|---|---|
| Q1 fichiers sans perte | modifiés par Apollo (SNR 11,7 dB) | **ignorés** (test : WAV et FLAC détectés) |
| Q2 Studio | pas de restauration | clic droit → restauration, même durée, annulable (test) |
| S1–S3 | boucle, échec hors ligne, réglage inversé | corrigés |
| S4 dépendances | 3 manquantes | complètes, versions figées |
| O1 démarrage | +5,6 s de vérification à chaque lancement | +0 s après la 1re ouverture |
| U1 partage | zip + script, emplacement aléatoire | **1 fichier .exe (354 Ko)** ; simulation validée sur ce PC (détection Python, FFmpeg, VC++, RTX 5060 → CUDA 12.8) |

Limites restantes (assumées) :
- l'installateur n'est **pas signé** (certificat payant) : Windows SmartScreen affiche un avertissement
  (« Informations complémentaires » → « Exécuter quand même ») ;
- l'installation complète télécharge ~3,4 Go avec une carte NVIDIA (PyTorch GPU) : impossible à réduire sans
  perdre l'accélération ;
- l'installation réelle sur un **PC neuf** reste à faire (ici : simulation et extraction testées, pas de second PC) ;
- Apollo sur processeur reste lent (0,46× temps réel) ; RoFormer (voix), anglais, ASIO, cartes AMD/Intel : à venir.

## Tour 6 — Édition hors ligne, passerelles AMD / Intel, mises à jour sûres

Demande : tout fournir dans l'installateur (fonctionnement parfait **sans Internet**), ne chercher des mises à
jour que si Internet est présent, et ouvrir l'IA aux **cartes AMD et Intel** et aux **processeurs Intel**.

### Choix et pourquoi

| Sujet | Choix | Raison |
|---|---|---|
| Format | **dossier** `AmeliorateurMP3_HorsLigne` (Installer.exe + `donnees/`, 8,45 Go) | un .exe unique au-delà de 4 Go n'est pas fiable sous Windows ; un dossier se copie partout |
| Moteurs | CUDA 12.8 · ROCm 7.2.1 · XPU · DirectML · processeur, tous fournis | chaque marque a son moteur ; DirectML couvre toute carte DirectX 12 |
| Sécurité du son | **qualification** dans un processus séparé, par tâche : SNR ≥ 60 dB face au processeur **et** plus rapide | une carte qui plante ou calcule faux ne doit ni fermer l'appli ni changer le son |
| DirectML | FFT (nombres complexes) sur processeur, le reste sur la carte ; rotation d'Apollo réécrite sans `flip` | DirectML ne gère pas les complexes ; réécriture identique **bit pour bit** (test) |
| Mises à jour | bibliothèques pip et FFmpeg : proposées, appliquées l'appli fermée, son mesuré avant/après (`app/verif.py`), retour arrière automatique | « rien ne doit changer le son sans qu'on le sache » ; PyTorch et modèles seulement signalés (liés à la carte, vérifiés par empreinte) |

### Résultats mesurés sur ce PC (RTX 5060 Laptop + Radeon 780M intégrée)

| Moteur | Séparation | Restauration | Verdict |
|---|---|---|---|
| NVIDIA CUDA | SNR 66,7 dB, 7,2 s | SNR 71 dB | ✔ retenu |
| DirectML sur 780M | **SNR 128 dB, 1,4× plus rapide** que le processeur | mémoire insuffisante | séparation ✔, restauration → processeur |
| ROCm sur 780M (gfx1103, non pris en charge par AMD) | plantage du pilote | — | ✘ écarté sans conséquence (processus séparé) |
| Processeur | référence | référence | toujours disponible |

- Modèles chargés **hors ligne** (Demucs en 3,3 s) ; empreinte `verif` reproductible (17 s).
- Installation réelle depuis le dossier hors ligne, dans un dossier d'essai : 9/9 étapes, **aucun
  téléchargement**, moteur NVIDIA retenu après test ; le son produit par l'appli installée est **identique** à
  celui de la version de développement (`app.verif comparer` → ok). 135 tests réussis, 0 échec.
- Correction trouvée par cet essai : les avertissements de pip (sur stderr) arrêtaient l'installateur ; seuls
  les codes de retour comptent désormais.

Limites assumées :
- ROCm (RX 7000/9000) et Intel XPU (Arc) **non essayés sur une carte prise en charge** faute de matériel ;
  la qualification les écarte automatiquement s'ils échouent ou calculent faux ;
- installateur non signé (SmartScreen) ; 8,45 Go à copier ; ~12 Go d'espace disque chez la personne.
