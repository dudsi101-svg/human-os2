"""Próby na sobie (N-of-1) — warstwa aplikacyjna KuSobieOS.

Reguły należą do Core (`hos_engine.experiment_engine`). Ten pakiet ich NIE
powtarza: tłumaczy wiersze bazy na obiekty Core, woła Core i zapisuje
wynik. Każda odmowa Core jest obiektem wyniku, nie wyjątkiem, i zatrzymuje
operację PRZED zmianą stanu — to ten sam wzorzec „twarda bramka przed
oceną", co w Jądrze Dowodu.
"""

from .mostek import (
    BladProby,
    do_slownika,
    master_test_z_wiersza,
    utworz_wiersz,
    wczytaj,
    zapisz,
)

__all__ = [
    "BladProby",
    "do_slownika",
    "master_test_z_wiersza",
    "utworz_wiersz",
    "wczytaj",
    "zapisz",
]
