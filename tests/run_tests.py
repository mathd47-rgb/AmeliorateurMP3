"""Programme de test de l'Améliorateur MP3 : fonctionnalités, interface, stabilité, efficacité.

Utilisation :
    python tests/run_tests.py                    # test rapide avec un morceau de synthèse
    python tests/run_tests.py --complet          # endurance plus longue (~3 min de lecture)
    python tests/run_tests.py --fichier X.mp3    # utiliser un vrai morceau

Un rapport est écrit dans rapport_tests.html (et ouvert à la fin, sauf --sans-ouvrir).
La fenêtre de l'application s'ouvre pendant les tests et du son est joué : ne pas y toucher.
"""
from __future__ import annotations

import argparse
import copy
import ctypes
import datetime as dt
import html
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import time
import traceback
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from app import engine as E  # noqa: E402
from app import exporter as X  # noqa: E402
from app import separation as S  # noqa: E402

SR = E.SR
DATA = ROOT / "tests" / "data"
OK, WARN, FAIL = "OK", "ATTENTION", "ÉCHEC"


# ======================================================================
# Infrastructure
# ======================================================================
class Results:
    def __init__(self):
        self.rows = []   # (catégorie, nom, statut, détail, durée)

    def add(self, cat, name, status, detail, dur):
        self.rows.append((cat, name, status, detail, dur))
        sym = {"OK": "✔", "ATTENTION": "⚠", "ÉCHEC": "✖"}[status]
        print(f"  {sym} {name:<52} {detail}  ({dur:.1f} s)", flush=True)


R = Results()
_category = ""


def category(title):
    global _category
    _category = title
    print(f"\n=== {title} ===", flush=True)


def check(name):
    """Décorateur : exécute le test, capture assertions/erreurs.

    Le test retourne un texte (OK) ou (statut, texte). Une AssertionError donne ÉCHEC.
    """
    def deco(fn):
        t = time.perf_counter()
        try:
            out = fn()
            status, detail = (out if isinstance(out, tuple) else (OK, out or ""))
        except AssertionError as exc:
            status, detail = FAIL, str(exc) or "assertion"
        except Exception as exc:
            status, detail = FAIL, f"{type(exc).__name__} : {exc}"
            traceback.print_exc()
        R.add(_category, name, status, detail, time.perf_counter() - t)
        return fn
    return deco


def db(x):
    return 20 * np.log10(max(float(x), 1e-12))


