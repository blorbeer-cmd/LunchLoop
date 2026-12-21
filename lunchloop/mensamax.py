"""Weiterleitung auf den gemeinsamen Bestellkern: `lunchloop.mensamax` ist dasselbe Modul wie `lunchloop.bestellkern.mensamax`.

Bleibt, damit bisherige Importe und Tests ohne Änderung laufen (auch `patch.object` wirkt auf den Kern). Entfällt in Paket 6.
"""

import sys

from .bestellkern import mensamax as _kern

sys.modules[__name__] = _kern
