"""Explications en langage courant des termes techniques (affichées au survol)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

GLOSSARY = {
    # mastering
    "Chaleur": "Les graves : plus de chaleur = son plus rond et plus « gros ».",
    "Présence": "Les médiums aigus, où se trouvent la voix et les détails : plus de présence = voix plus en avant.",
    "Clarté": "Les aigus : plus de clarté = son plus brillant et aéré (trop = agressif).",
    "Punch": "Compression : rend le son plus dense et régulier. Trop de punch écrase les nuances.",
    "Largeur": "Étendue gauche-droite du son. Au-delà de 120 %, le son peut sembler creux.",
    "Volume final": "Volume perçu en LUFS (norme internationale). Plus le nombre est proche de 0, plus c'est "
                    "fort. Spotify et YouTube ramènent tout à −14 LUFS : inutile d'aller beaucoup plus fort.",
    # voix
    "Compression": "Rend la voix plus régulière : les passages faibles ressortent, les forts sont adoucis.",
    "Brillance": "Les aigus de la voix : plus de brillance = voix plus claire et intelligible.",
    "Doubleur": "Ajoute de légères copies de la voix : effet de chœur, voix plus large.",
    "Écho": "Répétitions de la voix dans le temps (comme en montagne).",
    "Réverb": "Résonance d'une pièce : petite = proche et intime, grande = salle de concert.",
    # synthés
    "Filtre": "Ferme ou ouvre les aigus du son : fermé = sourd et sombre, ouvert = brillant.",
    "Résonance": "Accentue la fréquence du filtre : son plus « sifflant », caractéristique des basses électro.",
    "Grain": "Saturation : ajoute du mordant et de l'énergie, comme un ampli poussé.",
    "Wobble": "Le filtre s'ouvre et se ferme en rythme : l'effet « wob-wob » des basses dubstep et neurofunk.",
    "Glisse": "La note glisse vers la suivante au lieu de sauter (portamento).",
    "Volume": "Niveau de cette partie dans le mix.",
}


def explained(text: str) -> QLabel:
    """Étiquette avec son explication au survol (et un petit repère « ⓘ »)."""
    tip = GLOSSARY.get(text)
    lab = QLabel(f"{text} <span style='color:#8a90a6'>ⓘ</span>" if tip else text)
    lab.setTextFormat(Qt.RichText)
    if tip:
        lab.setToolTip(tip)
        lab.setCursor(Qt.WhatsThisCursor)
    return lab
