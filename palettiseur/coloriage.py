"""Heat map de masse : bornes de masse des colis (l'interpolation des couleurs se fait dans l'interface)."""

from __future__ import annotations

from .modeles import Palette


def heat_map(palettes: list[Palette]) -> dict:
    """Bornes de masse pour la heat map (valeurs, l'interpolation se fait dans l'interface)."""
    masses = [p.colis.masse for pal in palettes for p in pal.placements]
    if not masses:
        return {"min": 0, "max": 0}
    return {"min": min(masses), "max": max(masses)}
