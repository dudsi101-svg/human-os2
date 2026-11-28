"""Model siebie — warstwa aplikacyjna KuSobieOS.

Reguły epistemiczne (co jest deklaracją, co pomiarem, co hipotezą; że
poprawka nie nadpisuje historii; że sprzeczność rozstrzyga człowiek)
należą do `hos_engine.self_model`. Ten pakiet daje im trwałość per osoba
i postać dla interfejsu.
"""

from .serwis import BladModelu, BrakWpisu

__all__ = ["BladModelu", "BrakWpisu"]
