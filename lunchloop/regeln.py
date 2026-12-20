"""Weiterleitung auf den gemeinsamen Bestellkern: `lunchloop.regeln` ist dasselbe Modul wie `lunchloop.bestellkern.regeln`.

Bleibt, damit bisherige Importe und Tests ohne Änderung laufen (auch `patch.object` wirkt auf den Kern). Entfällt in Paket 6.
"""

import sys

from .bestellkern import regeln as _kern

sys.modules[__name__] = _kern
