# Licences des composants tiers / Third-party licenses

Le code de l'Améliorateur MP3 est publié sous **GPL-3.0** (fichier [LICENSE](LICENSE)), sauf
`app/restore/apollo_model.py`, adaptation du code d'Apollo, qui reste sous **CC BY-SA 4.0**
([app/restore/LICENSE-APOLLO.txt](app/restore/LICENSE-APOLLO.txt)).

L'installateur en ligne télécharge les composants ci-dessous depuis leurs sources officielles. L'édition hors
ligne les fournit **sans modification**, tels que publiés par leurs auteurs ; chacun reste sous sa propre licence.

| Composant | Rôle | Licence | Source |
|---|---|---|---|
| Python 3.12 | langage | PSF License | https://www.python.org |
| FFmpeg 9.1 (build « essentials » de gyan.dev) | lecture / écriture audio | **GPL-3.0** (build avec bibliothèques GPL) | binaires : https://www.gyan.dev/ffmpeg/builds/ · code source : https://ffmpeg.org/download.html (version 9.1) |
| PyTorch, torchaudio | calcul de l'IA | BSD-3-Clause | https://pytorch.org |
| Moteurs CUDA (NVIDIA), ROCm (AMD), XPU (Intel) inclus dans les paquets PyTorch | accélération par carte graphique | licences de redistribution de NVIDIA, AMD et Intel, jointes aux paquets | https://download.pytorch.org · https://repo.radeon.com |
| torch-directml | accélération DirectML | licence Microsoft jointe au paquet | https://pypi.org/project/torch-directml/ |
| Demucs 4 et modèle htdemucs_6s | séparation des instruments | MIT | https://github.com/facebookresearch/demucs |
| Apollo (K. Li, Y. Luo) et ses poids | restauration des MP3 | CC BY-SA 4.0 | https://github.com/JusperLee/Apollo |
| Qt / PySide6 | interface | LGPL-3.0 | https://www.qt.io · https://pypi.org/project/PySide6/ |
| pedalboard (Spotify) | effets audio | GPL-3.0 | https://github.com/spotify/pedalboard |
| NumPy, SciPy, soundfile, sounddevice, pyloudnorm, safetensors, huggingface_hub | calcul, fichiers, son | BSD / MIT / Apache-2.0 | PyPI |
| Microsoft Visual C++ Redistributable | runtime exigé par PyTorch | licence de redistribution Microsoft | https://aka.ms/vs/17/release/vc_redist.x64.exe |

Le texte complet de chaque licence est joint au paquet correspondant (dossier `LICENSE` de FFmpeg, fichiers
`*.dist-info/LICENSE*` des paquets Python une fois installés).
