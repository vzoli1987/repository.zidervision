LowRamCleaner 2.1.5 – ZiDER ViSiON

TELEPÍTÉS
1. A ZIP-ben a LowRamCleaner2 mappa tartalma legyen közvetlenül a ZIP gyökérben: addon.xml, default.py, service.py és resources/.
2. Kodi: Kiegészítők > Kiegészítő böngésző > Telepítés ZIP-fájlból.
3. Nyisd meg a kiegészítő beállításait az automatikus működéshez.

ÚJDONSÁG
- Távirányítóval kezelhető grafikus dashboard.
- Tárhely- és RAM-kártyák, vizsgált területek, fájl-/mappaszámok és hibák.
- Újraellenőrzés, részletes jelentés, külön jóváhagyásos takarítás.

BIZTONSÁG
- Alapértelmezésben minden automatikus kapcsoló KI.
- Az automatikus törlés külön kapcsoló, alapértelmezésben KI.
- A Kodi temp könyvtárát és a Textures13.db adatbázist nem törli.
- A kiválasztott célok: bélyegkép-cache és addon telepítőcsomagok.
- A néma automatikus törlés csak akkor fut, ha az auto_delete kapcsolót külön BE állítod.
- Leállításkori futás Android TV-n nem garantálható.

NAPLÓ
A Kodi kodi.log fájljában keress rá: LowRamCleaner

JAVÍTÁS 2.1.5
- Javítva: hiányzó struct modul import, amely a grafikus háttérkép előállításakor NameError hibát okozott.

JAVÍTÁS 2.1.5
- Pótolva a hiányzó zlib import.
- A dashboard gombjai 2x2-es, távirányítóbarát elrendezést kaptak.
- Javítva a fel/le/balra/jobbra fókusznavigáció.
- A gombműveletek hibáit külön párbeszédablak és kodi.log bejegyzés jelzi.
