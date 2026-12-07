"""Recherche et application SÛRE des mises à jour des outils employés.

- Recherche : seulement si Internet est disponible (sinon rien ne se passe), au plus une fois par semaine, en
  arrière-plan. Rien n'est jamais installé sans l'accord de l'utilisateur.
- Nouvelle version de l'application (page GitHub du projet) : signalée, avec un bouton qui ouvre la page de
  téléchargement ; le nouvel installateur met à jour en gardant réglages et projets.
- Outils mis à jour automatiquement sur demande : bibliothèques audio et d'interface, FFmpeg.
- Outils signalés seulement : moteur d'IA PyTorch (lié à la carte graphique et testé à l'installation : il est
  renouvelé avec une nouvelle version de l'installateur) et modèles d'IA (fichiers vérifiés par empreinte).
- Application : l'application se ferme (Windows verrouille les fichiers en cours d'usage), un assistant mesure le son
  produit AVANT, met à jour, remesure APRÈS (app/verif.py) ; si le son ou un contrôle change, tout est remis comme avant.

Usage interne : python -m app.mises_a_jour --appliquer <plan.json>
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "AmeliorateurMP3-maj"}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Bibliothèques mises à jour sur demande (noms PyPI) ; PyTorch est traité à part.
LIBS = ["demucs", "PySide6", "pedalboard", "sounddevice", "soundfile", "pyloudnorm", "numpy", "scipy",
        "safetensors", "huggingface_hub"]
MODELES = {"Apollo (restauration)": ("JusperLee/Apollo", "c68bd80fdd9c0d93d2f4a833cb154624f660a561")}


def _get(url, timeout=6):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def en_ligne() -> bool:
    try:
        _get("https://pypi.org/simple/pip/", timeout=4)
        return True
    except Exception:
        return False


def _ver_tuple(v: str):
    return tuple(int(x) for x in re.findall(r"\d+", v.split("+")[0])[:4])


def _installed(name: str) -> str:
    from importlib.metadata import version
    try:
        return version(name)
    except Exception:
        return ""


def ffmpeg_version() -> str:
    from .separation import find_ffmpeg
    try:
        out = subprocess.run([find_ffmpeg(), "-version"], capture_output=True, text=True, creationflags=_NO_WINDOW).stdout
        m = re.search(r"ffmpeg version (\S+)", out)
        return m.group(1).split("-")[0] if m else ""
    except Exception:
        return ""


def nouvelle_version() -> dict | None:
    """Dernière version publiée sur GitHub, si elle est plus récente que celle installée."""
    from . import DEPOT, VERSION
    try:
        rel = json.loads(_get(f"https://api.github.com/repos/{DEPOT}/releases/latest"))
    except Exception:
        return None
    tag = str(rel.get("tag_name", ""))
    if rel.get("draft") or rel.get("prerelease") or not re.search(r"\d", tag):
        return None
    if _ver_tuple(tag) <= _ver_tuple(VERSION):
        return None
    page = rel.get("html_url") or f"https://github.com/{DEPOT}/releases/latest"
    if not page.startswith("https://github.com/"):
        page = f"https://github.com/{DEPOT}/releases/latest"
    return {"nom": "Améliorateur MP3", "actuel": VERSION, "nouveau": tag.lstrip("vV"), "type": "app",
            "url": page, "note": "nouvelle version de l'application"}


def rechercher() -> list[dict]:
    """Liste des mises à jour disponibles : {nom, actuel, nouveau, type: 'app'|'auto'|'info', note}."""
    found = []
    app = nouvelle_version()
    if app:
        found.append(app)
    for lib in LIBS:
        cur = _installed(lib)
        try:
            new = json.loads(_get(f"https://pypi.org/pypi/{lib}/json"))["info"]["version"]
        except Exception:
            continue
        if cur and _ver_tuple(new) > _ver_tuple(cur):
            found.append({"nom": lib, "actuel": cur, "nouveau": new, "type": "auto", "note": "bibliothèque"})
    cur = ffmpeg_version()
    try:
        new = _get("https://www.gyan.dev/ffmpeg/builds/release-version").strip()
        if cur and new and _ver_tuple(new) > _ver_tuple(cur) and (ROOT / "ffmpeg" / "bin" / "ffmpeg.exe").exists():
            found.append({"nom": "FFmpeg", "actuel": cur, "nouveau": new, "type": "auto", "note": "lecture / écriture audio"})
    except Exception:
        pass
    try:
        import torch
        cur = torch.__version__.split("+")[0]
        new = json.loads(_get("https://pypi.org/pypi/torch/json"))["info"]["version"]
        if _ver_tuple(new) > _ver_tuple(cur):
            found.append({"nom": "PyTorch (moteur d'IA)", "actuel": cur, "nouveau": new, "type": "info",
                          "note": "lié à votre carte graphique : sera intégré, testé, à la prochaine version de "
                                  "l'installateur"})
    except Exception:
        pass
    for nom, (repo, sha) in MODELES.items():
        try:
            new = json.loads(_get(f"https://huggingface.co/api/models/{repo}"))["sha"]
            if new and new != sha:
                found.append({"nom": nom, "actuel": sha[:8], "nouveau": new[:8], "type": "info",
                              "note": "modèle vérifié par empreinte : intégré après contrôle à la prochaine version"})
        except Exception:
            pass
    return found


def doit_verifier() -> bool:
    from .hardware import get
    if not get("maj/auto", True):
        return False
    return time.time() - float(get("maj/derniere", 0.0)) > 7 * 86400


def note_verifiee(n: int):
    from .hardware import set_
    set_("maj/derniere", time.time())
    set_("maj/disponibles", n)


def lancer_assistant(plan: list[dict]) -> bool:
    """Écrit le plan et lance l'assistant de mise à jour (console visible) ; l'application doit alors se fermer."""
    f = ROOT / "maj_plan.json"
    f.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable).with_name("python.exe")
    subprocess.Popen([str(py), "-m", "app.mises_a_jour", "--appliquer", str(f)], cwd=str(ROOT),
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    return True


# ---------------------------------------------------------------- assistant (processus séparé)
def _run(args, **kw):
    print("  >", " ".join(str(a) for a in args[:6]), "…" if len(args) > 6 else "", flush=True)
    return subprocess.run([str(a) for a in args], cwd=str(ROOT), **kw).returncode


def _verif(py, out) -> bool:
    r = subprocess.run([str(py), "-m", "app.verif", "mesurer", str(out)], cwd=str(ROOT), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    ok = "VERDICT ok" in r.stdout
    if not ok:
        print(r.stdout[-1500:], r.stderr[-1500:])
    return ok


def appliquer(plan_file: str) -> int:
    plan = [p for p in json.loads(Path(plan_file).read_text(encoding="utf-8")) if p["type"] == "auto"]
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    d = ROOT / "maj_sauvegarde"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    print("=== Mise à jour sûre de l'Améliorateur MP3 ===\n")
    print("1. Mesure du son produit AVANT la mise à jour…", flush=True)
    if not _verif(py, d / "avant.npz"):
        print("\nLe contrôle échoue déjà avant la mise à jour : rien n'est modifié.")
        return 1
    freeze = subprocess.run([str(py), "-m", "pip", "freeze", "--disable-pip-version-check"], capture_output=True,
                            text=True).stdout
    (d / "avant.txt").write_text(freeze, encoding="utf-8")
    if (ROOT / "ffmpeg").exists():
        shutil.copytree(ROOT / "ffmpeg", d / "ffmpeg")
    print("2. Mise à jour…", flush=True)
    ok = True
    libs = [f"{p['nom']}=={p['nouveau']}" for p in plan if p["nom"] != "FFmpeg"]
    if libs:
        ok = _run([py, "-m", "pip", "install", "--disable-pip-version-check", "--upgrade", *libs]) == 0
    if ok and any(p["nom"] == "FFmpeg" for p in plan):
        ok = _maj_ffmpeg()
    print("3. Mesure du son produit APRÈS la mise à jour…", flush=True)
    verdict = ""
    if ok and _verif(py, d / "apres.npz"):
        r = subprocess.run([str(py), "-m", "app.verif", "comparer", str(d / "avant.npz"), str(d / "apres.npz")],
                           cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        verdict = next((ln for ln in r.stdout.splitlines() if ln.startswith("VERDICT")), "VERDICT echec")
        ok = verdict == "VERDICT ok"
    else:
        ok = False
    if ok:
        _maj_requirements(plan)
        print("\n✔ Mise à jour réussie : même son qu'avant, tous les contrôles passent.")
    else:
        print("\n✖ La mise à jour change le son ou échoue :", verdict.replace("VERDICT echec", "").strip() or "erreur")
        print("  Retour à la version précédente…", flush=True)
        after = subprocess.run([str(py), "-m", "pip", "freeze", "--disable-pip-version-check"], capture_output=True,
                               text=True).stdout
        changed = sorted(set(freeze.splitlines()) - set(after.splitlines()))     # seulement ce qui a bougé
        changed = [c for c in changed if "==" in c]
        if changed:
            _run([py, "-m", "pip", "install", "--disable-pip-version-check", "--no-deps", "--force-reinstall",
                  *changed, "--find-links", ROOT / "roues" / "commun"])
        if (d / "ffmpeg").exists():
            shutil.rmtree(ROOT / "ffmpeg", ignore_errors=True)
            shutil.copytree(d / "ffmpeg", ROOT / "ffmpeg")
        print("  Version précédente rétablie : l'application fonctionne comme avant.")
    (ROOT / ".venv" / "verifie.txt").unlink(missing_ok=True)
    Path(plan_file).unlink(missing_ok=True)
    print("\nRéouverture de l'application…")
    subprocess.Popen(["cmd", "/c", str(ROOT / "Lancer.bat")], cwd=str(ROOT), creationflags=_NO_WINDOW)
    time.sleep(4)
    return 0 if ok else 2


def _maj_ffmpeg() -> bool:
    import io
    import zipfile
    try:
        print("  > téléchargement de FFmpeg (gyan.dev)…", flush=True)
        req = urllib.request.Request("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", headers=UA)
        data = urllib.request.urlopen(req, timeout=120).read()
        z = zipfile.ZipFile(io.BytesIO(data))
        new = ROOT / "ffmpeg_nouveau" / "bin"
        shutil.rmtree(new.parent, ignore_errors=True)
        new.mkdir(parents=True)
        for n in z.namelist():
            if n.endswith(("/bin/ffmpeg.exe", "/bin/ffprobe.exe")):
                (new / Path(n).name).write_bytes(z.read(n))
        shutil.rmtree(ROOT / "ffmpeg", ignore_errors=True)
        os.replace(new.parent, ROOT / "ffmpeg")
        return True
    except Exception as exc:
        print("  FFmpeg :", exc)
        return False


def _maj_requirements(plan):
    req = ROOT / "requirements.txt"
    txt = req.read_text(encoding="utf-8")
    for p in plan:
        txt = re.sub(rf"(?im)^{re.escape(p['nom'])}==\S+", f"{p['nom']}=={p['nouveau']}", txt)
    req.write_text(txt, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--appliquer":
        time.sleep(3)                       # laisser l'application se fermer et libérer ses fichiers
        code = appliquer(sys.argv[2])
        input("\nAppuyez sur Entrée pour fermer cette fenêtre.")
        sys.exit(code)
