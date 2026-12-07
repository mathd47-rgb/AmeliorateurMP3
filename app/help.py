"""Rubrique ❓ Aide : sujets classés, recherche, explications pas à pas (F1)."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QTextBrowser, QVBoxLayout,
)

from .theme import ACCENT_2, BORDER, MUTED, PANEL_2, SELECT, TEXT


def _steps(*items):
    return "<ol>" + "".join(f"<li>{i}</li>" for i in items) + "</ol>"


def _tip(t):
    return f"<p class='tip'>💡 {t}</p>"


# (clé, catégorie, titre, contenu HTML)
TOPICS = [
    # ------------------------------------------------------------------ premiers pas
    ("debut", "Premiers pas", "Découvrir l'application en 1 minute",
     "<p>L'application a trois onglets :</p><ul>"
     "<li><b>✨ Améliorer</b> : rend un morceau plus large et plus vivant, en un clic.</li>"
     "<li><b>🎛 Studio</b> : pour retravailler librement — couper, assembler, ajouter des sons, "
     "votre voix, de l'autotune, et finaliser avec le mastering.</li>"
     "<li><b>🥁 Composer</b> : créer votre propre musique — rythme, basse, mélodie, synthés.</li></ul>"
     + _steps("Glissez un MP3 dans la fenêtre.", "Appuyez sur <b>Espace</b> pour écouter.",
              "Appuyez sur <b>Tab</b> pour comparer l'original et la version améliorée.",
              "Cliquez sur <b>⬇ Exporter le morceau</b>.")
     + _tip("Partout dans l'application, laissez la souris sur un bouton pour voir à quoi il sert.")),
    ("raccourcis", "Premiers pas", "Raccourcis clavier",
     "<table>"
     "<tr><td><b>Espace</b></td><td>Lecture / pause</td></tr>"
     "<tr><td><b>Tab</b></td><td>Comparer A/B (Améliorer) ou Avant/Après (Mastering)</td></tr>"
     "<tr><td><b>← →</b></td><td>Reculer / avancer de 5 secondes</td></tr>"
     "<tr><td><b>F1</b></td><td>Ouvrir cette aide</td></tr>"
     "<tr><td colspan=2><br><b>Dans le Studio</b></td></tr>"
     "<tr><td><b>S</b></td><td>Couper sous la tête de lecture</td></tr>"
     "<tr><td><b>Suppr</b></td><td>Supprimer le morceau sélectionné</td></tr>"
     "<tr><td><b>Ctrl+D</b></td><td>Dupliquer</td></tr>"
     "<tr><td><b>Ctrl+Z / Ctrl+Y</b></td><td>Annuler / rétablir</td></tr>"
     "<tr><td><b>R</b></td><td>Démarrer / arrêter l'enregistrement</td></tr>"
     "<tr><td><b>Début</b></td><td>Revenir au début</td></tr>"
     "<tr><td><b>Ctrl+I</b></td><td>Importer des fichiers</td></tr>"
     "<tr><td><b>Ctrl + molette</b></td><td>Zoomer</td></tr>"
     "<tr><td><b>Maj + molette</b></td><td>Faire défiler les pistes</td></tr>"
     "</table>"),
    # ------------------------------------------------------------------ améliorer
    ("ameliorer", "Améliorer un morceau", "Améliorer un morceau",
     _steps("Glissez un MP3 dans la fenêtre (ou cliquez sur la scène).",
            "La première fois, l'IA sépare les instruments : patientez (20 s à quelques minutes selon le PC). "
            "Les fois suivantes, c'est instantané.",
            "Choisissez une <b>ambiance</b> : <i>Naturel</i> (fidèle), <i>Immersif</i> (spectaculaire) ou "
            "<i>Original</i> (aucun effet).",
            "Réglez l'<b>intensité</b> : 0 % = original, 100 % = ambiance choisie, 150 % = poussé.")
     + _tip("La basse reste toujours au centre : c'est ce qui garde un son solide.")),
    ("comparer", "Améliorer un morceau", "Comparer avant / après (A/B)",
     "<p>Appuyez sur <b>Tab</b> ou cliquez sur l'interrupteur <b>A · Original / B · Amélioré</b> pendant "
     "la lecture. La bascule est instantanée et sans clic.</p>"
     "<p>Les deux versions sont jouées <b>au même volume perçu</b> : sans cela, la plus forte semble "
     "toujours meilleure. Vous entendez donc uniquement la différence d'espace et de clarté.</p>"
     + _tip("Regardez le nuage de points « Largeur stéréo » en haut à droite : il s'élargit en B.")),
    ("bulles", "Améliorer un morceau", "Placer les instruments (la scène)",
     "<p>Chaque bulle est un instrument détecté par l'IA ; sa taille suit son volume en direct.</p><ul>"
     "<li><b>Glisser</b> une bulle : la placer à gauche ou à droite.</li>"
     "<li><b>Molette</b> sur une bulle : l'élargir ou la resserrer.</li>"
     "<li><b>Double-clic</b> : la recentrer.</li></ul>"
     "<p>Pour un réglage fin (volume, réverbération de chaque instrument, égaliseur), ouvrez "
     "<b>⚙ Réglages avancés</b> sous le bouton Exporter.</p>"),
    ("restauration", "Améliorer un morceau", "Restauration IA : retrouver ce que le MP3 a perdu",
     "<p>Un MP3 (ou AAC, OGG…) est allégé en supprimant les aigus et les détails jugés peu audibles. "
     "Cochez <b>✨ Restauration IA</b> (en haut de l'onglet Améliorer) : l'IA <b>Apollo</b> recrée de façon "
     "plausible ces aigus et adoucit le son « métallique » des MP3 très compressés.</p><ul>"
     "<li>Elle est appliquée <b>avant</b> la séparation des instruments ; la version <b>B</b> en profite, "
     "la version <b>A</b> reste le fichier d'origine : comparez avec <b>Tab</b>, au même volume.</li>"
     "<li>Inutile et donc ignorée pour les fichiers <b>sans perte</b> (WAV, FLAC), déjà complets.</li>"
     "<li>Effet le plus net sur les MP3 de 64 à 192 kb/s ; discret sur un MP3 320 kb/s.</li>"
     "<li>1<sup>re</sup> utilisation : téléchargement du modèle (66 Mo). Calcul rapide sur carte graphique, "
     "environ 2× la durée du morceau sur processeur ; le résultat est mis en cache.</li></ul>"
     + _tip("L'IA devine ce qui manquait : c'est une reconstruction, pas l'original exact. "
            "Fiez-vous à votre oreille avec A/B.")
     + "<p><small>Apollo — K. Li, Y. Luo (Tsinghua University, Tencent AI Lab), licence CC BY-SA 4.0, "
       "github.com/JusperLee/Apollo.</small></p>"),
    ("vers_studio", "Améliorer un morceau", "Retravailler un morceau amélioré dans le Studio",
     "<p>Cliquez sur <b>➜ Envoyer vers le Studio</b> : la version améliorée devient une piste du Studio, "
     "où vous pouvez la couper, ajouter des sons ou votre voix, puis la remasteriser.</p>"),
    # ------------------------------------------------------------------ studio
    ("studio_ajouter", "Studio", "Ajouter des fichiers ou des sons",
     "<ul><li><b>Vos fichiers</b> : glissez-les depuis l'explorateur Windows sur la ligne de temps, ou "
     "cliquez sur <b>📂 Importer</b>. Déposés sur une piste existante, ils s'y placent à l'endroit voulu ; "
     "déposés sur « ＋ Nouvelle piste », ils créent une piste.</li>"
     "<li><b>Sons intégrés</b> : glissez-les depuis la bibliothèque <b>Sons</b> (à gauche, ou onglet "
     "🎵 Sons sur un écran vertical). Double-cliquez sur un son pour l'écouter avant.</li></ul>"
     + _tip("Formats acceptés : MP3, WAV, FLAC, M4A, AAC, OGG, Opus, WMA, AIFF.")),
    ("studio_couper", "Studio", "Couper, raccourcir, déplacer",
     "<ul><li><b>Déplacer</b> : glissez le morceau. Il s'aimante au début ou à la fin des autres morceaux "
     "et à la tête de lecture (maintenez <b>Maj</b> pour le placer librement). Glissez-le sur une autre "
     "piste pour l'y déplacer.</li>"
     "<li><b>Raccourcir</b> : tirez son bord gauche ou droit. Rien n'est perdu : tirez à nouveau pour "
     "récupérer la partie cachée.</li>"
     "<li><b>Couper en deux</b> : cliquez dans la règle pour placer la tête de lecture, puis "
     "<b>✂ Couper</b> (touche <b>S</b>).</li>"
     "<li><b>Retirer un passage</b> : glissez dans la règle du haut pour sélectionner une plage, puis "
     "<b>⌫ Retirer la plage</b> : la suite se recolle automatiquement.</li>"
     "<li><b>Dupliquer / supprimer</b> : ⧉ et 🗑, ou clic droit sur le morceau.</li></ul>"),
    ("studio_fondus", "Studio", "Fondus et volume d'un morceau",
     "<ul><li>Sélectionnez un morceau : deux <b>poignées rondes</b> apparaissent en haut. Tirez-les vers "
     "l'intérieur pour créer un fondu d'entrée ou de sortie.</li>"
     "<li>Clic droit › <b>Fondus doux</b> : fondus automatiques au début et à la fin.</li>"
     "<li>Clic droit › <b>Volume du morceau</b> ou <b>Normaliser</b> pour ajuster un passage trop fort ou "
     "trop faible.</li>"
     "<li>Volume d'une <b>piste</b> entière : le curseur dans l'en-tête de la piste. "
     "<b>M</b> = couper le son, <b>S</b> = écouter cette piste seule.</li>"
     "<li><b>A</b> = automatisation : une ligne jaune apparaît sur la piste. Cliquez pour ajouter un point, "
     "glissez-le (haut = plus fort, bas = plus doux), clic droit pour le supprimer. Idéal pour une montée "
     "progressive ou une voix plus présente sur un refrain. Recliquez sur A pour revenir aux morceaux.</li></ul>"
     + _tip("Un fondu de quelques millisecondes évite les petits clics aux raccords.")),
    ("studio_fusion", "Studio", "Fusionner des pistes",
     "<p>Cliquez sur <b>🔗 Fusionner</b>, cochez les pistes à réunir : elles deviennent une seule piste, "
     "avec leurs effets. Pratique pour assembler plusieurs morceaux, ou alléger un projet.</p>"
     "<p>Pour fusionner deux pistes voisines : clic droit sur l'en-tête › <b>Fusionner avec la piste "
     "suivante</b>. <b>Ctrl+Z</b> annule une fusion.</p>"),
    ("studio_annuler", "Studio", "Annuler une erreur",
     "<p><b>Ctrl+Z</b> annule la dernière action (jusqu'à 100 actions), <b>Ctrl+Y</b> la rétablit. Les "
     "boutons ↶ ↷ font la même chose.</p>"
     "<p>Vos fichiers d'origine ne sont <b>jamais modifiés</b> : le Studio travaille sur des copies.</p>"),
    # ------------------------------------------------------------------ voix
    ("enregistrer", "Voix", "Enregistrer sa voix au micro",
     _steps("Placez la tête de lecture là où vous voulez commencer.",
            "Cliquez sur <b>⏺ Enregistrer</b> (ou touche <b>R</b>) : la musique démarre, chantez dessus.",
            "Cliquez sur <b>⏹ Arrêter</b> (ou <b>R</b>). La prise apparaît sur une piste « Voix », "
            "calée sur la musique et déjà réglée en « Voix pop claire ».")
     + _tip("Utilisez un casque pour que la musique ne soit pas enregistrée dans le micro.")
     + "<p>Si le micro ne répond pas : Paramètres Windows › Confidentialité › Microphone › autoriser "
       "les applications de bureau.</p>"),
    ("effets_voix", "Voix", "Effets de voix",
     "<p>Sélectionnez la piste, puis l'onglet <b>🎤 Voix</b>. Les effets s'entendent <b>en direct</b> "
     "pendant la lecture.</p><ul>"
     "<li><b>Préréglages</b> : Voix pop claire, Rap / voix proche, Grande salle, Voix doublée, Radio, "
     "Téléphone, Robot, Lo-fi.</li>"
     "<li><b>Compression</b> : voix plus régulière et présente. <b>Chaleur / Brillance</b> : plus ronde / "
     "plus claire. <b>Doubleur</b> : effet de plusieurs voix. <b>Écho</b>, <b>Réverb</b> : espace.</li>"
     "<li><b>Nettoyer le souffle</b> : enlève les bruits de fond entre les phrases.</li></ul>"),
    ("autotune", "Voix", "Autotune et changer la hauteur de la voix",
     _steps("Sélectionnez la piste de voix, onglet <b>🎤 Voix</b>.",
            "<b>Tonalité</b> : laissez « Automatique » (l'application la détecte) ou choisissez-la.",
            "<b>Style</b> : tout à gauche = effet robot marqué (son « T-Pain ») ; à droite = correction naturelle.",
            "<b>Intensité</b> : part de correction (100 % = notes parfaitement justes).",
            "<b>Transposer</b> : rendre la voix plus grave ou plus aiguë, sans effet « voix de souris ».",
            "Cliquez sur <b>🎵 Appliquer à la piste</b>.")
     + _tip("Ctrl+Z pour revenir à la voix d'origine et essayer d'autres réglages.")
     + "<p>L'autotune est prévu pour une <b>voix seule</b>, pas pour un morceau complet.</p>"),
    # ------------------------------------------------------------------ composer
    ("composer", "Composer", "Composer un morceau : les bases",
     "<p>L'onglet <b>🥁 Composer</b> sert à créer votre propre musique : un rythme, une basse et une "
     "mélodie qui tournent en boucle.</p>"
     + _steps("Choisissez un <b>Motif prêt</b> (Drum & bass, Neurofunk, Hip-hop…) pour partir d'une base.",
              "Appuyez sur <b>▶ Lecture</b> (Espace) : la boucle tourne, chaque modification s'entend aussitôt.",
              "Passez d'une partie à l'autre avec <b>🥁 Batterie</b>, <b>🎸 Basse</b>, <b>🎹 Mélodie</b>.",
              "Réglez le <b>Tempo</b>, la <b>Tonalité</b> et la <b>Gamme</b> en haut.",
              "<b>🎲 Varier</b> propose une variation ; <b>Ctrl+Z</b> revient en arrière.",
              "<b>➜ Envoyer au Studio</b> : batterie, basse et mélodie arrivent en pistes séparées, prêtes "
              "pour votre voix et le mastering.")
     + _tip("« Longueur » règle combien de fois la boucle est répétée à l'envoi ou à l'export.")),
    ("batterie", "Composer", "Programmer un rythme de batterie",
     "<ul><li><b>Clic</b> sur une case : poser ou retirer un coup. Chaque colonne est une double-croche ; "
     "les blocs de 4 cases sont les temps.</li>"
     "<li><b>Clic droit</b> : coup fort (accent, bordure blanche).</li>"
     "<li><b>Glisser</b> : peindre plusieurs cases d'un coup.</li>"
     "<li><b>Clic sur le nom</b> d'un instrument : l'écouter. À droite, changez son son ou "
     "<b>importez le vôtre</b>.</li>"
     "<li><b>Swing</b> : décale un temps sur deux pour un rythme plus groovy (hip-hop, house).</li></ul>"
     + _tip("Drum & bass classique : grosse caisse sur 1 et le « et » du 3, caisse claire sur 2 et 4, "
            "à 170–175 BPM.")),
    ("pianoroll", "Composer", "Basse et mélodie (piano-roll)",
     "<ul><li><b>Clic</b> dans la grille : ajouter une note ; <b>glisser à droite</b> pour l'allonger.</li>"
     "<li><b>Glisser une note</b> : la déplacer (hauteur et temps). <b>Tirer son bord droit</b> : changer "
     "sa durée.</li>"
     "<li><b>Clic droit</b> ou double-clic : supprimer.</li>"
     "<li><b>Clic sur le clavier</b> à gauche : écouter une note.</li></ul>"
     "<p>Les lignes claires sont les notes de la gamme choisie. Avec <b>Notes justes seulement</b>, toute "
     "note posée est ramenée dans la gamme : impossible de jouer faux.</p>"
     + _tip("Changer la tonalité transpose toutes les notes ; changer la gamme les ajuste.")),
    ("synthes", "Composer", "Sons de synthé (basses neuro, wobble…)",
     "<ul><li><b>Reese (neuro)</b> : basse épaisse de drum & bass, deux ondes désaccordées.</li>"
     "<li><b>Growl (wobble)</b> : basse qui grogne au rythme du wobble (neurofunk, dubstep).</li>"
     "<li><b>Sub</b>, <b>808</b> : basses profondes (hip-hop, trap).</li>"
     "<li><b>Pluck</b>, <b>Nappe</b>, <b>Lead</b> : mélodies, accords, ambiances.</li></ul>"
     "<p>Curseurs : <b>Filtre</b> (plus sombre ↔ plus brillant), <b>Résonance</b> (son plus « sifflant »), "
     "<b>Grain</b> (saturation), <b>Wobble</b> (filtre qui ondule au tempo, réglez sa vitesse : 1/4, 1/8, "
     "1/16…), <b>Glisse</b> (la note glisse vers la suivante), <b>Réverb</b>, <b>Volume</b>.</p>"
     + _tip("Pour un son neuro : Growl, wobble à 1/8 ou 1/16, grain élevé, puis variez le rythme des notes.")),
    # ------------------------------------------------------------------ finaliser
    ("mastering", "Finaliser", "Remasteriser (mastering)",
     _steps("Onglet <b>✨ Mastering</b> du Studio.",
            "Cliquez sur <b>✨ Remasteriser automatiquement</b> : l'application analyse le morceau et "
            "propose des réglages.",
            "Ajustez si besoin : <b>Chaleur</b> (graves), <b>Présence</b> (voix), <b>Clarté</b> (aigus), "
            "<b>Punch</b> (dynamique), <b>Largeur</b>.",
            "Choisissez le <b>volume final</b> selon l'usage : Streaming (Spotify, YouTube), Podcast, CD, Club.",
            "Comparez <b>Avant / Après</b> (touche Tab) : l'écoute est faite à volume égal.")
     + _tip("Le mastering ne fait jamais saturer : les crêtes sont toujours limitées à −1 dBFS.")),
    ("exporter", "Finaliser", "Exporter et choisir un format",
     "<p>Cliquez sur <b>⬇ Exporter</b>, choisissez un format, puis l'emplacement du fichier.</p><ul>"
     "<li><b>Pour écouter et partager</b> : MP3 320 kbps (lu partout) ou AAC (Apple).</li>"
     "<li><b>Pour garder la meilleure qualité</b> : FLAC ou WAV 24 bits (sans perte).</li>"
     "<li><b>Pour une vidéo</b> : AAC, ou AC-3 / DTS pour un home-cinéma.</li>"
     "<li><b>Pour le fun</b> : WAV 8 bits rétro, téléphone, RealAudio 1995…</li></ul>"
     "<p>La taille du fichier est estimée avant l'export. Titre, artiste et pochette sont conservés quand "
     "le format le permet.</p>"
     + _tip("Dans le Studio, sélectionnez une plage dans la règle pour n'exporter qu'un extrait.")),
    ("hifi", "Finaliser", "Qualité Hi-Fi et rapport qualité",
     "<p>Chaque export est vérifié selon les normes du métier, sur le fichier réellement écrit :</p><ul>"
     "<li><b>Crête réelle</b> (ITU-R BS.1770-5, EBU R128) : jamais au-dessus de −1 dBTP (−1,5 à −2 dBTP "
     "pour les formats compressés, dont l'encodage fait remonter les crêtes).</li>"
     "<li><b>Volume intégré</b> : la cible choisie à ±1 LUFS — Spotify/YouTube −14, Apple Music −16, "
     "AES −18, radio/TV −23 (EBU R128).</li>"
     "<li><b>Pas de saturation</b>, <b>pas de composante continue</b>, <b>dither</b> en 16 bits, "
     "rééchantillonnage <b>SoX</b> qualité studio.</li>"
     "<li><b>Hi-Res</b> : formats FLAC / WAV 24 bits en 96 ou 192 kHz (définition de la Japan Audio "
     "Society).</li></ul>"
     "<p>Un <b>rapport qualité</b> s'affiche après l'export (désactivable dans ⚙ Paramètres).</p>"
     + _tip("Un fichier Hi-Res n'ajoute pas de détails à un MP3 d'origine : il garde toute la précision du "
            "traitement. Partez du meilleur fichier source possible.")),
    ("projets", "Finaliser", "Enregistrer et rouvrir un projet",
     "<p>Menu <b>🗂 Projet</b> en haut : <b>Enregistrer</b> (Ctrl+S), <b>Ouvrir</b> (Ctrl+O), "
     "<b>Nouveau</b>. Le fichier <i>.amp</i> contient tout le Studio (pistes, morceaux, effets, mastering) et "
     "la composition du Composer, avec l'audio en qualité sans perte.</p>"
     "<p>Un « • » dans le titre de la fenêtre signale des modifications non enregistrées. Une "
     "<b>sauvegarde automatique</b> est faite toutes les 2 minutes : si l'application se ferme mal, elle "
     "vous proposera de restaurer votre travail au prochain lancement.</p>"),
    ("lot", "Améliorer un morceau", "Améliorer plusieurs fichiers d'un coup",
     _steps("Réglez l'ambiance et l'intensité sur un morceau (facultatif).",
            "Cliquez sur <b>📚 Plusieurs fichiers</b> et choisissez les morceaux (tout un album).",
            "Choisissez le format, le volume, puis le dossier de destination.")
     + "<p>Chaque morceau est amélioré avec les mêmes réglages ; un fichier illisible est signalé sans "
       "bloquer les autres. Les exports se font pendant que l'IA prépare le morceau suivant.</p>"),
    ("composer_plus", "Composer", "Morceau complet, MIDI, tempo dans le Studio",
     "<ul><li><b>🎬 Morceau complet</b> : transforme votre boucle en morceau (intro, montée, drop, pause, "
     "drop, fin) avec transitions.</li>"
     "<li><b>🎼 MIDI</b> : exporte les notes pour continuer dans un autre logiciel de musique.</li>"
     "<li>Envoyé au Studio, le morceau garde son <b>tempo</b> : la règle affiche les mesures et les morceaux "
     "s'aimantent sur les temps. Clic droit sur un morceau › <b>⏱ Tempo / hauteur</b> pour en caler un "
     "autre sur ce tempo.</li></ul>"),
    # ------------------------------------------------------------------ pc
    ("parametres", "Votre PC", "Paramètres et performances",
     "<p><b>⚙ Paramètres</b> (en haut à droite) :</p><ul>"
     "<li><b>Calcul de l'IA</b> : « Automatique » utilise la carte graphique NVIDIA si elle existe, "
     "sinon le processeur.</li>"
     "<li><b>Animations</b> : « Automatique » les allège seules sur un PC modeste ; vous pouvez aussi les "
     "réduire ou les couper.</li>"
     "<li><b>Sortie audio</b> : choisir un casque ou des enceintes précis.</li>"
     "<li><b>Pilote audio</b> : « Automatique » (WASAPI, faible latence) ; <b>Bit-perfect</b> (WASAPI "
     "exclusif) envoie le son à la carte sans aucune modification par Windows — idéal en Hi-Fi, mais les "
     "autres applications ne peuvent plus jouer de son pendant la lecture.</li>"
     "<li><b>Qualité de la séparation</b> : Maximale (moins d'artefacts) par défaut sur carte graphique.</li>"
     "<li><b>Thème</b> : Nuit, Clair, Néon, Studio analogique, Océan ou Contraste élevé (tous vérifiés "
     "lisibles selon la norme d'accessibilité WCAG). Appliqué après un redémarrage proposé.</li>"
     "</ul><p>L'application s'adapte seule au PC : blocs audio plus courts et calculs répartis sur plusieurs "
     "cœurs sur un PC puissant, réglages plus sûrs sur un PC modeste. Le profil détecté est affiché en "
     "haut des Paramètres.</p>"
     "<p>La disposition s'adapte à la taille de la fenêtre : sur un écran vertical ou étroit, les "
     "réglages passent sous la scène et la barre d'outils devient compacte (les libellés restent en "
     "infobulle).</p>"),
    ("partager", "Votre PC", "Installer sur un autre PC / partager",
     _steps("Double-cliquez sur <b>Partager.bat</b> (dossier de l'application) et choisissez "
            "<b>1 · édition hors ligne</b> : le dossier <i>AmeliorateurMP3_HorsLigne</i> (~8,5 Go) est créé sur le "
            "Bureau. Tout y est : Python, FFmpeg, moteurs d'IA pour chaque marque de carte graphique, modèles.",
            "Copiez ce <b>dossier entier</b> (clé USB, disque, Google Drive…). La personne double-clique sur "
            "<b>Installer.exe</b> : tout s'installe <b>sans Internet</b> (5 à 15 min), puis l'application s'ouvre.",
            "Si Windows affiche « Windows a protégé votre ordinateur » (programme non signé) : "
            "<i>Informations complémentaires</i> → <i>Exécuter quand même</i>.",
            "Pour désinstaller : Paramètres Windows › Applications installées › Améliorateur MP3.")
     + "<p>Variante <b>2 · en ligne</b> : un petit fichier (~360 Ko) qui télécharge tout pendant l'installation.</p>"
     + _tip("Relancer l'installateur sert aussi de réparation : il reprend là où il s'était arrêté.")),
    ("cartes", "Votre PC", "Cartes graphiques NVIDIA, AMD, Intel et processeurs",
     "<p>L'IA (séparation des instruments, restauration) utilise la carte graphique quand c'est possible :</p><ul>"
     "<li><b>NVIDIA</b> GeForce / RTX : moteur CUDA (le plus rapide).</li>"
     "<li><b>AMD Radeon RX 7000 / 9000</b> : moteur ROCm d'AMD.</li>"
     "<li><b>Intel Arc</b> et processeurs <b>Core Ultra</b> : moteur XPU d'Intel.</li>"
     "<li><b>Toute autre carte</b> DirectX 12 (Radeon intégrées, anciennes Radeon, Intel Iris Xe…) : DirectML.</li>"
     "<li>Sinon le <b>processeur</b> (Intel ou AMD), avec les bibliothèques de calcul optimisées d'Intel.</li></ul>"
     "<p><b>Sécurité du son</b> : une carte n'est utilisée que si elle a réussi un test sur votre PC — produire "
     "<b>le même son que le processeur</b>, et <b>plus vite</b>. Le test est fait à l'installation, et peut être "
     "relancé dans ⚙ Paramètres (« Tester les cartes graphiques »). Si une carte échoue en cours de calcul, le "
     "processeur termine le travail.</p>"
     + _tip("Exemple mesuré : sur une Radeon 780M intégrée, la séparation passe par DirectML (même son, 1,4× plus "
            "rapide) et la restauration reste sur le processeur (mémoire de la carte insuffisante).")),
    ("mises_a_jour", "Votre PC", "Mises à jour des outils",
     "<p>Si le PC a Internet, l'application vérifie au plus une fois par semaine s'il existe une <b>nouvelle "
     "version de l'Améliorateur MP3</b> (page GitHub du projet) ou des versions plus récentes des outils qu'elle "
     "emploie. Sans Internet, rien ne se passe : elle fonctionne telle qu'installée.</p>"
     "<p><b>Nouvelle version de l'application</b> : « 📥 Télécharger la nouvelle version » ouvre la page de "
     "téléchargement ; lancez le nouvel installateur, il met l'application à jour en gardant vos réglages et "
     "vos projets. Votre version est indiquée dans ⚙ Paramètres.</p>"
     "<p>Si des mises à jour existent, un bouton <b>⬆ Mises à jour</b> apparaît en haut. <b>Rien n'est installé "
     "sans votre accord.</b> En cas d'accord : l'application se ferme, le son qu'elle produit est mesuré avant et "
     "après ; s'il change ou si un contrôle échoue, tout est remis comme avant automatiquement.</p>"
     "<p>Le moteur d'IA et les modèles, liés à votre carte graphique et vérifiés par empreinte, sont seulement "
     "signalés : ils arrivent, testés, avec une nouvelle version de l'installateur.</p>"
     "<p>Réglage : ⚙ Paramètres › Mises à jour.</p>"),
    ("problemes", "Votre PC", "Problèmes fréquents",
     "<ul><li><b>Pas de son</b> : vérifiez la sortie dans ⚙ Paramètres et le volume de Windows.</li>"
     "<li><b>La séparation est lente</b> : normal sans carte NVIDIA (quelques minutes). Elle n'est faite "
     "qu'une fois par morceau.</li>"
     "<li><b>Le micro ne marche pas</b> : Paramètres Windows › Confidentialité › Microphone.</li>"
     "<li><b>Petits grésillements</b> : fermez les autres applications lourdes, ou réduisez les animations.</li>"
     "<li><b>Un fichier ne s'ouvre pas</b> : il est peut-être endommagé ; essayez de le convertir.</li>"
     "<li>En cas d'erreur, le détail est dans <i>journal.txt</i> (dossier de l'application).</li></ul>"),
]

TAB_TOPIC = {0: "ameliorer", 1: "studio_ajouter", 2: "composer"}

CSS = f"""
body {{ color: {TEXT}; font-family: 'Segoe UI'; font-size: 10.5pt; line-height: 145%; }}
h2 {{ font-size: 15pt; margin-bottom: 6px; }}
li {{ margin-bottom: 6px; }}
p.tip {{ background: {PANEL_2}; border-left: 3px solid {ACCENT_2}; padding: 8px; color: {TEXT}; }}
td {{ padding: 3px 14px 3px 0; }}
span.cat {{ color: {MUTED}; font-size: 9pt; text-transform: uppercase; }}
"""


def _plain(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).lower()


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Aide — Améliorateur MP3")
        self.resize(940, 640)
        self.setMinimumSize(560, 420)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        top = QHBoxLayout()
        t = QLabel("❓  Aide")
        t.setObjectName("Title")
        top.addWidget(t)
        top.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍  Rechercher (ex. couper, micro, autotune, format…)")
        self.search.setMinimumWidth(320)
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet(f"QLineEdit {{ background: {PANEL_2}; border: 1px solid {BORDER}; "
                                  "border-radius: 8px; padding: 7px 10px; }")
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search)
        root.addLayout(top)

        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMaximumWidth(330)
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setStyleSheet("QListWidget { background: transparent; border: none; }"
                                "QListWidget::item { padding: 6px 8px; border-radius: 8px; }"
                                f"QListWidget::item:selected {{ background: {SELECT}; color: {TEXT}; }}")
        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(False)
        self.view.document().setDefaultStyleSheet(CSS)
        self.view.setStyleSheet(f"QTextBrowser {{ background: transparent; border: none; }}")
        body.addWidget(self.list, 2)
        body.addWidget(self.view, 5)
        root.addLayout(body, 1)
        self.list.currentItemChanged.connect(self._show)
        self._fill()

    def _fill(self, query: str = ""):
        self.list.clear()
        q = query.strip().lower()
        cat = None
        first = None
        for key, c, title, content in TOPICS:
            if q and q not in title.lower() and q not in _plain(content) and q not in c.lower():
                continue
            if c != cat:
                head = QListWidgetItem(c.upper())
                head.setFlags(Qt.NoItemFlags)
                f = head.font()
                f.setBold(True)
                f.setPointSizeF(8.5)
                head.setFont(f)
                self.list.addItem(head)
                cat = c
            it = QListWidgetItem("   " + title)
            it.setData(Qt.UserRole, key)
            self.list.addItem(it)
            first = first or it
        if first:
            self.list.setCurrentItem(first)
        else:
            self.view.setHtml(f"<p style='color:{MUTED}'>Aucun sujet ne correspond à « {html.escape(query)} ».</p>")

    def _filter(self, text):
        self._fill(text)

    def _show(self, item, _prev=None):
        if not item or not item.data(Qt.UserRole):
            return
        key = item.data(Qt.UserRole)
        for k, c, title, content in TOPICS:
            if k == key:
                self.view.setHtml(f"<span class='cat'>{c}</span><h2>{title}</h2>{content}")
                break

    def show_topic(self, key: str):
        self.search.clear()
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == key:
                self.list.setCurrentItem(it)
                return

    def topic_count(self) -> int:
        return sum(1 for i in range(self.list.count()) if self.list.item(i).data(Qt.UserRole))
