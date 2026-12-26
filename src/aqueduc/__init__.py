"""Aqueduc: one collection of public data for the apps that delegate theirs, and its readers for an app that runs alone.

    import aqueduc
    got = aqueduc.prices(["ecb:EUR/USD", "binance:BTC/EUR"], personal=True, cache=folder)

``prices``, ``Prices``, ``Direct`` and ``__version__`` are what another app may rely on; the rest may change.
"""

__version__ = "0.2.0"  # before the imports: the readers say it to their sources

from .embed import Prices, prices  # noqa: E402
from .raw import Direct  # noqa: E402

__all__ = ["Direct", "Prices", "__version__", "prices"]