def side_mid(x):
    m, s = (x[0] + x[1]) / 2, (x[0] - x[1]) / 2
    return float(np.sqrt(np.mean(s ** 2) / max(np.mean(m ** 2), 1e-12)))


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def ram_mb() -> float:
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(pmc)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    fn = ctypes.windll.psapi.GetProcessMemoryInfo
    fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
    fn.restype = wintypes.BOOL
    fn(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.PagefileUsage / 1e6


def ffprobe(path) -> dict:
    exe = str(Path(S.find_ffmpeg()).with_name("ffprobe.exe"))
    out = subprocess.run([exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, encoding="utf-8", creationflags=S._NO_WINDOW)
    return json.loads(out.stdout or "{}")


# ======================================================================
# Morceau de test synthétique (voix, batterie, basse, accords), 40 s
# ======================================================================
def make_test_track(path: Path, seconds=40):
    rng = np.random.default_rng(7)
    n = seconds * SR
    t = np.arange(n) / SR
    L = np.zeros(n, np.float32)
    Rr = np.zeros(n, np.float32)
    beat = 60 / 112
    # batterie : grosse caisse + charleston
    for k in range(int(seconds / beat)):
        i = int(k * beat * SR)
        seg = np.arange(min(int(0.25 * SR), n - i)) / SR
        kick = np.sin(2 * np.pi * (50 + 80 * np.exp(-seg * 30)) * seg) * np.exp(-seg * 12) * 0.6
        L[i:i + len(seg)] += kick
        Rr[i:i + len(seg)] += kick
        j = int((k + 0.5) * beat * SR)
        if j < n:
            m = min(int(0.05 * SR), n - j)
            hat = rng.standard_normal(m) * np.exp(-np.arange(m) / SR * 80) * 0.15
            hat = np.diff(hat, prepend=0)
            L[j:j + m] += hat * 0.8
            Rr[j:j + m] += hat * 1.2
    # basse + accords
    roots = [55.0, 43.65, 49.0, 41.2]
    bar = beat * 4
    for b in range(int(seconds / bar) + 1):
        i0, i1 = int(b * bar * SR), min(int((b + 1) * bar * SR), n)
        if i0 >= n:
            break
        tt = t[i0:i1] - t[i0]
        f = roots[b % 4]
        env = np.minimum(1, tt * 20) * np.exp(-tt * 0.6)
        bass = (np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(4 * np.pi * f * tt)) * env * 0.35
        L[i0:i1] += bass
        Rr[i0:i1] += bass
        for k2, ratio in enumerate((4, 5, 6)):
            fr = f * 4 * ratio / 4
            tone = np.sign(np.sin(2 * np.pi * fr * tt)) * 0.03 * env
            pan = (k2 - 1) * 0.6
            L[i0:i1] += tone * (1 - pan) / 2 * 1.5
            Rr[i0:i1] += tone * (1 + pan) / 2 * 1.5
    # « voix » : sinus avec vibrato et formant, au centre
    melody = [220, 247, 262, 294, 262, 247, 220, 196]
    for k in range(int(seconds / beat / 2)):
        i0, i1 = int(k * 2 * beat * SR), min(int((k * 2 + 1.6) * beat * SR), n)
        if i0 >= n:
            break
        tt = t[i0:i1] - t[i0]
        f = melody[k % len(melody)] * (1 + 0.01 * np.sin(2 * np.pi * 5.5 * tt))
        ph = 2 * np.pi * np.cumsum(f) / SR
        v = (np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.25 * np.sin(3 * ph)) * np.minimum(1, tt * 10) * 0.18
        L[i0:i1] += v
        Rr[i0:i1] += v
    audio = np.stack([L, Rr])
    audio /= np.max(np.abs(audio)) / 0.9
    wav = path.with_suffix(".wav")
    sf.write(wav, audio.T, SR)
    subprocess.run([S.find_ffmpeg(), "-y", "-v", "error", "-i", str(wav), "-c:a", "libmp3lame", "-b:a", "192k",
                    "-metadata", "title=Piste de test", "-metadata", "artist=Améliorateur MP3",
                    "-id3v2_version", "3", str(path)], check=True, creationflags=S._NO_WINDOW)
    wav.unlink()


# ======================================================================
# Programme principal
# ======================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--complet", action="store_true", help="endurance longue")
    ap.add_argument("--fichier", help="morceau réel à utiliser")
    ap.add_argument("--sans-ouvrir", action="store_true")
    args = ap.parse_args()
    endurance_s = 180 if args.complet else 30
    t_start = time.perf_counter()

    print("Améliorateur MP3 — programme de test")
    print("La fenêtre de l'application va s'ouvrir et jouer du son : ne pas y toucher.\n")

    DATA.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="ameliorateur_tests_"))
    src = Path(args.fichier) if args.fichier else DATA / "piste_test.mp3"
    if not args.fichier and not src.exists():
        print("Création du morceau de test synthétique…")
        make_test_track(src)
    corrupt = DATA / "fichier_corrompu.mp3"
    corrupt.write_bytes(b"ID3" + bytes(random.Random(3).randrange(256) for _ in range(5000)))
    ctx = {}

    # ------------------------------------------------------------------
    category("1. Environnement")

    @check("FFmpeg disponible")
    def _():
        return S.find_ffmpeg()

    @check("Carte graphique utilisée pour l'IA")
    def _():
        import torch
        if not torch.cuda.is_available():
            return WARN, "pas de GPU NVIDIA : la séparation sera lente"
        return f"{torch.cuda.get_device_name(0)} (PyTorch {torch.__version__})"

    @check("Sortie audio disponible")
    def _():
        import sounddevice as sd
        d = sd.query_devices(kind="output")
        return d["name"]

    # ------------------------------------------------------------------
    category("2. Fonctionnalités (traitement du son)")

    @check("Décodage du MP3")
    def _():
        a = S.decode(src)
        info = ffprobe(src)
        dur = float(info["format"]["duration"])
        assert a.shape[0] == 2 and a.dtype == np.float32, f"forme {a.shape} {a.dtype}"
        assert abs(a.shape[1] / SR - dur) < 0.15, f"durée {a.shape[1]/SR:.2f}s vs {dur:.2f}s"
        ctx["dur"] = dur
        return f"{dur:.1f} s, stéréo 44,1 kHz"

    @check("Séparation en instruments")
    def _():
        # vider le cache de ce fichier pour mesurer une vraie séparation
        key = S._file_key(src)
        import shutil
        shutil.rmtree(S.CACHE_DIR / key, ignore_errors=True)
        t = time.perf_counter()
        orig, stems = S.separate(src, restore=False)
        ctx["sep_s"] = time.perf_counter() - t
        ctx["orig"], ctx["stems"] = orig, stems
        assert len(stems) == 6, f"{len(stems)} pistes"
        lens = {v.shape for v in stems.values()}
        assert len(lens) == 1, f"longueurs différentes {lens}"
        return f"{', '.join(S.STEM_LABELS[k] for k in stems)}"

    @check("Somme des pistes = original (rien ne se perd)")
    def _():
        orig, stems = ctx["orig"], ctx["stems"]
        n = next(iter(stems.values())).shape[1]
        err = db(np.sqrt(np.mean((sum(stems.values()) - orig[:, :n]) ** 2)) / np.sqrt(np.mean(orig ** 2)))
        assert err < -90, f"écart {err:.1f} dB"
        return f"écart {err:.0f} dB"

    @check("Cache : réouverture rapide et identique")
    def _():
        t = time.perf_counter()
        orig2, stems2 = S.separate(src, restore=False)
        dt_ = time.perf_counter() - t
        diff = max(float(np.max(np.abs(stems2[k] - ctx["stems"][k]))) for k in stems2)
        assert diff < 1e-4, f"pistes différentes ({diff:.2e})"
        assert dt_ < 15, f"{dt_:.1f} s"
        return f"{dt_:.1f} s"

    stems = ctx.get("stems")
    orig = ctx.get("orig")
    if stems is None:
        print("\nSéparation impossible : arrêt des tests.")
        return finish(args, t_start, tmp)
    n = next(iter(stems.values())).shape[1]
    seg = slice(int(min(5, ctx["dur"] / 4) * SR), int(min(35, ctx["dur"]) * SR))
    small = {k: v[:, seg] for k, v in stems.items()}
    orig_seg = orig[:, seg]
    ref = X.lufs(orig)

    def rendered(preset, t=1.0, final=True, match=True):
        p = E.make_params(list(stems), "Neutre", ref_lufs=ref)
        E.blend_preset(p, preset, t)
        if match:
            p["match_gain"], p["a_gain"] = X.compute_match_gain(orig_seg, small, p)
        return p, E.render(small, p, final=final)

    @check("Préréglage Neutre = original")
    def _():
        p = E.make_params(list(stems), "Neutre", ref_lufs=ref)
        y = E.render(small, p, final=False)
        err = db(np.sqrt(np.mean((y - orig_seg) ** 2)) / np.sqrt(np.mean(orig_seg ** 2)))
        assert err < -50, f"écart {err:.1f} dB"
        return f"écart {err:.0f} dB"

    @check("Élargissement stéréo : Original < Naturel < Immersif")
    def _():
        w0 = side_mid(orig_seg)
        w1 = side_mid(rendered("Naturel")[1])
        w2 = side_mid(rendered("Large / immersif")[1])
        assert w0 < w1 < w2, f"{w0:.2f} / {w1:.2f} / {w2:.2f}"
        return f"largeur {w0*100:.0f} % → {w1*100:.0f} % → {w2*100:.0f} %"

    @check("Compatibilité mono (enceinte unique)")
    def _():
        out = []
        for name, limit in (("Naturel", 1.5), ("Large / immersif", 2.5)):
            p, y = rendered(name)
            mono_y = np.repeat(((y[0] + y[1]) / 2)[None], 2, 0)
            mono_o = np.repeat(((orig_seg[0] + orig_seg[1]) / 2)[None], 2, 0) * p["a_gain"]
            loss = X.lufs(mono_o) - X.lufs(mono_y)
            assert loss < limit, f"{name} : perte mono {loss:.1f} dB"
            out.append(f"{name.split(' ')[0]} {loss:+.1f} dB")
        return "perte : " + ", ".join(out)

    @check("La basse reste centrée")
    def _():
        p = E.make_params(list(stems), "Naturel", ref_lufs=ref)
        only = {k: (v if k == "bass" else np.zeros_like(v)) for k, v in small.items()}
        y = E.render(only, p, final=False)
        w = side_mid(y)
        assert w < 0.05, f"largeur basse {w:.2f}"
        return f"largeur basse {w*100:.1f} %"

    @check("A/B joués au même volume perçu")
    def _():
        worst = 0
        for name in ("Neutre", "Naturel", "Large / immersif"):
            p, y = rendered(name)
            diff = abs(X.lufs(y) - X.lufs(orig_seg * p["a_gain"]))
            worst = max(worst, diff)
        assert worst < 0.6, f"écart {worst:.2f} dB"
        return f"écart max {worst:.2f} dB"

    @check("Crêtes plafonnées à −1 dBFS")
    def _():
        p, y = rendered("Large / immersif", 1.5)
        pk = db(np.max(np.abs(y)))
        assert pk <= -0.99, f"crête {pk:.2f} dBFS"
        return f"crête {pk:.2f} dBFS"

    @check("Lecture par petits blocs = export")
    def _():
        p = E.make_params(list(stems), "Naturel", ref_lufs=ref)
        a = E.render(small, p, block=4096)
        b = E.render(small, p, block=65536)
        d = float(np.max(np.abs(a - b)))
        assert d < 1e-5, f"écart {d:.2e}"
        return f"écart {d:.1e}"

    @check("Intensité : 0 % = neutre, limites respectées à 150 %")
    def _():
        p = E.make_params(list(stems), "Neutre")
        neutral = copy.deepcopy(p)
        E.blend_preset(p, "Large / immersif", 0.0)
        assert p["stems"] == neutral["stems"], "0 % différent du neutre"
        E.blend_preset(p, "Large / immersif", 1.5)
        for sp in p["stems"].values():
            for k, (lo, hi) in E._LIMITS.items():
                if k in sp:
                    assert lo <= sp[k] <= hi, f"{k}={sp[k]}"
        return "ok"

    @check("Export MP3 320 kbps (tags et durée conservés)")
    def _():
        out = tmp / "export.mp3"
        p = E.make_params(list(stems), "Naturel", ref_lufs=ref)
        t = time.perf_counter()
        X.export(src, out, orig, stems, p)
        ctx["export_s"] = time.perf_counter() - t
        info = ffprobe(out)
        st = info["streams"][0]
        dur = float(info["format"]["duration"])
        tags = {k.lower(): v for k, v in info["format"].get("tags", {}).items()}
        src_tags = {k.lower(): v for k, v in ffprobe(src)["format"].get("tags", {}).items()}
        assert st["codec_name"] == "mp3", st["codec_name"]
        assert abs(int(st["bit_rate"]) - 320000) < 5000, st["bit_rate"]
        assert abs(dur - ctx["dur"]) < 0.2, f"durée {dur:.2f}"
        if "title" in src_tags:
            assert tags.get("title") == src_tags["title"], f"titre perdu ({tags.get('title')})"
        a = S.decode(out)
        pk = db(np.max(np.abs(a)))
        assert pk < 0, f"saturation {pk:.2f} dBFS"
        return f"{dur:.1f} s, 320 kbps, titre « {tags.get('title', '—')} », crête {pk:.1f} dBFS"

    @check("Export FLAC sans perte")
    def _():
        out = tmp / "export.flac"
        p = E.make_params(list(stems), "Large / immersif", ref_lufs=ref)
        X.export(src, out, orig, stems, p, target_lufs=-14.0)
        info = sf.info(out)
        y, _ = sf.read(out, dtype="float32")
        lu = X.lufs(y.T)
        assert info.format == "FLAC" and info.samplerate == SR and info.channels == 2
        assert abs(lu + 14) < 1.0, f"volume {lu:.1f} LUFS au lieu de −14"
        return f"{info.duration:.1f} s, {lu:.1f} LUFS"

    @check("Fichier corrompu : erreur claire, pas de plantage")
    def _():
        try:
            S.decode(corrupt)
        except RuntimeError as exc:
            return f"message : « {str(exc).splitlines()[0][:50]} »"
        raise AssertionError("aucune erreur levée")

    # ------------------------------------------------------------------
    category("3. Interface")
    os.environ.pop("QT_QPA_PLATFORM", None)
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMessageBox, QTableWidget

    import app.player as P
    from app.theme import STYLE

    errors = []
    QMessageBox.critical = staticmethod(lambda *a, **k: errors.append(a[2]))
    # pas de question bloquante pendant les tests (« enregistrer ? », « restaurer ? »)
    answers = {"question": QMessageBox.Discard}
    QMessageBox.question = staticmethod(lambda *a, **k: answers["question"])
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    gui_out = tmp / "export_gui.mp3"
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(gui_out), ""))

    orig_cb = P.Player._callback

    def timed_cb(self, *a):
        t = time.perf_counter()
        orig_cb(self, *a)
        self.max_cb_ms = max(self.max_cb_ms, (time.perf_counter() - t) * 1000)
    P.Player._callback = timed_cb

    t0 = time.perf_counter()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    import app.main as M
    w = M.MainWindow()
    w.show()
    app.processEvents()
    ctx["startup_s"] = time.perf_counter() - t0

    def focus_window():
        """Les raccourcis clavier n'agissent que si la fenêtre est au premier plan."""
        w.raise_()
        w.activateWindow()
        if QApplication.activeWindow() is not w and hasattr(QApplication, "setActiveWindow"):
            QApplication.setActiveWindow(w)
        app.processEvents()
    focus_window()

    def pump(sec):
        t = time.time()
        while time.time() - t < sec:
            app.processEvents()
            time.sleep(0.003)

    def wait(cond, timeout):
        t = time.time()
        while not cond() and time.time() - t < timeout:
            pump(0.02)
        return cond()

    @check("Fenêtre ouverte, écran d'accueil")
    def _():
        assert w.isVisible() and w.stage.mode == "empty"
        assert not w.play_btn.isEnabled(), "lecture active sans morceau"
        return f"ouverte en {ctx['startup_s']:.1f} s"

    @check("Chargement d'un morceau")
    def _():
        w.load_file(str(src))
        assert w.stage.mode == "loading", "pas d'animation de chargement"
        assert wait(lambda: w.params is not None, 120), "trop long"
        assert wait(lambda: "a_gain" in w.params, 30), "volume A/B non calculé"
        assert len(w.stage._text_w) == 6 and len(w.stem_sliders) == 30
        return f"6 bulles, 30 réglages, {w.status_lbl.text()}"

    @check("Lecture en temps réel")
    def _():
        w._seek_frac(0.1)
        w.toggle_play()
        pump(0.5)
        p0, t = w.player.pos, time.perf_counter()
        pump(2.0)
        speed = (w.player.pos - p0) / SR / (time.perf_counter() - t)
        assert 0.9 < speed < 1.1, f"vitesse x{speed:.2f}"
        assert w.stage.energy > 0.01, "animation inerte"
        return f"vitesse x{speed:.2f}, animation active"

    @check("Bouton Lecture / Pause (et touche Espace)")
    def _():
        focus_window()
        assert w.play_big.isVisible() and w.play_big.isEnabled(), "bouton absent ou inactif"
        assert w.player.playing
        QTest.mouseClick(w.play_big, Qt.LeftButton)
        pump(0.2)
        assert not w.player.playing, "pause sans effet"
        assert "Lecture" in w.play_big.text(), f"libellé « {w.play_big.text()} »"
        p0 = w.player.pos
        pump(0.5)
        assert w.player.pos == p0, "la lecture continue en pause"
        QTest.mouseClick(w.play_big, Qt.LeftButton)
        pump(0.2)
        assert w.player.playing and "Pause" in w.play_big.text(), "reprise sans effet"
        QTest.keyClick(w, Qt.Key_Space)
        pump(0.1)
        assert not w.player.playing, "Espace sans effet"
        QTest.mouseClick(w.play_btn, Qt.LeftButton)
        pump(0.2)
        assert w.player.playing and "Pause" in w.play_big.text(), "les deux boutons ne sont pas synchronisés"
        return "pause, reprise, Espace et bouton rond synchronisés"

    @check("Bascule A/B (bouton et touche Tab)")
    def _():
        focus_window()
        QTest.keyClick(w, Qt.Key_Tab)
        pump(0.2)
        assert not w.player.mode_b and not w.stage.mode_b, "Tab sans effet"
        QTest.mouseClick(w.ab, Qt.LeftButton)
        pump(0.2)
        assert w.player.mode_b, "clic sans effet"
        return "ok"

    @check("Cartes d'ambiance et intensité")
    def _():
        QTest.mouseClick(w.cards["Large / immersif"], Qt.LeftButton)
        assert w.params["stems"]["guitar"]["pan"] == -0.5
        w.int_slider.setValue(50)
        assert abs(w.params["stems"]["guitar"]["pan"] + 0.25) < 1e-6
        w.int_slider.setValue(100)
        return "ok"

    @check("Glisser une bulle à la souris")
    def _():
        pump(0.1)
        rect = w.stage._rects["vocals"]
        start = rect.center().toPoint()
        end = QPoint(int(w.stage._stage().center().x() - w.stage._stage().width() * 0.2), start.y())
        QTest.mousePress(w.stage, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(w.stage, end)
        QTest.mouseRelease(w.stage, Qt.LeftButton, Qt.NoModifier, end)
        pan = w.params["stems"]["vocals"]["pan"]
        assert -0.6 < pan < -0.4, f"pan {pan:.2f}"
        assert w.stem_sliders[("vocals", "pan")][0].value() == round(pan * 100), "réglage avancé non synchronisé"
        assert w.custom, "pas passé en personnalisé"
        return f"voix placée à {pan:+.2f}"

    @check("Molette sur une bulle = largeur ; double-clic = recentrer")
    def _():
        pump(0.1)
        c = w.stage._rects["drums"].center()
        before = w.params["stems"]["drums"]["largeur"]
        ev = QWheelEvent(c, w.stage.mapToGlobal(c), QPoint(), QPoint(0, 240), Qt.NoButton, Qt.NoModifier,
                         Qt.NoScrollPhase, False)
        QApplication.sendEvent(w.stage, ev)
        after = w.params["stems"]["drums"]["largeur"]
        assert abs(after - before - 0.2) < 1e-6, f"{before:.2f} → {after:.2f}"
        pump(0.1)
        cv = w.stage._rects["vocals"].center().toPoint()
        QTest.mouseDClick(w.stage, Qt.LeftButton, Qt.NoModifier, cv)
        assert w.params["stems"]["vocals"]["pan"] == 0.0, "pas recentré"
        return f"largeur batterie {before:.2f} → {after:.2f}"

    @check("Navigation dans le morceau (forme d'onde, flèches)")
    def _():
        r = w.wave.rect()
        x = int(52 + (r.width() - 104) * 0.5)
        QTest.mouseClick(w.wave, Qt.LeftButton, Qt.NoModifier, QPoint(x, r.height() // 2))
        pump(0.3)
        frac = w.player.pos / w.player.length
        assert 0.45 < frac < 0.6, f"position {frac:.2f}"
        p0 = w.player.pos
        focus_window()
        QTest.keyClick(w, Qt.Key_Right)
        assert w.player.pos > p0 + 4 * SR, "flèche droite sans effet"
        return f"saut à {frac*100:.0f} %"

    @check("Panneau de réglages avancés")
    def _():
        h0 = w.height()
        w._toggle_advanced()
        pump(0.2)
        assert w.adv_card.isVisible() and w.adv.height() >= 250, f"panneau {w.adv.height()} px"
        w._toggle_advanced()
        pump(0.2)
        assert not w.adv_card.isVisible()
        return f"fenêtre {h0} → +{w.adv.height()} px"

    @check("Export depuis l'interface")
    def _():
        w.do_export(".mp3")
        assert wait(lambda: gui_out.exists() and w.export_btn.isEnabled(), 120), "trop long"
        assert "Exporté" in w.status_lbl.text(), w.status_lbl.text()
        return gui_out.name

    # ------------------------------------------------------------------
    category("3b. Studio : édition")
    from app.studio import mastering as MS
    from app.studio import sounds as SND
    from app.studio import voice as V
    from app.studio.engine import bounce_tracks, mixdown
    from app.studio.model import Project
    st = w.studio

    @check("Envoyer le morceau amélioré vers le Studio")
    def _():
        w.player.pause()
        w.send_to_studio()
        assert wait(lambda: w.tabs.currentIndex() == 1 and not st.project.is_empty(), 60), "pas reçu"
        assert w.player.playing is False, "l'autre lecteur joue encore"
        c = st.project.tracks[0].clips[0]
        return f"piste « {st.project.tracks[0].name} », {c.length / SR:.1f} s"

    @check("Bibliothèque : 24 sons générés")
    def _():
        names = SND.names()
        for nm in names:
            a = SND.get(nm)
            assert a.shape[0] == 2 and a.shape[1] > 1000 and np.isfinite(a).all(), nm
        return f"{len(names)} sons valides"

    @check("Ajouter des sons sur la ligne de temps")
    def _():
        n0 = len(st.project.tracks)
        st.add_sound("Boucle batterie 120 BPM", None, 0)
        st.add_sound("Montée (riser)", st.project.tracks[-1].id, 4 * SR)
        t = st.project.tracks[-1]
        assert len(st.project.tracks) == n0 + 1 and len(t.clips) == 2, "pistes/clips inattendus"
        assert t.clips[1].pos == 4 * SR
        return f"{len(st.project.tracks)} pistes"

    @check("Couper, raccourcir, déplacer, fondus (modèle)")
    def _():
        pr = Project()
        src = pr.add_source(np.random.default_rng(0).standard_normal((2, 10 * SR)).astype(np.float32) * 0.1, "x")
        t = pr.add_track()
        c = pr.add_clip(t, src, 0)
        right = pr.split_clip(c.id, 4 * SR)
        assert c.length == 4 * SR and right.pos == 4 * SR and right.start == 4 * SR, "coupe"
        pr.trim_clip(right.id, "left", 5 * SR)
        assert right.pos == 5 * SR and right.start == 5 * SR and right.end == 10 * SR, "raccourci gauche"
        pr.trim_clip(right.id, "right", 8 * SR)
        assert right.end == 8 * SR, "raccourci droit"
        pr.move_clip(right.id, 6 * SR)
        assert right.pos == 6 * SR and right.start == 5 * SR, "déplacement"
        pr.set_fade(c.id, "in", SR)
        y = pr.render(0, SR)
        assert abs(y[0, 10]) < abs(y[0, SR - 10]) + 0.5 and np.max(np.abs(y[:, :100])) < 0.01, "fondu"
        # le rendu d'un morceau déplacé correspond bien à la source
        y = pr.render(6 * SR, SR)
        assert np.allclose(y, src.audio[:, 5 * SR:6 * SR], atol=1e-6), "contenu après déplacement"
        return "ok"

    @check("Annuler / rétablir (20 opérations)")
    def _():
        pr = Project()
        src = pr.add_source(np.zeros((2, 5 * SR), np.float32), "x")
        t = pr.add_track()
        pr.add_clip(t, src, 0)
        states = []
        rng = random.Random(4)
        for _ in range(20):
            states.append(copy.deepcopy([[(c.pos, c.start, c.length) for c in tr.clips] for tr in pr.tracks]))
            cl = rng.choice([c for tr in pr.tracks for c in tr.clips])
            op = rng.randrange(3)
            if op == 0:
                pr.split_clip(cl.id, cl.pos + cl.length // 2)
            elif op == 1:
                pr.duplicate_clip(cl.id)
            else:
                pr.checkpoint()
                pr.move_clip(cl.id, cl.pos + SR)
        for s in reversed(states):
            pr.undo()
            assert [[(c.pos, c.start, c.length) for c in tr.clips] for tr in pr.tracks] == s, "état différent"
        for _ in range(20):
            pr.redo()
        assert not pr.can_redo()
        return "20 annulations exactes"

    @check("Retirer une plage (raccourcir un morceau)")
    def _():
        pr = Project()
        audio = np.tile(np.arange(10 * SR, dtype=np.float32) / (10 * SR), (2, 1))
        src = pr.add_source(audio, "rampe")
        pr.add_clip(pr.add_track(), src, 0)
        pr.remove_range(3 * SR, 5 * SR)
        assert pr.duration() == 8 * SR, f"durée {pr.duration() / SR}"
        y = pr.render(0, 8 * SR)
        assert np.allclose(y[:, 3 * SR], audio[:, 5 * SR], atol=1e-6), "raccord incorrect"
        return "10 s → 8 s, raccord exact"

    @check("Fusionner des pistes (effets compris)")
    def _():
        pr = Project()
        a = pr.add_source(np.full((2, SR), 0.1, np.float32), "a")
        b = pr.add_source(np.full((2, SR), 0.2, np.float32), "b")
        t1, t2 = pr.add_track(), pr.add_track()
        pr.add_clip(t1, a, 0)
        pr.add_clip(t2, b, SR // 2)
        new = bounce_tracks(pr, [t1.id, t2.id])
        assert len(pr.tracks) == 1 and new.clips[0].length >= int(1.5 * SR), "fusion"
        y = pr.render(0, int(1.5 * SR))
        assert abs(y[0, SR // 4] - 0.1) < 1e-3 and abs(y[0, int(0.75 * SR)] - 0.3) < 1e-3, "mélange"
        pr.undo()
        assert len(pr.tracks) == 2, "annulation de la fusion"
        return "2 pistes → 1, annulable"

    @check("Interface Studio : couper au clavier, glisser, raccourcir à la souris")
    def _():
        st.player.pause()
        t = st.project.tracks[-1]
        st.timeline.sel_track = t.id
        st.timeline.zoom_to_fit()
        pump(0.3)
        c = t.clips[0]
        st.seek(c.pos + c.length // 2)
        n0 = len(t.clips)
        focus_window()
        st.timeline.setFocus()
        QTest.keyClick(st.timeline, Qt.Key_S)
        pump(0.1)
        assert len(t.clips) == n0 + 1, "S n'a pas coupé"
        QTest.keyClick(st.timeline, Qt.Key_Z, Qt.ControlModifier)
        pump(0.1)
        t = st.project.track(t.id)
        assert len(t.clips) == n0, "Ctrl+Z n'a pas annulé"
        row = st.project.tracks.index(t)
        c = t.clips[0]
        r = st.timeline.clip_rect(row, c)
        p0 = QPoint(int(r.center().x()), int(r.center().y()))
        p1 = QPoint(p0.x() + 60, p0.y())
        pos_before = c.pos
        QTest.mousePress(st.timeline, Qt.LeftButton, Qt.ShiftModifier, p0)
        QTest.mouseMove(st.timeline, p1)
        QTest.mouseRelease(st.timeline, Qt.LeftButton, Qt.ShiftModifier, p1)
        _, c2 = st.project.find_clip(c.id)
        expected = 60 / st.timeline.pps * SR
        moved = c2.pos - pos_before
        snap_tol = 10 / st.timeline.pps * SR          # l'aimant peut décaler de quelques pixels
        assert moved > 0 and abs(moved - expected) <= snap_tol, \
            f"déplacé de {moved / SR:.2f} s au lieu de {expected / SR:.2f} s"
        r = st.timeline.clip_rect(row, c2)
        edge = QPoint(int(r.right() - 3), int(r.center().y()))
        L0 = c2.length
        QTest.mousePress(st.timeline, Qt.LeftButton, Qt.ShiftModifier, edge)
        QTest.mouseMove(st.timeline, QPoint(edge.x() - 40, edge.y()))
        QTest.mouseRelease(st.timeline, Qt.LeftButton, Qt.ShiftModifier, QPoint(edge.x() - 40, edge.y()))
        _, c3 = st.project.find_clip(c.id)
        assert c3.length < L0, "bord non raccourci"
        return f"déplacé de {moved / SR:+.2f} s, raccourci de {(L0 - c3.length) / SR:.2f} s"

    @check("Lecture du Studio (mixage + effets + mastering en direct)")
    def _():
        st.seek(0)
        st.toggle_play()
        pump(0.5)
        p0, t = st.player.pos, time.perf_counter()
        pump(2)
        speed = (st.player.pos - p0) / SR / (time.perf_counter() - t)
        st.toggle_play()
        assert st.player.error is None, st.player.error
        assert 0.9 < speed < 1.1, f"vitesse x{speed:.2f}"
        return f"vitesse x{speed:.2f}"

    # ------------------------------------------------------------------
    category("3c. Voix : autotune et effets")
    sig = []
    for f in (220 * 2 ** (0.4 / 12), 246.94 * 2 ** (-0.3 / 12), 261.63 * 2 ** (0.45 / 12)):
        tt = np.arange(SR) / SR
        ph = 2 * np.pi * np.cumsum(f * (1 + 0.004 * np.sin(2 * np.pi * 5 * tt))) / SR
        sig.append(sum(np.sin(k * ph) / k for k in range(1, 12)) * np.minimum(1, tt / 0.03) * np.minimum(1, (1 - tt) / 0.03))
        sig.append(np.zeros(SR // 6))
    voice = np.concatenate(sig) * 0.3
    voice2 = np.stack([voice, voice]).astype(np.float32)

    def cents(f0):
        v = f0[f0 > 0]
        m = 69 + 12 * np.log2(v / 440)
        return float(np.median(np.abs(m - np.round(m)) * 100))

    @check("Autotune : voix fausse ramenée sur les notes justes")
    def _():
        before = cents(V.detect_pitch(voice))
        t = time.perf_counter()
        y = V.autotune(voice2, 0, "Chromatique (toutes les notes)", 1.0, 0.0)
        ctx["autotune_x"] = (voice2.shape[1] / SR) / (time.perf_counter() - t)
        after = cents(V.detect_pitch(y.mean(0)))
        lvl = db(np.sqrt(np.mean(y ** 2)) / np.sqrt(np.mean(voice2 ** 2)))
        assert after < 10 and before > 25, f"{before:.0f} → {after:.0f} cents"
        assert abs(lvl) < 1.5 and y.shape == voice2.shape, f"niveau {lvl:+.1f} dB"
        return f"écart aux notes {before:.0f} → {after:.0f} centièmes de ton"

    @check("Transposition sans effet « voix de souris »")
    def _():
        y = V.autotune(voice2, amount=0.0, transpose=5.0)
        f0, f1 = V.detect_pitch(voice), V.detect_pitch(y.mean(0))
        n = min(len(f0), len(f1))
        mask = (f0[:n] > 0) & (f1[:n] > 0)
        r = float(np.median(f1[:n][mask] / f0[:n][mask]))
        assert abs(r - 2 ** (5 / 12)) < 0.02, f"rapport {r:.3f}"
        assert y.shape == voice2.shape, "durée modifiée"
        return f"+5 demi-tons mesuré à {12 * np.log2(r):+.2f}, durée inchangée"

    @check("Détection automatique de la tonalité")
    def _():
        from app.studio.panel import detect_key
        notes = [261.63, 293.66, 329.63, 349.23, 392.0, 440.0, 493.88, 523.25] * 2   # gamme de Do majeur
        parts = []
        for f in notes:
            tt = np.arange(int(0.3 * SR)) / SR
            parts.append(sum(np.sin(2 * np.pi * f * k * tt) / k for k in range(1, 6)) * 0.3)
        k, s = detect_key(np.concatenate(parts))
        assert (k, s) in ((0, "Majeure"), (9, "Mineure")), f"{V.NOTES[k]} {s}"
        return f"{V.NOTES[k]} {s.lower()}"

    @check("Effets de voix : 9 préréglages, sans saturation")
    def _():
        out = []
        for name in V.VOICE_PRESETS:
            fx = V.TrackFX()
            p = V.preset_fx(name)
            y = np.concatenate([fx.process(voice2[:, i:i + 4096], p) for i in range(0, voice2.shape[1] - 4096, 4096)],
                               axis=1)
            assert np.isfinite(y).all(), name
            pk = float(np.max(np.abs(y)))
            assert pk < 4, f"{name} : crête {pk:.1f}"
            out.append(name)
        return f"{len(out)} préréglages valides"

    @check("Appliquer l'autotune depuis l'interface (et l'annuler)")
    def _():
        audio = np.pad(voice2, ((0, 0), (0, SR)))
        st.add_audio(audio, "Voix test")
        t = st.project.tracks[-1]
        st.timeline.sel_track = t.id
        st._refresh()
        src0 = t.clips[0].source
        st.at_key.setCurrentIndex(0)                       # tonalité automatique
        st.at_scale.setCurrentText("Chromatique (toutes les notes)")
        st.apply_autotune()
        assert wait(lambda: st.project.track(t.id).clips[0].source != src0, 60), "pas appliqué"
        st.undo()
        assert st.project.track(t.id).clips[0].source == src0, "annulation impossible"
        return "appliqué puis annulé"

    # ------------------------------------------------------------------
    category("3d. Mastering")
    full = mixdown(st.project, tail=False)

    @check("Remastering automatique : analyse et réglages raisonnables")
    def _():
        p, a = MS.auto_params(full)
        assert -3 <= p["chaleur"] <= 3 and -3 <= p["clarte"] <= 4 and 0.9 <= p["largeur"] <= 1.3
        return (f"chaleur {p['chaleur']:+.1f} dB, clarté {p['clarte']:+.1f} dB, punch {p['punch']*100:.0f} %, "
                f"largeur {p['largeur']*100:.0f} %")

    @check("Volume cible atteint et crête réelle ≤ −1 dBTP (toutes les cibles)")
    def _():
        from app.hifi import true_peak_db
        out, extreme_gap = [], []
        for name, target in MS.TARGETS.items():
            p = copy.deepcopy(MS.DEFAULT)
            p["cible"] = target
            p["gain"], before, final = MS.compute_gain(full, p)
            y = MS.render(MS.excerpt(full), p)
            lu, tp = MS.lufs(y), true_peak_db(y)
            assert tp <= -0.99, f"{name} : crête réelle {tp:.2f} dBTP"
            if target >= -10:
                # cibles extrêmes : atteignables seulement si la musique le permet sans distorsion
                if abs(lu - target) >= 1.0:
                    extreme_gap.append(f"{target:.0f}→{lu:.1f}")
            else:
                assert abs(lu - target) < 1.0, f"{name} : {lu:.1f} LUFS"
            out.append(f"{target:.0f}→{lu:.1f}")
        msg = "LUFS " + ", ".join(out) + " · crête réelle conforme partout"
        if extreme_gap:
            return WARN, msg + f" (cibles extrêmes limitées sans distorsion : {', '.join(extreme_gap)})"
        return msg

    @check("Avant / Après à volume égal")
    def _():
        p = copy.deepcopy(MS.DEFAULT)
        p["gain"], before, final = MS.compute_gain(full, p)
        ex = MS.excerpt(full)
        diff = abs(MS.lufs(ex * before) - MS.lufs(MS.render(ex, p)))
        assert diff < 0.6, f"écart {diff:.2f} dB"
        return f"écart {diff:.2f} dB"

    @check("Export du Studio (mastering inclus)")
    def _():
        from app.formats import write_audio
        p = copy.deepcopy(st.master_params)
        p["gain"], _, _ = MS.compute_gain(full, p)
        y = MS.render(full, p)
        out = write_audio(y, tmp / "studio.flac", "flac")
        back = S.decode(out)
        lu = X.lufs(back)
        assert abs(back.shape[1] - y.shape[1]) < SR // 10 and abs(lu - p["cible"]) < 1.0, f"{lu:.1f} LUFS"
        return f"{back.shape[1] / SR:.1f} s à {lu:.1f} LUFS"

    # ------------------------------------------------------------------
    category("3e. Formats d'export")
    from app.formats import FORMATS, write_audio

    @check(f"Les {len(FORMATS)} formats s'encodent et se relisent")
    def _():
        clip = orig[:, :5 * SR]
        bad = []
        for f in FORMATS:
            try:
                out = write_audio(clip, tmp / f"fmt_{f.key}{f.ext}", f.key, tags_from=src)
                back = S.decode(out)
                if abs(back.shape[1] / SR - 5.0) > 0.4 or not np.isfinite(back).all():
                    bad.append(f"{f.label} (durée {back.shape[1]/SR:.2f})")
            except Exception as exc:
                bad.append(f"{f.label} : {str(exc)[:60]}")
        assert not bad, "; ".join(bad)
        return ", ".join(sorted({f.group for f in FORMATS}))

    @check("Formats sans perte : contenu identique (bit à bit à 24 bits près)")
    def _():
        # extrait dont la crête réelle respecte déjà la norme : l'export ne doit RIEN modifier
        from app.hifi import true_peak_db
        clip = (orig[:, :3 * SR] * 0.5).astype(np.float32)
        assert true_peak_db(clip) < -1.0
        # erreur maximale tolérée : quantification 16 bits ≈ −90 dB, 24 bits ≈ −140 dB, flottant ≈ 0
        tolerance = {"wav24": -130, "flac": -130, "wavpack": -130, "wav32": -140, "alac": -85, "aiff": -85}
        res = []
        for key, tol in tolerance.items():
            out = write_audio(clip, tmp / f"ll_{key}", key)
            back = S.decode(out)[:, :clip.shape[1]]
            err = db(np.max(np.abs(back - clip)) + 1e-12)
            assert err < tol, f"{key} : écart {err:.0f} dB (attendu < {tol})"
            res.append(f"{key} {err:.0f} dB")
        return ", ".join(res)

    @check("Fenêtre d'export : liste des formats et estimation de taille")
    def _():
        from app.export_dialog import ExportDialog
        dlg = ExportDialog(w, "test", 180.0, ["a", "b"])
        n = sum(1 for i in range(dlg.list.count()) if dlg.list.item(i).data(Qt.UserRole))
        dlg.list.setCurrentRow(1)
        txt = dlg.info_size.text()
        dlg.deleteLater()
        assert n == len(FORMATS) and "Mo" in txt, f"{n} formats, « {txt} »"
        return f"{n} formats proposés · « {txt.splitlines()[0]} »"

    # ------------------------------------------------------------------
    category("3f. Matériel, paramètres et partage")
    from app import hardware as H

    @check("Détection du matériel et choix du calcul")
    def _():
        hw = H.info()
        dev = H.ai_device()
        assert dev in ("cuda", "cpu")
        if hw["cuda"]:
            assert dev == "cuda" or H.get("calcul", "auto") == "cpu", "GPU présent mais non utilisé"
        return f"{H.device_label()} · {hw['coeurs']} cœurs · {hw.get('ram_go', 0):.0f} Go"

    @check("Repli sur processeur quand on le force")
    def _():
        old = H.settings().value("calcul", "auto")
        H.set_("calcul", "cpu")
        try:
            assert H.ai_device() == "cpu"
        finally:
            H.set_("calcul", old)
        return "ok"

    @check("Animations : adaptation automatique à un PC lent")
    def _():
        old = H.settings().value("animations", "auto")
        H.set_("animations", "auto")
        try:
            w.stage.quality, w.stage.paint_ms = 2, 60.0      # simule un PC très lent
            w._adapt()
            q_slow, iv = w.stage.quality, w.tick.interval()
            w.stage.paint_ms = 3.0
            w._adapt()
            w._adapt()
            q_fast = w.stage.quality
        finally:
            H.set_("animations", old)
            w._adapt()
        assert q_slow == 0 and iv == 100 and q_fast == 2, f"{q_slow}/{iv}/{q_fast}"
        return "PC lent → animations coupées (10 img/s) ; PC rapide → complètes (30 img/s)"

    @check("Fenêtre Paramètres")
    def _():
        from app.settings_dialog import SettingsDialog
        dlg = SettingsDialog(w)
        n_out = dlg.out.count()
        dlg.deleteLater()
        return f"{n_out - 1} sortie(s) audio proposée(s)"

    @check("Installateur : syntaxe et encodage")
    def _():
        ps = ROOT / "installer.ps1"
        raw = ps.read_bytes()
        assert raw[:3] == b"\xef\xbb\xbf", "sans BOM : accents illisibles sous Windows PowerShell"
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              f"$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('{ps}',"
                              " [ref]$null, [ref]$e); $e.Count"], capture_output=True, text=True)
        assert out.stdout.strip() == "0", f"erreurs : {out.stdout.strip()} {out.stderr[:200]}"
        for f in ("Installer.bat", "Lancer.bat", "Tester.bat", "Partager.bat", "requirements.txt", "README.md"):
            assert (ROOT / f).exists(), f"{f} manquant"
        return "installer.ps1 valide, fichiers de partage présents"

    # ------------------------------------------------------------------
    category("3h. Composer : moteur")
    from app.studio import compose as CP
    cp = w.composer

    @check("Justesse des synthés (La2 = 220 Hz)")
    def _():
        out = []
        for name in ("Sub", "Reese (neuro)", "Lead", "Pluck"):
            p = CP.Pattern(bpm=120, bars=1)
            # sans la sous-octave volontaire (sinon le détecteur entend l'octave du dessous)
            lane = CP.Lane(name, notes=[(0, 16, 57)], params={"wobble": 0.0, "drive": 0.0, "sub": 0.0})
            y = CP.render_lane(lane, p, p.length())[0]
            f0 = V.detect_pitch(y[SR // 4: SR])
            v = f0[f0 > 0]
            got = float(np.median(v)) if len(v) else 0
            err = abs(12 * np.log2(max(got, 1) / 220.0)) * 100
            assert err < 20, f"{name} : {got:.1f} Hz"
            out.append(f"{name.split(' ')[0]} {got:.1f}")
        return " · ".join(out) + " Hz"

    @check("Placement des coups au pas près, swing et tempo")
    def _():
        p = CP.Pattern(bpm=174, bars=1)
        p.drums["kick"][8] = 2
        d = CP.render_drums(p, p.length())
        onset = int(np.argmax(np.abs(d[0]) > 0.01))
        assert onset == p.step_time(8), f"{onset} au lieu de {p.step_time(8)}"
        p.swing = 0.4
        assert p.step_time(9) - int(round(9 * p.step_len())) == int(round(0.2 * p.step_len())), "swing"
        assert p.step_time(8) == int(round(8 * p.step_len())), "le swing ne touche pas les temps pairs"
        L174 = p.length()
        p.bpm = 87
        assert abs(p.length() - 2 * L174) <= 2, "tempo ÷2 → boucle ×2"
        return f"écart 0 échantillon · swing ok · {L174 / SR:.3f} s à 174 BPM"

    @check("Oscillateurs sans crénelage")
    def _():
        saw, _ = CP.osc("saw", np.full(SR, 2093.0))
        spec = np.abs(np.fft.rfft(saw * np.hanning(SR)))
        f = np.fft.rfftfreq(SR, 1 / SR)
        harm = sum(spec[np.argmin(np.abs(f - 2093 * k))] ** 2 for k in range(1, 10))
        alias = spec[(f > 100) & (np.abs(((f + 1046) % 2093) - 1046) > 40)] ** 2
        r = 10 * np.log10(alias.sum() / harm)
        assert r < -20, f"{r:.1f} dB"
        return f"bruit de crénelage {r:.0f} dB sous le son (scie à 2 kHz)"

    @check("Les 6 styles et 7 synthés : rendu propre, crêtes ≤ −1 dBFS")
    def _():
        worst = 0.0
        times = []
        for name in CP.STYLES:
            for syn in CP.SYNTHS:
                p = CP.Pattern(bars=1)
                CP.apply_style(p, name)
                p.bass.synth = syn
                t = time.perf_counter()
                m = CP.render(p)["mix"]
                times.append(time.perf_counter() - t)
                assert np.isfinite(m).all(), f"{name}/{syn}"
                worst = max(worst, float(np.max(np.abs(m))))
        pk = db(worst)
        assert pk <= -0.99, f"crête {pk:.2f} dBFS"
        ctx["compose_ms"] = 1000 * float(np.median(times))
        return f"{len(CP.STYLES) * len(CP.SYNTHS)} combinaisons, crête max {pk:.2f} dBFS"

    @check("Boucle sans coupure et morceau répété propre")
    def _():
        p = CP.Pattern(bpm=120, bars=1)
        p.lead = CP.Lane("Nappe", notes=[(8, 8, 60)], reverb=0.5)
        loop = CP.render(p, loop=True)["melodie"]
        lin = CP.render(p, loop=False)["melodie"]
        start_loop = float(np.sqrt(np.mean(loop[:, :SR // 20] ** 2)))
        start_lin = float(np.sqrt(np.mean(lin[:, :SR // 20] ** 2)))
        assert start_loop > 10 * max(start_lin, 1e-6), "la traîne n'est pas reportée au début de la boucle"
        song = CP.render(p, loop=False, repeats=4)
        L = p.length()
        assert song["mix"].shape[1] >= 4 * L, "morceau trop court"
        assert float(np.max(np.abs(song["melodie"][:, : SR // 20]))) < 1e-6, "le morceau ne commence pas proprement"
        return f"traîne bouclée · morceau {song['mix'].shape[1] / SR:.1f} s pour 4 boucles"

    @check("Mesures, tonalité, gamme, variation")
    def _():
        p = CP.Pattern(bars=2)
        CP.apply_style(p, "Drum & bass (174)")
        nb = len(p.bass.notes)
        p.set_bars(4)
        assert p.steps == 64 and len(p.bass.notes) == 2 * nb, "passage à 4 mesures"
        p.set_bars(1)
        assert p.steps == 16 and all(s < 16 for s, _, _ in p.bass.notes), "passage à 1 mesure"
        allowed = set(p.scale_notes())
        assert all(m % 12 in allowed for _, _, m in p.bass.notes + p.lead.notes), "notes hors gamme"
        before = p.copy()
        CP.vary(p, seed=3)
        assert any((p.drums[k] != before.drums[k]).any() for k in p.drums) or p.bass.notes != before.bass.notes
        CP.clear(p)
        assert not p.bass.notes and not any(a.any() for a in p.drums.values())
        return "ok"

    category("3h. Composer : interface")

    @check("Onglet Composer : lecture en boucle animée")
    def _():
        w.player.pause()
        st.player.pause()
        w.tabs.setCurrentIndex(2)
        pump(0.5)
        assert w.player.playing is False and st.player.playing is False
        focus_window()
        QTest.keyClick(w, Qt.Key_Space)
        assert wait(lambda: cp.player.playing, 2), "Espace ne lance pas la lecture"
        L = cp.player.buf.shape[1]
        steps_seen = []
        t = time.time()
        while time.time() - t < L / SR + 1.0:
            pump(0.05)
            steps_seen.append(cp.grid.play_step)
        wrapped = any(b < a - 4 for a, b in zip(steps_seen, steps_seen[1:]))
        assert wrapped, "la boucle ne recommence pas"
        assert max(steps_seen) > cp.pattern.steps * 0.8
        return f"boucle de {L / SR:.2f} s, la tête de lecture repart au début"

    @check("Grille de batterie : clic, accent, peinture, annuler")
    def _():
        k = cp.pattern.drums["tom"]
        k[:] = 0
        cp.show_lane("drums")
        pump(0.2)
        r = cp.grid.cell_rect(5, 2)
        QTest.mouseClick(cp.grid, Qt.LeftButton, Qt.NoModifier, r.center().toPoint())
        assert cp.pattern.drums["tom"][2] == 1, "clic"
        QTest.mouseClick(cp.grid, Qt.RightButton, Qt.NoModifier, r.center().toPoint())
        assert cp.pattern.drums["tom"][2] == 2, "accent"
        a, b = cp.grid.cell_rect(5, 4).center().toPoint(), cp.grid.cell_rect(5, 7).center().toPoint()
        QTest.mousePress(cp.grid, Qt.LeftButton, Qt.NoModifier, a)
        for s in (5, 6, 7):
            ev_pt = cp.grid.cell_rect(5, s).center().toPoint()
            from PySide6.QtGui import QMouseEvent
            from PySide6.QtCore import QEvent
            me = QMouseEvent(QEvent.MouseMove, QPointF(ev_pt), QPointF(cp.grid.mapToGlobal(ev_pt)),
                             Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
            QApplication.sendEvent(cp.grid, me)
        QTest.mouseRelease(cp.grid, Qt.LeftButton, Qt.NoModifier, b)
        painted = int((cp.pattern.drums["tom"][4:8] > 0).sum())
        assert painted == 4, f"{painted} cases peintes sur 4"
        cp.undo()
        assert int((cp.pattern.drums["tom"][4:8] > 0).sum()) == 0, "annuler la peinture"
        return "clic, accent, peinture de 4 cases, annulation"

    @check("Piano-roll : ajouter, déplacer, allonger, supprimer")
    def _():
        cp.show_lane("bass")
        pump(0.3)
        rr = cp.roll
        cp.pattern.bass.notes = []
        rr.update()
        cw = (rr.width() - rr.KEYS - 6) / cp.pattern.steps
        x = int(rr.KEYS + 4.5 * cw)
        target = 41                       # Fa2 : tonique de Fa mineur
        y = int(rr.y_of(target) + 3)
        QTest.mouseClick(rr, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
        assert len(cp.pattern.bass.notes) == 1, "note non ajoutée"
        s, ln, m = cp.pattern.bass.notes[0]
        assert s == 4 and m == target, f"note {cp.pattern.bass.notes[0]}"
        # hors gamme → ramenée dans la gamme
        QTest.mouseClick(rr, Qt.LeftButton, Qt.NoModifier, QPoint(int(rr.KEYS + 10.5 * cw), int(rr.y_of(42) + 3)))
        assert cp.pattern.bass.notes[-1][2] % 12 in cp.pattern.scale_notes(), "note hors gamme acceptée"
        # déplacer la première
        r0 = rr.note_rect(*cp.pattern.bass.notes[0])
        p0 = QPoint(int(r0.left() + 4), int(r0.center().y()))
        p1 = QPoint(int(p0.x() + 2 * cw), int(rr.y_of(44) + 3))
        QTest.mousePress(rr, Qt.LeftButton, Qt.NoModifier, p0)
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        QApplication.sendEvent(rr, QMouseEvent(QEvent.MouseMove, QPointF(p1), QPointF(rr.mapToGlobal(p1)),
                                               Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(rr, Qt.LeftButton, Qt.NoModifier, p1)
        s2, ln2, m2 = cp.pattern.bass.notes[0]
        assert s2 == 6 and m2 == 44, f"déplacée vers {(s2, m2)}"
        # supprimer (clic droit)
        r0 = rr.note_rect(*cp.pattern.bass.notes[0])
        QTest.mouseClick(rr, Qt.RightButton, Qt.NoModifier, r0.center().toPoint())
        assert len(cp.pattern.bass.notes) == 1, "suppression"
        cp.undo()
        assert len(cp.pattern.bass.notes) == 2, "annuler la suppression"
        return "ajout, gamme respectée, déplacement, suppression, annulation"

    @check("Changer de son : la boucle est recalculée en direct")
    def _():
        CP.apply_style(cp.pattern, "Neurofunk (174)")
        cp._edited()
        assert wait(lambda: not cp._busy and not cp.render_timer.isActive(), 5)
        before = cp.player.buf.copy()
        cp.show_lane("bass")
        cp.synth.setCurrentText("Sub")
        cp._set_synth()
        assert wait(lambda: not cp.render_timer.isActive() and not cp._busy, 5)
        pump(0.3)
        after = cp.player.buf
        diff = float(np.max(np.abs(after[:, : min(before.shape[1], after.shape[1])] -
                                   before[:, : min(before.shape[1], after.shape[1])])))
        assert diff > 0.01, "le son n'a pas changé"
        cp.syn["wobble"].setValue(70)
        assert cp.pattern.bass.params.get("wobble") == 0.7
        return f"nouvelle boucle prête en < {cp.render_timer.interval() + ctx.get('compose_ms', 0):.0f} ms"

    @check("Envoyer au Studio en pistes séparées")
    def _():
        cp.player.pause()
        n0 = len(st.project.tracks)
        cp.repeats.setValue(2)
        cp._send()
        pump(0.5)
        new = st.project.tracks[n0:]
        names = [t.name.split(" (")[0] for t in new]
        assert w.tabs.currentIndex() == 1, "pas de bascule vers le Studio"
        assert names == ["Batterie", "Basse", "Mélodie"], names
        L = cp.pattern.length()
        assert all(t.clips[0].length >= 2 * L for t in new), "longueur"
        return f"{len(new)} pistes de {new[0].clips[0].length / SR:.1f} s"

    @check("Export d'une composition")
    def _():
        from app.formats import write_audio
        song = cp.render_song()
        out = write_audio(song["mix"], tmp / "compo.wav", "wav24")
        back = S.decode(out)
        pk = db(np.max(np.abs(back)))
        assert pk <= -0.9 and back.shape[1] >= 2 * cp.pattern.length(), f"crête {pk:.2f}"
        return f"{back.shape[1] / SR:.1f} s, crête {pk:.2f} dBFS"

    # ------------------------------------------------------------------
    category("3i. Corrections du tour 1 (qualité audio, fiabilité, sécurité, accueil)")
    from app import project_io as PIO

    @check("Q1 · Studio sans mastering : jamais de saturation")
    def _():
        loud = (np.random.default_rng(1).standard_normal((2, SR)) * 0.8).astype(np.float32)
        p = copy.deepcopy(MS.DEFAULT)
        p["actif"] = False
        pk = db(np.max(np.abs(MS.render(loud, p))))
        assert pk <= -0.99, f"crête {pk:+.2f} dBFS"
        return f"crête {pk:.2f} dBFS (signal d'entrée à +9 dB au-dessus du maximum)"

    @check("Q2 · Exports 16 bits avec dither (fondus propres)")
    def _():
        from app.formats import write_audio
        tt = np.arange(2 * SR) / SR
        quiet = (np.sin(2 * np.pi * 440 * tt) * 10 ** (-80 / 20) * np.linspace(1, 0, len(tt))).astype(np.float32)
        out = write_audio(np.stack([quiet, quiet]), tmp / "dither.wav", "wav16")
        back = S.decode(out)[0][: len(quiet)]
        spec = np.abs(np.fft.rfft(back - quiet))
        ratio = float(spec[[1760, 2640, 3520]].sum() / np.median(spec))
        assert ratio < 15, f"distorsion {ratio:.1f}× le bruit"
        return f"distorsion d'arrondi {ratio:.1f}× le bruit (sans dither : ≈ 80×)"

    @check("Q3 · Fichier 48 kHz importé sans altération")
    def _():
        tt = np.arange(3 * 48000) / 48000
        sig = (0.5 * np.sin(2 * np.pi * 1000 * tt)).astype(np.float32)
        p48 = tmp / "source48k.wav"
        sf.write(p48, np.stack([sig, sig]).T, 48000, subtype="FLOAT")
        back = S.decode(p48)
        f = np.fft.rfftfreq(back.shape[1], 1 / SR)
        spec = np.abs(np.fft.rfft(back[0] * np.hanning(back.shape[1])))
        main = f[np.argmax(spec)]
        noise = 20 * np.log10(np.sort(spec)[-20] / spec.max() + 1e-12)
        assert abs(main - 1000) < 1 and abs(back.shape[1] / SR - 3.0) < 0.01, f"{main:.1f} Hz, {back.shape[1]/SR:.3f} s"
        return f"1000 Hz → {main:.1f} Hz, durée exacte, résidu {noise:.0f} dB"

    @check("Q4 · Qualité de séparation « maximale » disponible")
    def _():
        old = H.settings().value("separation", "auto")
        H.set_("separation", "max")
        try:
            import shutil
            shutil.rmtree(S.CACHE_DIR / S._file_key(src, "max"), ignore_errors=True)
            t = time.perf_counter()
            o2, st2 = S.separate(src, restore=False)
            ctx["sep_max_s"] = time.perf_counter() - t
            n = next(iter(st2.values())).shape[1]
            err = db(np.sqrt(np.mean((sum(st2.values()) - o2[:, :n]) ** 2)) / np.sqrt(np.mean(o2 ** 2)))
            assert err < -90 and S._file_key(src, "max") != S._file_key(src), "cache ou reconstruction"
        finally:
            H.set_("separation", old)
        return f"{ctx['sep_max_s']:.1f} s (standard : {ctx['sep_s']:.1f} s), cache séparé, rien ne se perd"

    @check("Q5 · Export en 48 kHz pour la vidéo")
    def _():
        from app.formats import write_audio
        out = write_audio(orig[:, :3 * SR], tmp / "video48.wav", "wav24", rate=48000)
        info = sf.info(out)
        assert info.samplerate == 48000 and abs(info.duration - 3.0) < 0.01, f"{info.samplerate} Hz"
        return f"{info.samplerate} Hz, {info.duration:.2f} s"

    @check("F1 · Enregistrer puis rouvrir un projet à l'identique")
    def _():
        pth = tmp / "mon_projet.amp"
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(pth), ""))
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(pth), ""))
        before_tracks = [(t.name, len(t.clips)) for t in st.project.tracks]
        mix_before = mixdown(st.project, tail=False)
        cp.pattern.bpm = 133
        cp._edited()
        assert w.save_project(), "enregistrement"
        assert not w.is_dirty(), "le projet reste « modifié » après enregistrement"
        w.new_project()
        assert st.project.is_empty(), "nouveau projet non vide"
        w.open_project()
        after = [(t.name, len(t.clips)) for t in st.project.tracks]
        assert after == before_tracks, f"{after} ≠ {before_tracks}"
        mix_after = mixdown(st.project, tail=False)
        n = min(mix_before.shape[1], mix_after.shape[1])
        e = db(np.max(np.abs(mix_before[:, :n] - mix_after[:, :n])) + 1e-12)
        assert e < -80, f"écart {e:.0f} dB"
        assert cp.pattern.bpm == 133, "composition non restaurée"
        size = pth.stat().st_size / 1e6
        return f"{len(after)} pistes, mix identique (écart {e:.0f} dB), composition restaurée · {size:.1f} Mo"

    @check("F1 · Sauvegarde automatique et restauration après plantage")
    def _():
        cp.pattern.bpm = 141
        cp._edited()
        w._autosaved_marker = None
        w._autosave()
        assert wait(lambda: not w._autosaving, 30), "sauvegarde automatique trop longue"
        auto = PIO.autosave_path()
        assert auto.exists(), "pas de sauvegarde automatique"
        PIO.session_lock().write_text("en cours", encoding="utf-8")   # simule un plantage
        cp.pattern.bpm = 100
        answers["question"] = QMessageBox.Yes
        try:
            w._check_recovery()
        finally:
            answers["question"] = QMessageBox.Discard
        assert cp.pattern.bpm == 141, f"bpm restauré {cp.pattern.bpm}"
        return "travail restauré depuis la sauvegarde automatique"

    @check("F1 · Titre de fenêtre : modifications non enregistrées signalées")
    def _():
        w.save_project()
        w._update_title()
        clean = w.windowTitle()
        st.project.checkpoint()
        st.project._changed()
        w._update_title()
        dirty = w.windowTitle()
        assert "•" not in clean and "•" in dirty, f"« {clean} » / « {dirty} »"
        return f"« {dirty} »"

    @check("F2 · Morceau trop long : message clair au lieu d'un plantage")
    def _():
        real = H.available_ram_gb
        H.available_ram_gb = lambda: 4.0
        try:
            S.check_memory(int(60 * 60 * SR))
        except RuntimeError as exc:
            msg = str(exc).splitlines()[0]
            return f"« {msg[:90]}… »"
        finally:
            H.available_ram_gb = real
        raise AssertionError("aucune protection")

    @check("F3 · Protections de sécurité de PyTorch actives")
    def _():
        code = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py"))
        code += (ROOT / "installer.ps1").read_text(encoding="utf-8-sig")
        assert "TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD" not in code, "contournement encore présent"
        assert "TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD" not in os.environ
        return "aucun contournement ; le modèle se charge avec les protections"

    @check("U1 · Accueil au premier lancement")
    def _():
        old = H.settings().value("accueil/vu", False)
        H.set_("accueil/vu", False)
        try:
            w.show_welcome()
            pump(0.2)
            dlg = w.welcome
            assert dlg.isVisible() and len(dlg.buttons) == 3
            QTest.mouseClick(dlg.buttons[2], Qt.LeftButton)
            pump(0.2)
            assert w.tabs.currentIndex() == 2, "la carte Composer n'ouvre pas l'onglet"
            assert H.settings().value("accueil/vu", False, type=bool), "« ne plus afficher » non retenu"
        finally:
            H.set_("accueil/vu", old)
            w.tabs.setCurrentIndex(0)
        return "3 choix, ouvre le bon onglet, ne revient pas"

    # ------------------------------------------------------------------
    category("3j. Corrections du tour 2 (liberté, efficacité)")

    @check("L3 · Améliorer plusieurs fichiers d'un coup")
    def _():
        from app.exporter import batch
        dst = tmp / "lot"
        files = [src, src, corrupt]
        done, failed = batch(files, dst, None, "Naturel", 1.0, "mp3_320")
        assert len(done) == 2 and len(failed) == 1, f"{len(done)} faits, {len(failed)} erreurs"
        assert all(Path(d).exists() for d in done) and len({Path(d).name for d in done}) == 2, "noms en double"
        return f"2 morceaux exportés, le fichier corrompu signalé sans bloquer les autres"

    @check("L1 · Composer : morceau complet (intro → fin)")
    def _():
        p = CP.Pattern(bars=1)
        CP.apply_style(p, "Drum & bass (174)")
        song = CP.render_song(p, CP.STRUCTURES[1])
        names = [n for n, _ in song["sections"]]
        L = p.length()
        intro = song["basse"][:, : 2 * L]
        drop_at = int(song["sections"][2][1] * SR)
        drop = song["basse"][:, drop_at: drop_at + L]
        assert names == ["Intro", "Montée", "Drop", "Pause", "Drop", "Fin"], names
        assert np.abs(intro).max() < 1e-4 < np.abs(drop).max(), "la basse doit attendre le drop"
        assert db(np.abs(song["mix"]).max()) <= -0.99
        assert np.abs(song["mix"][:, -SR // 4:]).max() < 0.05, "pas de fondu final"
        return f"{len(names)} sections, {song['mix'].shape[1] / SR:.0f} s"

    @check("L1 · Composer : export MIDI lisible")
    def _():
        p = CP.Pattern(bars=1)
        CP.apply_style(p, "House (124)")
        out = CP.export_midi(p, tmp / "compo.mid", repeats=2)
        d = out.read_bytes()
        ntr = int.from_bytes(d[10:12], "big")
        n_on = d.count(b"\x99") + sum(d.count(bytes([0x90 | c])) for c in (0, 1))
        expected = 2 * (int(sum((a > 0).sum() for a in p.drums.values())) + len(p.bass.notes) + len(p.lead.notes))
        assert d[:4] == b"MThd" and ntr == 4, "en-tête"
        assert n_on >= expected, f"{n_on} notes pour {expected} attendues"
        return f"4 pistes MIDI, {expected} notes, tempo {p.bpm:.0f}"

    @check("L2 · Studio : grille de tempo et aimant sur les temps")
    def _():
        pr = Project()
        pr.bpm = 120.0
        beat = pr.beat_len()
        from app.studio.timeline import Timeline
        tl = Timeline(pr)
        tl.resize(1200, 400)
        tl.pps = 100
        snapped = tl._snap(int(1.07 * beat))
        assert abs(snapped - beat) < 2, f"{snapped / beat:.2f} temps"
        assert tl._snap(int(1.07 * beat), shift=True) == int(1.07 * beat), "Maj doit désactiver l'aimant"
        tl.grab()
        return f"aimanté sur le temps (♩ = {beat / SR:.2f} s à 120 BPM), Maj = libre"

    @check("L2 · Studio : tempo et hauteur d'un morceau (indépendants)")
    def _():
        pr = Project()
        tone = np.stack([np.sin(2 * np.pi * 440 * np.arange(3 * SR) / SR)] * 2).astype(np.float32) * 0.5
        src_ = pr.add_source(tone, "La")
        c = pr.add_clip(pr.add_track(), src_, 0)
        pr.stretch_clip(c.id, speed=1.5)
        _, c1 = pr.find_clip(c.id)
        assert abs(c1.length / SR - 2.0) < 0.02, f"durée {c1.length / SR:.2f} s"
        f0 = np.median([f for f in V.detect_pitch(pr.render(0, c1.length)[0]) if f > 0])
        assert abs(f0 - 440) < 3, f"hauteur changée : {f0:.1f} Hz"
        pr.stretch_clip(c.id, semitones=3)
        f1 = np.median([f for f in V.detect_pitch(pr.render(0, pr.find_clip(c.id)[1].length)[0]) if f > 0])
        assert abs(f1 - 523.25) < 4, f"{f1:.1f} Hz"
        pr.undo()
        pr.undo()
        assert pr.find_clip(c.id)[1].length == 3 * SR, "annulation"
        return f"×1,5 → 2,00 s à 440 Hz ; +3 demi-tons → {f1:.0f} Hz ; annulable"

    @check("E1 · Sauvegarde automatique incrémentale")
    def _():
        p1 = tmp / "inc1.amp"
        PIO._ENCODED.clear()
        t = time.perf_counter()
        PIO.save(p1, st.project, st.master_params, cp.pattern)
        first = time.perf_counter() - t
        t = time.perf_counter()
        PIO.save(p1, st.project, st.master_params, cp.pattern)
        second = time.perf_counter() - t
        pr2, _, _ = PIO.load(p1)
        assert len(pr2.tracks) == len(st.project.tracks)
        assert second < first * 0.6 or second < 0.15, f"{first:.2f} s puis {second:.2f} s"
        return f"1re sauvegarde {first:.2f} s, suivantes {second:.2f} s"

    # ------------------------------------------------------------------
    category("3k. Qualité Hi-Fi et normes (BS.1770-5, EBU R128, Hi-Res Audio)")
    from app import hifi as HF
    from app.formats import BY_KEY, FORMATS, true_peak_ceiling, write_audio

    @check("Mesure de la crête réelle (inter-échantillons) conforme à BS.1770-5")
    def _():
        n_ = np.arange(SR)
        x = np.sin(2 * np.pi * (SR / 4) * n_ / SR + np.pi / 4).astype(np.float32) * 0.99
        x2 = np.stack([x, x])
        sp, tp = db(np.abs(x2).max()), HF.true_peak_db(x2)
        assert abs((tp - sp) - 3.01) < 0.2, f"écart {tp - sp:.2f} dB (théorie 3,01)"
        return f"crête échantillons {sp:.2f} dBFS → crête réelle {tp:.2f} dBTP (théorie : +3,01 dB)"

    loud_mix = CP.render(cp.pattern, loop=False, repeats=2)["mix"][:, : 6 * SR]

    @check(f"Crête réelle conforme APRÈS encodage, dans les {len(FORMATS)} formats")
    def _():
        bad, worst = [], -99.0
        for f in FORMATS:
            out = write_audio(loud_mix, tmp / f"tp_{f.key}{f.ext}", f.key)
            tp = HF.true_peak_db(S.decode(out))
            ceil_ = true_peak_ceiling(f)
            worst = max(worst, tp - ceil_)
            if tp > ceil_ + 0.1:
                bad.append(f"{f.key} {tp:.2f}>{ceil_}")
        assert not bad, ", ".join(bad)
        return f"tous sous leur plafond (−1 sans perte, −1,5 / −2 compressés) ; marge la plus faible {-worst:.2f} dB"

    @check("Cibles de volume normalisées (−14, −16, −18, −23 LUFS)")
    def _():
        from app.exporter import export as exp
        p = E.make_params(list(stems), "Naturel", ref_lufs=ref)
        res = []
        for name, target in HF.LOUDNESS_TARGETS.items():
            if target is None:
                continue
            out = exp(src, tmp / f"cible{int(-target)}.flac", orig, stems, p, target, "flac")
            r = HF.analyze_file(out)
            assert abs(r["lufs"] - target) <= 1.0 and r["true_peak"] <= -0.9, f"{name} : {r['lufs']:.1f} LUFS"
            res.append(f"{target:.0f}→{r['lufs']:.1f}")
        return "LUFS " + ", ".join(res) + " · crête réelle ≤ −1 dBTP"

    @check("Plage dynamique LRA (EBU Tech 3342)")
    def _():
        noise = (np.random.default_rng(2).standard_normal((2, 30 * SR)) * 0.1).astype(np.float32)
        steady = HF.loudness_range(noise)
        steps = noise.copy()
        for k in range(6):
            steps[:, k * 5 * SR:(k + 1) * 5 * SR] *= 10 ** ((-10 if k % 2 else 0) / 20)
        stepped = HF.loudness_range(steps)
        assert steady < 1.5 and 8 < stepped < 12, f"{steady:.1f} / {stepped:.1f} LU"
        return f"bruit constant {steady:.1f} LU · alternance de 10 dB → {stepped:.1f} LU"

    @check("Composante continue supprimée à l'export")
    def _():
        x = (orig[:, :3 * SR] * 0.5 + 0.05).astype(np.float32)
        out = write_audio(x, tmp / "dc.flac", "flac")
        r = HF.analyze_file(out)
        assert r["dc_db"] < -60, f"{r['dc_db']:.0f} dB"
        return f"décalage de −26 dB → {r['dc_db']:.0f} dB"

    @check("Formats Hi-Res (24 bits / 96 et 192 kHz, Japan Audio Society)")
    def _():
        out = []
        for key in ("flac96", "wav96", "flac192"):
            r = HF.analyze_file(write_audio(loud_mix, tmp / f"hr_{key}", key))
            rows = HF.compliance(r, None, true_peak_ceiling(BY_KEY[key]))
            fmt_row = [x for x in rows if x[0] == "Format"][0]
            assert r["sample_rate"] >= 96000 and r["bits"] >= 24 and fmt_row[3] is True, f"{key} : {fmt_row}"
            assert all(x[3] is not False for x in rows), [x for x in rows if x[3] is False]
            out.append(f"{key} {r['sample_rate'] // 1000} kHz/{r['bits']} bits")
        return " · ".join(out) + " · conformes"

    @check("Rapport qualité après export")
    def _():
        from app.quality_report import QualityReportDialog, build_report
        f_ = write_audio(loud_mix, tmp / "rapport.mp3", "mp3_320")
        rep, rows, ok = build_report(f_, "mp3_320", None)
        dlg = QualityReportDialog(w, f_, rows, ok)
        n = dlg.findChild(QTableWidget).rowCount()
        dlg.deleteLater()
        assert ok and n >= 5, f"verdict {ok}, {n} lignes"
        return f"{n} critères mesurés sur le fichier encodé · verdict : conforme"

    # ------------------------------------------------------------------
    category("3l. Optimisation matérielle (carte son, multicœur, carte graphique)")
    import app.player as PL

    @check("Profil du poste détecté")
    def _():
        pf = H.profile()
        assert 1 <= pf["coeurs"] <= pf["threads"], pf
        assert PL.BLOCK == {"Puissant": 2048, "Standard": 4096, "Modeste": 8192}[pf["niveau"]] or \
            H.settings().value("audio/bloc", 0, type=int), "bloc audio non adapté"
        return (f"« {pf['niveau']} » : {pf['coeurs']} cœurs physiques / {pf['threads']} fils, "
                f"{H.total_ram_gb():.0f} Go → {pf['workers']} calculs parallèles, blocs de {PL.BLOCK}")

    @check("Carte son : pilote WASAPI à faible latence")
    def _():
        import sounddevice as sd
        has_wasapi = any("WASAPI" in h["name"] for h in sd.query_hostapis())
        stream = PL.open_output(lambda o, f, t, s: o.fill(0))
        info_ = dict(PL.OUTPUT_INFO)
        stream.stop()
        stream.close()
        if has_wasapi:
            assert info_["api"] == "WASAPI", info_
        return f"{info_['api']} {info_['mode']} · latence {info_['latence_ms']:.0f} ms (MME : ≈ 186 ms)"

    @check("Carte son : mode bit-perfect (WASAPI exclusif)")
    def _():
        old = H.settings().value("audio/mode", "auto")
        H.set_("audio/mode", "exclusif")
        for pl in (w.player, st.player, cp.player):   # comme au changement d'onglet : une seule sortie
            pl.release()
        try:
            stream = PL.open_output(lambda o, f, t, s: o.fill(0))
            info_ = dict(PL.OUTPUT_INFO)
            stream.stop()
            stream.close()
        finally:
            H.set_("audio/mode", old)
        if "exclusif" not in info_["mode"]:
            return WARN, f"refusé par ce périphérique → repli {info_['api']} {info_['mode']} (fonctionne quand même)"
        return f"exclusif à 44,1 kHz : aucun traitement par Windows · latence {info_['latence_ms']:.0f} ms"

    @check("Multicœur : mixage parallèle identique et plus rapide")
    def _():
        rng_ = np.random.default_rng(3)
        pr = Project()
        for k in range(6):
            t_ = pr.add_track()
            t_.fx = V.preset_fx(list(V.VOICE_PRESETS)[1 + k % 6])
            pr.add_clip(t_, pr.add_source((rng_.standard_normal((2, 30 * SR)) * 0.1).astype(np.float32), "b"), 0)
        H.executor()
        t0 = time.perf_counter()
        a = mixdown(pr, tail=False, parallel=False)
        ts = time.perf_counter() - t0
        t0 = time.perf_counter()
        b = mixdown(pr, tail=False, parallel=True)
        tpar = time.perf_counter() - t0
        assert np.array_equal(a, b), "résultat différent"
        x = ts / tpar
        return (OK if x > 1.5 or H.profile()["workers"] < 2 else WARN), \
            f"6 pistes avec effets : ×{x:.1f} plus rapide sur {H.profile()['workers']} fils, résultat identique"

    @check("Multicœur : Composer calculé en parallèle, identique au calcul en série")
    def _():
        p = cp.pattern.copy()
        L = p.length() + int(2.5 * SR)
        seq = CP.render_drums(p, L) + CP.render_lane(p.bass, p, L) + CP.render_lane(p.lead, p, L)
        par = CP.render(p, loop=False)
        assert np.allclose(seq, par["batterie"] + par["basse"] + par["melodie"], atol=1e-6)
        return "batterie, basse et mélodie sur 3 cœurs"

    @check("Moteur d'IA réglé pour le matériel")
    def _():
        import torch
        H.configure_torch()
        if H.ai_device() == "cuda":
            assert torch.backends.cudnn.benchmark, "optimisation cuDNN inactive"
            res = f"carte graphique {H.info()['gpu']}, algorithmes optimisés (cuDNN)"
        else:
            assert torch.get_num_threads() == H.physical_cores()
            res = f"processeur : {torch.get_num_threads()} fils (cœurs physiques)"
        old = H.settings().value("calcul", "auto")
        H.set_("calcul", "cpu")
        try:
            H.configure_torch()
            n_ = torch.get_num_threads()
        finally:
            H.set_("calcul", old)
            H.configure_torch()
        assert n_ == H.physical_cores(), f"{n_} fils au lieu de {H.physical_cores()}"
        return res + f" · repli processeur : {n_} fils"

    # ------------------------------------------------------------------
    category("3m. Corrections du tour 3 (limiteur, Hi-Res, automatisation, ergonomie)")
    from scipy.signal import resample_poly as _rp

    @check("H2 · Limiteur à anticipation : beaucoup moins de distorsion qu'un écrêteur")
    def _():
        from app.engine import peak_limiter

        def thd(y, f0=1000):
            x = y[0, SR // 2: SR // 2 + SR]
            s = np.abs(np.fft.rfft(x * np.hanning(len(x))))
            fr = np.fft.rfftfreq(len(x), 1 / SR)
            h1 = s[np.argmin(np.abs(fr - f0))]
            return 20 * np.log10(np.sqrt(sum(s[np.argmin(np.abs(fr - f0 * k))] ** 2 for k in range(2, 10))) / h1)
        tt = np.arange(2 * SR) / SR
        x = (np.sin(2 * np.pi * 1000 * tt) * 10 ** (3 / 20) * np.where((tt % 0.5) < 0.25, 1.0, 0.5)).astype(np.float32)
        x2 = np.stack([x, x])
        clip_thd, la = thd(peak_limiter(-1.0)(x2, SR)), HF.lookahead_limiter(x2, -1.0)
        new_thd, tp = thd(la), HF.true_peak_db(la)
        assert new_thd < clip_thd - 20 and tp <= -0.99, f"{clip_thd:.0f} → {new_thd:.0f} dB, {tp:.2f} dBTP"
        return f"distorsion {clip_thd:.0f} dB → {new_thd:.0f} dB (≈ ×{10 ** ((clip_thd - new_thd) / 20):.0f} moins), crête {tp:.2f} dBTP"

    @check("H1 · Source Hi-Res : rien n'est perdu au-dessus de 20 kHz")
    def _():
        from app.exporter import export as exp
        mus = CP.render(cp.pattern, loop=False, repeats=2)["mix"] * 0.4
        m96 = _rp(mus.astype(np.float64), 320, 147, axis=-1)
        tt = np.arange(m96.shape[1]) / 96000
        src96 = (m96 + 10 ** (-30 / 20) * np.sin(2 * np.pi * 30000 * tt)).astype(np.float32)
        p96 = tmp / "source96.flac"
        sf.write(p96, src96.T, 96000, subtype="PCM_24")

        def lvl(x, sr, f0):
            s = np.abs(np.fft.rfft(x[0] * np.hanning(x.shape[1]))) / (x.shape[1] / 4)
            f = np.fft.rfftfreq(x.shape[1], 1 / sr)
            return 20 * np.log10(s[(f > f0 - 200) & (f < f0 + 200)].max() + 1e-12)
        o96, st96 = S.separate(p96)
        prm = E.make_params(list(st96), "Naturel", ref_lufs=X.lufs(o96))
        out = exp(p96, tmp / "sortie96", o96, st96, prm, None, "flac96")
        y = S.decode(out, sr=96000)
        before, after = lvl(src96, 96000, 30000), lvl(y, 96000, 30000)
        bw = HF.analyze_file(out)["bandwidth"]
        assert abs(after - before) < 1.0 and bw > 28000, f"30 kHz : {before:.1f} → {after:.1f} dB, bande {bw:.0f} Hz"
        return f"note à 30 kHz : {before:.1f} → {after:.1f} dB · bande passante {bw / 1000:.1f} kHz"

    @check("F1 · Automatisation du volume (calcul, projet, annulation)")
    def _():
        pr = Project()
        tone = np.full((2, 3 * SR), 0.5, np.float32)
        t_ = pr.add_track()
        pr.add_clip(t_, pr.add_source(tone, "c"), 0)
        t_.auto = [(0, 0.0), (SR, -20.0)]
        y = mixdown(pr, tail=False)
        a, b = float(np.abs(y[0, 10])), float(np.abs(y[0, 2 * SR]))
        assert abs(db(b / a) + 20) < 0.2 and abs(db(np.abs(y[0, SR // 2]) / a) + 10) < 0.3, f"{db(b / a):.1f} dB"
        PIO.save(tmp / "auto.amp", pr, MS.DEFAULT, None)
        pr2, _, _ = PIO.load(tmp / "auto.amp")
        assert pr2.tracks[0].auto == t_.auto, "courbe perdue à l'enregistrement"
        return "0 → −20 dB en 1 s (−10 dB à mi-chemin), conservé dans le projet"

    @check("F1 · Automatisation à la souris (bouton A, ajouter, glisser, supprimer)")
    def _():
        w.tabs.setCurrentIndex(1)
        pump(0.3)
        tl = st.timeline
        row = 0
        t_ = st.project.tracks[row]
        t_.auto = []
        tl.zoom_to_fit()
        pump(0.2)
        a_btn = tl._hit[("auto", t_.id)].center().toPoint()
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, a_btn)
        assert t_.auto_on, "le bouton A n'active pas l'automatisation"
        x = int(tl.HEAD + (tl.width() - tl.HEAD) * 0.3)
        y0 = int(tl.auto_y(row, 0.0))
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, QPoint(x, y0))
        assert len(t_.auto) == 1, f"{len(t_.auto)} point(s)"
        pt = t_.auto[0]
        y1 = int(tl.auto_y(row, -12.0))
        QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, QPoint(x, y0))
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        QApplication.sendEvent(tl, QMouseEvent(QEvent.MouseMove, QPointF(x, y1), QPointF(tl.mapToGlobal(QPoint(x, y1))),
                                               Qt.NoButton, Qt.LeftButton, Qt.ShiftModifier))
        QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, QPoint(x, y1))
        moved = t_.auto[0][1]
        assert -14 < moved < -10, f"point à {moved:.1f} dB"
        QTest.mouseClick(tl, Qt.RightButton, Qt.NoModifier, QPoint(x, int(tl.auto_y(row, moved))))
        assert not t_.auto, "clic droit sans effet"
        st.undo()
        assert len(st.project.tracks[row].auto) == 1, "annulation"
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, tl._hit[("auto", t_.id)].center().toPoint())
        w.tabs.setCurrentIndex(0)
        return f"point ajouté, glissé à {moved:.1f} dB, supprimé, rétabli par Ctrl+Z"

    @check("U1 · Indicateur d'activité et explications des termes techniques")
    def _():
        from app.glossary import GLOSSARY
        w.tabs.setCurrentIndex(1)
        import threading as _th
        ev = _th.Event()
        st._run(lambda status: ev.wait(2) or 1, lambda r: None, quiet=True)
        pump(0.4)
        shown = w.busy_bar.isVisible()
        ev.set()
        # d'autres calculs de fond peuvent suivre (volume du mastering…) : on attend qu'ils soient tous finis
        hidden = wait(lambda: not w.busy_bar.isVisible(), 20)
        labels = [lb for lb in w.findChildren(QLabel) if lb.toolTip() and "ⓘ" in lb.text()]
        w.tabs.setCurrentIndex(0)
        assert shown and hidden, f"indicateur : visible {shown}, masqué ensuite {hidden}"
        assert len(labels) >= 12, f"{len(labels)} termes expliqués"
        return f"indicateur visible pendant le calcul · {len(labels)} termes expliqués au survol ({len(GLOSSARY)} définis)"

    @check("Thèmes visuels : les 6 démarrent et restent lisibles (WCAG)")
    def _():
        from app.theme import THEMES, contrast_ratio
        script = ("import sys; from PySide6.QtCore import QSettings; "
                  "QSettings('AmeliorateurMP3','app').setValue('theme', sys.argv[1]); sys.path.insert(0, sys.argv[2]); "
                  "import app.main as M; from app.theme import STYLE, THEME, ON_ACCENT, ACCENT, contrast_ratio; "
                  "from PySide6.QtWidgets import QApplication; a = QApplication([]); a.setStyleSheet(STYLE); "
                  "w = M.MainWindow(); w.show(); a.processEvents(); w.grab(); "
                  "print('OK', THEME, round(contrast_ratio(ON_ACCENT, ACCENT), 1)); w.confirm_close = False; w.close()")
        old = H.settings().value("theme", "Nuit")
        res, bad = [], []
        try:
            for name, pal in THEMES.items():
                bg, panel, p2, border, text, muted = pal[:6]
                worst = min(contrast_ratio(text, bg), contrast_ratio(text, panel), contrast_ratio(muted, panel),
                            contrast_ratio(muted, p2))
                out = subprocess.run([sys.executable, "-c", script, name, str(ROOT)], capture_output=True, text=True,
                                     encoding="utf-8", errors="replace", timeout=60)
                line = next((ln for ln in out.stdout.splitlines() if ln.startswith("OK")), "")
                btn = float(line.split()[-1]) if line else 0.0
                if not line or worst < 4.5 or btn < 4.5:
                    bad.append(f"{name} (démarrage {'ok' if line else 'ÉCHEC'}, texte {worst:.1f}, boutons {btn:.1f})")
                res.append(f"{name} {min(worst, btn):.1f}")
        finally:
            H.set_("theme", old)
        assert not bad, "; ".join(bad)
        return "contraste minimal par thème (≥ 4,5 exigé) : " + ", ".join(res)

    # ------------------------------------------------------------------
    category("3n. Restauration IA des fichiers compressés (Apollo)")
    from app import restore as RST

    @check("Modèle Apollo : empreinte vérifiée, chargé sans code exécutable")
    def _():
        p = RST.ensure_weights()
        head = p.read_bytes()[:8]
        model, dev = RST.load_model()
        n = sum(t.numel() for t in model.parameters())
        assert p.suffix == ".safetensors" and int.from_bytes(head, "little") < 10_000_000, "format inattendu"
        return f"{p.stat().st_size / 1e6:.1f} Mo safetensors · {n / 1e6:.1f} M paramètres · sur {dev}"

    @check("Détection des sources compressées (restauration utile ou non)")
    def _():
        wav = tmp / "sans_perte.wav"
        sf.write(wav, np.zeros((SR, 2), np.float32), SR)
        flac = tmp / "sans_perte.flac"
        sf.write(flac, np.zeros((SR, 2), np.float32), SR)
        assert S.is_lossy(src), "MP3 non reconnu"
        assert not S.is_lossy(wav) and not S.is_lossy(flac), "WAV/FLAC pris pour compressés"
        return "MP3 → restauration proposée · WAV/FLAC → inutile, ignorée"

    @check("Restauration mesurée : aigus recréés, volume et crête maîtrisés")
    def _():
        from app.studio import compose as C
        p = C.Pattern(bars=4)
        C.apply_style(p, "House (124)")
        ref = C.render(p, loop=False, repeats=1)["mix"][:, : 12 * SR] * 0.7
        wav, mp3 = tmp / "ref_apollo.wav", tmp / "ref_apollo.mp3"
        sf.write(wav, ref.T, SR, subtype="FLOAT")
        subprocess.run([S.find_ffmpeg(), "-y", "-v", "error", "-i", str(wav), "-c:a", "libmp3lame", "-b:a", "96k",
                        str(mp3)], check=True, creationflags=S._NO_WINDOW)
        deg = S.decode(mp3)[:, : ref.shape[1]]
        rest = RST.restore(deg, chunk_s=5.0)

        def hf(x):
            s = np.abs(np.fft.rfft(x[0])) ** 2
            f = np.fft.rfftfreq(x.shape[1], 1 / SR)
            return 10 * np.log10(s[f >= 16000].sum() / s.sum() + 1e-20)

        def lsd_hi(a, b):
            n, w = 2048, np.hanning(2048)
            f = np.fft.rfftfreq(n, 1 / SR)
            band = (f >= 12000) & (f < 20000)
            d = [np.sqrt(np.mean((10 * np.log10(np.abs(np.fft.rfft(a[0, i:i + n] * w))[band] ** 2 + 1e-10)
                                  - 10 * np.log10(np.abs(np.fft.rfft(b[0, i:i + n] * w))[band] ** 2 + 1e-10)) ** 2))
                 for i in range(0, min(a.shape[1], b.shape[1]) - n, n)]
            return float(np.mean(d))
        assert rest.shape == deg.shape and np.isfinite(rest).all(), "sortie invalide"
        n = min(ref.shape[1], rest.shape[1])
        d_mp3, d_rest = lsd_hi(ref[:, :n], deg[:, :n]), lsd_hi(ref[:, :n], rest[:, :n])
        lvl = db(np.sqrt(np.mean(rest ** 2))) - db(np.sqrt(np.mean(deg ** 2)))
        assert d_rest < d_mp3 * 0.6, f"aigus non améliorés ({d_mp3:.1f} → {d_rest:.1f} dB)"
        assert abs(lvl) < 1.5, f"volume modifié de {lvl:+.1f} dB"
        assert np.abs(rest).max() < 1.0, "saturation"
        return (f"écart à l'original 12-20 kHz : MP3 {d_mp3:.0f} dB → restauré {d_rest:.0f} dB · énergie > 16 kHz "
                f"{hf(deg):.0f} → {hf(rest):.0f} dB (original {hf(ref):.0f}) · volume {lvl:+.1f} dB")

    @check("Améliorer : instruments extraits du son restauré, A reste l'original")
    def _():
        orig, stems = S.separate(src, restore=True)
        restored = S.restored_audio(src, orig)
        n = min(s.shape[1] for s in stems.values())
        total = sum(stems.values())
        err_r = db(np.sqrt(np.mean((total - restored[:, :n]) ** 2)))
        assert np.array_equal(orig, S.decode(src)), "A n'est plus le fichier d'origine"
        assert err_r < -90, f"somme des pistes ≠ son restauré ({err_r:.0f} dB)"
        chk = w.restore_chk
        assert RST.CREDIT in chk.toolTip(), "attribution Apollo absente"
        return f"pistes = son restauré (écart {err_r:.0f} dB) · A = original exact · crédit et licence affichés"

    @check("Studio : restauration IA d'un morceau, annulable (Ctrl+Z)")
    def _():
        st = w.studio
        c = next(c for t in st.project.tracks for c in t.clips)
        before = (c.source, c.length)
        st.apply_restore(c.id)
        assert wait(lambda: "restauré IA" in st.project.find_clip(c.id)[1].name or
                    st.project.find_clip(c.id)[1].source != before[0], 120), "restauration non appliquée"
        _, c2 = st.project.find_clip(c.id)
        ok_len = c2.length == before[1]
        st.project.undo()
        _, c3 = st.project.find_clip(c.id)
        assert ok_len, f"durée modifiée ({before[1]} → {c2.length})"
        assert (c3.source, c3.length) == before, "annulation incomplète"
        return f"« {c2.name} » · même durée · annulé correctement"

    # ------------------------------------------------------------------
    category("3o. Passerelles IA (NVIDIA, AMD, Intel, DirectML, processeur) et mises à jour sûres")
    from app import ia as IA

    @check("Moteurs détectés et choix automatique (seules les cartes validées sont utilisées)")
    def _():
        bs = IA.backends()
        assert bs[-1]["cle"] == "cpu", "le processeur doit toujours être disponible en dernier recours"
        fake = {"cle": "dml", "famille": "dml", "carte": "Carte d'essai jamais testée", "vram_go": 0.0, "index": 0}
        IA.backends.cache_clear()
        orig = IA.backends
        try:
            IA.backends = lambda: [fake] + bs           # une carte inconnue ne doit pas être choisie d'office
            chosen = IA.best("separation")["cle"]
        finally:
            IA.backends = orig
        assert chosen != "dml", "carte non qualifiée choisie"
        return (" · ".join(IA.label(b) for b in bs) + f" · séparation → {H.ai_device('separation')}, "
                f"restauration → {H.ai_device('restauration')} · carte non testée ignorée")

    @check("Passerelle DirectML : calcul d'Apollo réécrit à l'identique (bit à bit)")
    def _():
        import torch
        from app.restore.apollo_model import Roformer
        rf = Roformer(256, 256, num_head=8, window=100, causal=False)
        f = torch.randn(3, 8, 50, 32)
        new = rf._add_rotary_sequence(f)
        T, N = f.shape[-2:]
        fr = f.reshape(-1, T, N)
        neg = (torch.flip(fr.reshape(-1, N // 2, 2), [-1]) * torch.tensor([-1.0, 1.0]).reshape(1, 1, 2)).reshape(-1, T, N)
        old = (fr * rf.cos_freq[:T].unsqueeze(0) + neg * rf.sin_freq[:T].unsqueeze(0)).reshape(f.shape)
        assert torch.equal(new, old), "résultat différent de l'original"
        return "rotation de position identique à l'original · FFT sur processeur pour les cartes sans nombres complexes"

    @check("Contrôle de mise à jour : même son reconnu, son modifié refusé")
    def _():
        from app import verif as V
        a = V.mesurer()
        b = {k: v.copy() for k, v in a.items()}
        assert not V.comparer(a, b), "faux positif sur un résultat identique"
        b["separation"] = b["separation"] + 1e-3 * np.random.default_rng(0).standard_normal(b["separation"].shape)
        b["lufs"] = b["lufs"] + 0.5
        pb = V.comparer(a, b)
        assert len(pb) >= 2, f"différences non détectées : {pb}"
        return f"identique → accepté · modifié → refusé ({len(pb)} problèmes : {pb[0][:50]}…)"

    @check("Mises à jour : sans Internet rien ne se passe ; avec, proposées sans rien installer")
    def _():
        from app import mises_a_jour as MAJ
        assert MAJ._ver_tuple("2.10.1") > MAJ._ver_tuple("2.9.9") and MAJ._ver_tuple("2.8.0+cu128") == (2, 8, 0)
        w.updates = []          # la vraie recherche (20 s après l'ouverture) a pu trouver des mises à jour
        w.update_btn.hide()
        w._on_updates([{"hors_ligne": True}])
        assert not w.update_btn.isVisible()
        fake = [{"nom": "scipy", "actuel": "1.0", "nouveau": "9.0", "type": "auto", "note": ""},
                {"nom": "PyTorch (moteur d'IA)", "actuel": "2.8", "nouveau": "9.0", "type": "info", "note": "x"}]
        w._on_updates(fake)
        pump(0.2)
        shown, txt = w.update_btn.isVisible(), w.update_btn.text()
        w.updates = []
        w.update_btn.hide()
        assert shown and "(2)" in txt, f"notification absente ({txt})"
        online = MAJ.en_ligne()
        return f"hors ligne : silencieux · notification « {txt.strip()} » · Internet ici : {'oui' if online else 'non'}"

    @check("Nouvelle version de l'application signalée (GitHub), jamais une ancienne")
    def _():
        import json as _json
        import app as APP
        from app import mises_a_jour as MAJ
        real_get = MAJ._get
        def fake(tag, draft=False):
            return lambda *a, **k: _json.dumps({"tag_name": tag, "draft": draft, "prerelease": False,
                                                "html_url": f"https://github.com/{APP.DEPOT}/releases/tag/{tag}"})
        try:
            MAJ._get = fake("v99.0.0")
            new = MAJ.nouvelle_version()
            MAJ._get = fake("v" + APP.VERSION)
            same = MAJ.nouvelle_version()
            MAJ._get = fake("v0.1.0")
            old = MAJ.nouvelle_version()
            MAJ._get = fake("v99.0.0", draft=True)
            draft = MAJ.nouvelle_version()
        finally:
            MAJ._get = real_get
        assert new and new["type"] == "app" and new["nouveau"] == "99.0.0", f"non détectée : {new}"
        assert same is None and old is None and draft is None, "version égale, ancienne ou brouillon proposée"
        w._on_updates([new])
        pump(0.2)
        shown, status = w.update_btn.isVisible(), w.status_lbl.text()
        w.updates = []
        w.update_btn.hide()
        assert shown and "99.0.0" in status, f"pas de notification ({status})"
        return f"version {APP.VERSION} → 99.0.0 signalée ; égale, ancienne et brouillon ignorées"

    # ------------------------------------------------------------------
    category("3g. Disposition adaptée à l'écran et aide")
    from PySide6.QtCore import QRect

    def layout_ok(widgets, page):
        """Chaque élément est visible, de taille utile, entier dans sa page (qui peut défiler)
        et ne déborde pas en largeur."""
        bad = []
        for name, wd in widgets.items():
            r = QRect(wd.mapTo(page, QPoint(0, 0)), wd.size())
            if not wd.isVisible() or r.width() < 30 or r.height() < 20 or not page.rect().contains(r):
                bad.append(f"{name} {r.width()}×{r.height()}")
            if r.right() > w.width():
                bad.append(f"{name} dépasse en largeur")
        return bad

    sizes = {"normal": (1400, 900), "ultra-large": (2400, 950), "portrait": (820, 1250),
             "étroite": (760, 700), "petit portable": (1280, 700)}
    for label, (ww, hh) in sizes.items():
        @check(f"Fenêtre {label} ({ww}×{hh})")
        def _(ww=ww, hh=hh):
            st.player.pause()
            w.player.pause()
            if w.isMinimized() or w.isMaximized():
                w.showNormal()              # une fenêtre réduite ou agrandie ignore les changements de taille
                pump(0.3)
            w.resize(ww, hh)
            pump(0.3)
            mode = w.layout_mode
            w.tabs.setCurrentIndex(0)
            pump(0.2)
            pg = w.enhance_page
            bad = layout_ok({"scène": w.stage, "lecture": w.play_big, "A/B": w.ab, "exporter": w.export_btn,
                             "forme d'onde": w.wave, "ambiances": w.cards["Naturel"]}, pg)
            s = QRect(w.stage.mapTo(pg, QPoint(0, 0)), w.stage.size())
            p = QRect(w.side.mapTo(pg, QPoint(0, 0)), w.side.size())
            if s.intersects(p):
                bad.append("scène et réglages se chevauchent")
            if w.stage.height() < 250:
                bad.append(f"scène écrasée ({w.stage.height()} px)")
            w.tabs.setCurrentIndex(1)
            pump(0.2)
            bad += layout_ok({"ligne de temps": st.timeline, "réglages Studio": st.right,
                              "exporter (Studio)": st.export_btn, "lecture (Studio)": st.play_btn}, w.studio_page)
            if st.timeline.height() < 190:
                bad.append(f"ligne de temps écrasée ({st.timeline.height()} px)")
            w.tabs.setCurrentIndex(2)
            pump(0.2)
            w.composer.show_lane("bass")
            pump(0.1)
            bad += layout_ok({"piano-roll": w.composer.roll, "réglages du son": w.composer.side,
                              "lecture (Composer)": w.composer.play_btn, "exporter (Composer)": w.composer.export_btn,
                              "envoyer au Studio": w.composer.studio_btn}, w.composer_page)
            w.composer.show_lane("drums")
            w.tabs.setCurrentIndex(0)
            assert not bad, f"[{w.width()}×{w.height()}, {mode}] " + ", ".join(bad)
            expected = M.MainWindow.layout_for(ww, hh)
            got = f"{w.width()}×{w.height()}"
            if (w.width(), w.height()) != (ww, hh):
                # l'écran ne permet pas cette taille : on vérifie la disposition obtenue
                return f"écran limité → testé en {got}, disposition « {mode} », tout est visible"
            assert mode == expected, f"disposition « {mode} » au lieu de « {expected} »"
            return f"disposition « {mode} », tout est visible"

    @check("Taille de départ adaptée à l'écran")
    def _():
        w.fit_to_screen()
        pump(0.2)
        scr = w.screen().availableGeometry()
        geo = w.frameGeometry()
        assert scr.contains(geo.adjusted(8, 8, -8, -8)), f"fenêtre {geo.width()}×{geo.height()} dépasse l'écran"
        return f"{w.width()}×{w.height()} sur un écran de {scr.width()}×{scr.height()}"

    @check("Aide : sujets, recherche et F1 contextuel")
    def _():
        from app.help import TOPICS
        w.tabs.setCurrentIndex(1)
        focus_window()
        QTest.keyClick(w, Qt.Key_F1)
        pump(0.3)
        dlg = w.help_dlg
        assert dlg is not None and dlg.isVisible(), "F1 n'ouvre pas l'aide"
        key = dlg.list.currentItem().data(Qt.UserRole)
        assert key == "studio_ajouter", f"sujet ouvert : {key}"
        n = dlg.topic_count()
        assert n == len(TOPICS), f"{n} sujets affichés sur {len(TOPICS)}"
        dlg.search.setText("micro")
        found = [dlg.list.item(i).text().strip() for i in range(dlg.list.count()) if dlg.list.item(i).data(Qt.UserRole)]
        assert any("micro" in f.lower() for f in found), found
        dlg.search.setText("xyzintrouvable")
        assert dlg.topic_count() == 0
        dlg.search.clear()
        dlg.close()
        w.tabs.setCurrentIndex(0)
        return f"{n} sujets · « micro » → {len(found)} résultat(s)"

    # ------------------------------------------------------------------
    category("4. Stabilité")
    st.player.pause()
    w.tabs.setCurrentIndex(0)
    pump(0.2)

    @check(f"Endurance : {endurance_s} s de lecture + manipulations")
    def _():
        if not w.player.playing:
            w.toggle_play()
        pump(1)
        w.player.xruns, w.player.max_cb_ms = 0, 0.0
        ram0 = ram_mb()
        rng = random.Random(1)
        actions = 0
        t = time.time()
        while time.time() - t < endurance_s:
            a = rng.randrange(8)
            if a == 0:
                w._toggle_ab()
            elif a == 1:
                w._choose_preset(rng.choice(["Naturel", "Large / immersif", "Neutre"]))
            elif a == 2:
                w.int_slider.setValue(rng.randrange(0, 151))
            elif a == 3:
                w.stage.pan_changed.emit(rng.choice(list(w.stems)), rng.uniform(-1, 1))
            elif a == 4:
                w.stage.width_changed.emit(rng.choice(list(w.stems)), rng.uniform(0, 2))
            elif a == 5:
                w._seek_frac(rng.random() * 0.9)
            elif a == 6:
                w.stem_sliders[(rng.choice(list(w.stems)), "reverb")][0].setValue(rng.randrange(0, 41))
            else:
                w._set_master("grave", rng.uniform(-6, 6))
            actions += 1
            if not w.player.playing:
                w.toggle_play()
            pump(0.15)
        ctx["max_cb_ms"] = w.player.max_cb_ms
        ctx["ram_growth"] = ram_mb() - ram0
        assert w.player.error is None, f"erreur lecteur {w.player.error}"
        assert not errors, errors
        status = OK if w.player.xruns == 0 else (WARN if w.player.xruns <= 2 else FAIL)
        return status, f"{actions} actions, {w.player.xruns} coupure(s) audio, aucune erreur"

    @check("Rafale de 60 sauts dans le morceau")
    def _():
        for _ in range(60):
            w._seek_frac(random.random() * 0.8)
            pump(0.02)
        pump(0.5)
        assert w.player.playing and w.player.error is None
        return "lecture toujours active"

    @check("Ouvrir un fichier corrompu pendant la lecture")
    def _():
        before = w.path
        errors.clear()
        print("    (le message d'erreur qui suit est normal : c'est ce que le test provoque)", flush=True)
        w.load_file(str(corrupt))
        assert wait(lambda: not w.worker.isRunning(), 30)
        pump(0.2)
        assert errors, "aucun message d'erreur affiché"
        assert w.path == before, "le morceau courant a été remplacé par le fichier invalide"
        assert w.params is not None and w.play_btn.isEnabled(), "application inutilisable"
        w._seek_frac(0.2)
        w.toggle_play()
        pump(1)
        assert w.player.playing, "relecture impossible"
        return "message affiché, morceau précédent conservé"

    @check("Changer de morceau pendant la lecture")
    def _():
        w.load_file(str(src))
        assert wait(lambda: not w.worker.isRunning(), 60)
        pump(0.5)
        w.toggle_play()
        pump(1)
        assert w.player.playing and w.player.pos > 0
        return "ok"

    @check("Pas de fuite de mémoire pendant l'endurance")
    def _():
        g = ctx.get("ram_growth", 0)
        assert g < 200, f"+{g:.0f} Mo"
        return (OK if g < 80 else WARN), f"{g:+.0f} Mo"

    # ------------------------------------------------------------------
    @check(f"Studio : {endurance_s // 2} s de lecture + éditions au hasard")
    def _():
        errors.clear()
        w.player.pause()
        w.tabs.setCurrentIndex(1)
        st.seek(0)
        st.toggle_play()
        rng = random.Random(9)
        n = 0
        t = time.time()
        while time.time() - t < endurance_s / 2:
            tracks = [x for x in st.project.tracks if x.clips]
            tr = rng.choice(tracks)
            c = rng.choice(tr.clips)
            a = rng.randrange(8)
            if a == 0:
                st.project.split_clip(c.id, c.pos + c.length // 2)
            elif a == 1:
                st.project.checkpoint()
                st.project.move_clip(c.id, max(0, c.pos + rng.randint(-SR, SR)))
            elif a == 2:
                st.undo()
            elif a == 3:
                tr.fx = V.preset_fx(rng.choice(list(V.VOICE_PRESETS)))
            elif a == 4:
                st._set_ms(rng.choice(["chaleur", "clarte", "punch"]), rng.uniform(0, 1))
            elif a == 5:
                st.toggle_ab()
            elif a == 6:
                st.seek(rng.randrange(0, max(1, st.project.duration())))
            else:
                tr.mute = not tr.mute
            n += 1
            if not st.player.playing:
                st.toggle_play()
            pump(0.15)
        st.toggle_play()
        assert st.player.error is None, f"erreur {st.player.error}"
        assert not errors, errors
        w.tabs.setCurrentIndex(0)
        return f"{n} éditions pendant la lecture, aucune erreur"

    @check(f"Composer : {endurance_s // 3} s de lecture + éditions au hasard")
    def _():
        errors.clear()
        st.player.pause()
        w.tabs.setCurrentIndex(2)
        cp.player.play()
        rng = random.Random(11)
        n = 0
        t = time.time()
        while time.time() - t < endurance_s / 3:
            a = rng.randrange(7)
            if a == 0:
                key = rng.choice([k for k, _, _ in CP.DRUM_ROWS])
                cp._snapshot()
                cp.pattern.drums[key][rng.randrange(cp.pattern.steps)] ^= 1
                cp._edited()
            elif a == 1:
                cp._snapshot()
                cp.pattern.bass.notes.append((rng.randrange(cp.pattern.steps), 2, CP.snap_to_scale(cp.pattern, 36 + rng.randrange(20))))
                cp._edited()
            elif a == 2:
                cp.undo()
            elif a == 3:
                cp.bpm.setValue(rng.choice([90, 124, 140, 174]))
            elif a == 4:
                cp.show_lane(rng.choice(["drums", "bass", "lead"]))
            elif a == 5:
                cp.vary()
            else:
                cp._style(rng.randrange(1, cp.style.count()))
            n += 1
            pump(0.15)
        cp.player.pause()
        assert not errors, errors
        assert cp.player.buf.shape[1] > 1000 and np.isfinite(cp.player.buf).all()
        w.tabs.setCurrentIndex(0)
        return f"{n} éditions pendant la lecture, aucune erreur"

    category("5. Efficacité")

    @check("Vitesse de calcul d'une boucle (Composer)")
    def _():
        ms = ctx.get("compose_ms", 0)
        status = OK if ms < 400 else (WARN if ms < 900 else FAIL)
        return status, f"{ms:.0f} ms par boucle d'une mesure (réaction aux modifications)"

    @check("Vitesse de l'autotune")
    def _():
        x = ctx.get("autotune_x", 0)
        return (OK if x > 5 else WARN), f"x{x:.0f} temps réel"

    @check("Vitesse du mixage Studio (toutes pistes + effets + mastering)")
    def _():
        from app.studio.engine import Mixer
        mx = Mixer(st.project)
        m = MS.Master(copy.deepcopy(MS.DEFAULT))
        for tr in st.project.tracks:
            tr.fx = V.preset_fx("Voix pop claire")
        n = 0
        t = time.perf_counter()
        for i in range(0, 10 * SR, 4096):
            m.process(mx.process(i, 4096))
            n += 4096
        x = (n / SR) / (time.perf_counter() - t)
        status = OK if x > 10 else (WARN if x > 3 else FAIL)
        return status, f"x{x:.0f} temps réel avec {len(st.project.tracks)} pistes et effets sur chacune"
    dur = ctx["dur"]

    @check("Vitesse de séparation IA")
    def _():
        x = dur / ctx["sep_s"]
        status = OK if x >= 2 else WARN
        return status, f"{ctx['sep_s']:.1f} s pour {dur:.0f} s de musique (x{x:.1f} temps réel)"

    @check("Vitesse du moteur de mixage")
    def _():
        p = E.make_params(list(stems), "Large / immersif", ref_lufs=ref)
        t = time.perf_counter()
        E.render(small, p, block=4096)
        x = (small["vocals"].shape[1] / SR) / (time.perf_counter() - t)
        assert x > 10, f"x{x:.0f}"
        return f"x{x:.0f} temps réel"

    @check("Temps de calcul audio par bloc (marge anti-coupure)")
    def _():
        budget = P.BLOCK / SR * 1000
        m = ctx.get("max_cb_ms", 0)
        ratio = m / budget
        status = OK if ratio < 0.5 else (WARN if ratio < 0.8 else FAIL)
        return status, f"max {m:.0f} ms sur {budget:.0f} ms disponibles ({ratio*100:.0f} %)"

    @check("Fluidité de l'animation")
    def _():
        from app import widgets as Wd
        stats = {}
        targets = {"scène": w.stage, "spectre": w.spectrum, "forme d'onde": w.wave, "bouton": w.play_btn}
        for name, wd in targets.items():
            times = []
            for _ in range(20):
                t = time.perf_counter()
                wd.grab()
                times.append((time.perf_counter() - t) * 1000)
            stats[name] = sorted(times)[len(times) // 2]
        total = sum(stats.values()) + 1.0
        fps = min(30, 1000 / total)
        status = OK if total < 20 else (WARN if total < 33 else FAIL)
        detail = ", ".join(f"{k} {v:.1f} ms" for k, v in stats.items())
        return status, f"{total:.1f} ms/image → {fps:.0f} img/s possibles ({detail})"

    @check("Vitesse d'export")
    def _():
        s = ctx.get("export_s", 0)
        per_min = s / (dur / 60)
        status = OK if per_min < 10 else WARN
        return status, f"{s:.1f} s pour {dur:.0f} s ({per_min:.1f} s par minute de musique)"

    @check("Démarrage de l'application")
    def _():
        s = ctx["startup_s"]
        return (OK if s < 5 else WARN), f"{s:.1f} s"

    w.player.stop()
    w.close()
    app.processEvents()
    return finish(args, t_start, tmp)


def finish(args, t_start, tmp):
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    total = time.perf_counter() - t_start
    n_ok = sum(1 for r in R.rows if r[2] == OK)
    n_w = sum(1 for r in R.rows if r[2] == WARN)
    n_f = sum(1 for r in R.rows if r[2] == FAIL)
    print(f"\nRésultat : {n_ok} réussis, {n_w} avertissement(s), {n_f} échec(s) — {total:.0f} s")
    report = ROOT / "rapport_tests.html"
    write_report(report, total)
    print(f"Rapport : {report}")
    if not args.sans_ouvrir:
        os.startfile(report)
    return 1 if n_f else 0


def write_report(path: Path, total: float):
    colors = {OK: "#22c55e", WARN: "#f59e0b", FAIL: "#ef4444"}
    n_ok = sum(1 for r in R.rows if r[2] == OK)
    n_w = sum(1 for r in R.rows if r[2] == WARN)
    n_f = sum(1 for r in R.rows if r[2] == FAIL)
    verdict = ("Tout fonctionne" if not n_f and not n_w else
               "Fonctionne, avec des points à surveiller" if not n_f else "Des problèmes ont été détectés")
    vcol = colors[FAIL] if n_f else colors[WARN] if n_w else colors[OK]
    rows_html, cur = [], None
    for cat, name, st, detail, d in R.rows:
        if cat != cur:
            rows_html.append(f"<tr class='cat'><td colspan='4'>{html.escape(cat)}</td></tr>")
            cur = cat
        rows_html.append(
            f"<tr><td><span class='pill' style='background:{colors[st]}'>{st}</span></td>"
            f"<td>{html.escape(name)}</td><td class='det'>{html.escape(detail)}</td><td class='num'>{d:.1f} s</td></tr>")
    path.write_text(f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rapport de tests</title><style>
:root {{ --bg:#0d0f16; --panel:#151824; --border:#262b3d; --text:#e8eaf2; --muted:#8a90a6; }}
@media (prefers-color-scheme: light) {{ :root {{ --bg:#f6f7fb; --panel:#fff; --border:#e3e6ef; --text:#151824; --muted:#5d6377; }} }}
body {{ background:var(--bg); color:var(--text); font-family:"Segoe UI",system-ui,sans-serif; margin:0; padding:32px 16px; }}
main {{ max-width:1000px; margin:auto; }}
h1 {{ margin:0 0 4px; font-size:26px; }} .sub {{ color:var(--muted); margin-bottom:24px; }}
.verdict {{ background:var(--panel); border:1px solid var(--border); border-left:6px solid {vcol};
  border-radius:12px; padding:18px 20px; margin-bottom:20px; display:flex; gap:28px; flex-wrap:wrap; align-items:center; }}
.verdict b {{ font-size:19px; }} .count {{ font-size:15px; color:var(--muted); }} .count strong {{ font-size:22px; color:var(--text); }}
.wrap {{ overflow-x:auto; background:var(--panel); border:1px solid var(--border); border-radius:12px; }}
table {{ border-collapse:collapse; width:100%; font-size:14px; }}
td {{ padding:9px 12px; border-top:1px solid var(--border); vertical-align:top; }}
tr.cat td {{ background:var(--bg); font-weight:700; color:var(--muted); text-transform:uppercase; font-size:12px; letter-spacing:.5px; }}
.pill {{ color:#fff; font-size:11px; font-weight:700; padding:3px 8px; border-radius:20px; white-space:nowrap; }}
.det {{ color:var(--muted); }} .num {{ text-align:right; color:var(--muted); white-space:nowrap; font-variant-numeric:tabular-nums; }}
</style></head><body><main>
<h1>Améliorateur MP3 — rapport de tests</h1>
<div class="sub">{dt.datetime.now():%d/%m/%Y %H:%M} · {html.escape(platform.platform())} · durée {total:.0f} s</div>
<div class="verdict"><b>{verdict}</b>
<span class="count"><strong>{n_ok}</strong> réussis</span>
<span class="count"><strong>{n_w}</strong> avertissement(s)</span>
<span class="count"><strong>{n_f}</strong> échec(s)</span></div>
<div class="wrap"><table>{''.join(rows_html)}</table></div>
</main></body></html>""", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
