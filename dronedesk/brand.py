"""The product's name and the few strings that carry it, in one place.

The product is DroneDesk. Two things deliberately keep their old names, because changing them would break something
that works for the user already:

* the name she answers to: the wake word "Нори" (settings `wake.strong`, the recognisers, the tests). The product
  is DroneDesk, the voice that wakes it up is Нори;
* the data folder `%APPDATA%\\NORI2` and the files in it (`nori.log`, `nori.lock`). Renaming it would orphan the
  settings, aliases and avatars.

Everywhere else in the code "nori" / "Нори" means the character Nori Doorman, never the product.
"""

PRODUCT = "DroneDesk"
WAKE_NAME = "Нори"  # what the user says to wake her; also her name in the speech bubble
TAGLINE = "Локальный голосовой помощник для Windows"
DATA_FOLDER = "NORI2"  # %APPDATA% subfolder: kept on purpose (see above)
