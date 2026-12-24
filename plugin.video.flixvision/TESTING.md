# FLiX ViSiON 1.0.22 — tesztelés

## 1.0.22 – az eredeti Sorozat.cc epizódforrás-folyamat portolása

A Sorozat.cc 1.0.0 addon mintájára a parser először a `getLinks(episode_num, episode_id, series_id)` műveletet keresi; csak ennek hiányában használ `setIframeUrl(episode_id, embed_id)` módot. A sorozatoldal Livewire `series.episode-links` komponense azonosítható, a CSRF token a forrásaddon meta tag formátumából is kiolvasható. A `getLinks` snapshotból csak a `link` és `storage` mezőt tartalmazó rekordokat listázzuk, mindet külön választható sorként. Az iframe-only rész az eredeti `setIframeUrl` útvonalat kapja. A források nem esnek át előzetes ResolveURL-szűrésen.

A célzott, csak olvasó élő próba az „Az aranykor” 1. évad 1. epizódjánál 3 storage-forrást kapott vissza. A teljes unit suite 90 tesztje sikeres. Videólejátszás és telepített Kodi 21.3 próba nem történt.

## 1.0.21 – Sorozat.cc hostok előzetes szűrésének kikapcsolása

A közös `only_resolvable` beállítás alapértelmezésben még a kiválasztás előtt kiszűrheti azokat a hostokat, amelyeket a ResolveURL `valid_url()` ellenőrzése nem ismer fel. A Sorozat.cc saját többforrásos viselkedése minden lekért szervert listáz; ezért ennél az adapter-route-nál a hostlistát előzetes kompatibilitásszűrés nélkül jelenítjük meg. A kiválasztott sor feloldását továbbra is a meglévő lejátszási route végzi; epizódra kattintáskor nincs közvetlen lejátszás.

Új regresszióteszt ellenőrzi, hogy aktív `only_resolvable=true` mellett a Sorozat.cc forrásai akkor is láthatók maradnak, ha az előzetes resolver-ellenőrzés sikertelen. A teljes suite 85 tesztje sikeres. Kodi 21.3 élő ellenőrzés nem történt.

## 1.0.20 – évad-, epizód- és forrásmappa

A Sorozat.cc sorozatoldala most évadmappákat listáz, nem lapítja össze a különböző évadok epizódjait. Az évadmappa megnyitása csak az adott évad részeit listázza; minden epizód további mappaként nyílik meg. Az epizódforrás-route több `getLinks`- és iframe-jelöltet ad át a meglévő hostlistának. A lejátszás csak egy konkrét forrás kiválasztásakor indul.

A regressziótesztek ellenőrzik az évadok kinyerését, a sorozat → évad → epizód útvonalat, a mappák `isFolder=true` és `IsPlayable=false` jelölését, a season-route dispatch-et és az összes forrás külön hostlistás megjelenítését. A teljes helyi suite-ban 84 teszt sikeres. Kodi 21.3-on végzett telepítési/lejátszási próba nem történt.

## 1.0.19 – Sorozat.cc epizódforrás-mappa

A Sorozat.cc epizódlista tételei mappák (`isFolder=true`, `IsPlayable=false`). Epizódra kattintáskor az addon lekéri az összes használható `getLinks` és iframe jelöltet, majd a meglévő hostlista-renderelővel külön könyvtárban jeleníti meg azokat. A videó csak egy konkrét hostlista-sor kiválasztásakor indul el. Üres/hibás forráslekérésnél a route mappaként zárul, nem küld üres `setResolvedUrl` hívást.

A regresszióteszt ellenőrzi, hogy az epizódmappa a `sorozatcc_episode` route-ra nyílik, az nem-playable mappaként szerepel, az összes kinyert hostot a meglévő forráslistának adja át, és a lista csak videóforrás kiválasztásakor lép a resolver útvonalra.

## 1.0.18 – Sorozat.cc kiegészítő forrás

A közös sorozatkatalógus továbbra is Mafab-alapú. A Sorozat.cc csak a Mafab-csoporthoz kapcsolódó kiegészítő forráskeresésben jelenik meg, pontos normalizált cím-/eredeticím-alias egyezés esetén; bizonytalan vagy csak részleges hasonlóságot mutató találat nem kerül a forrásválasztóba. A Livewire keresés a sorozatok szekcióját olvassa, az adatlap „Eredeti cím” mezője aliasokat ad, az összes elérhető évad epizódjai lapos, lejátszható listába kerülnek. Epizódválasztáskor a nyilvános `getLinks` válasz több URL-je és az iframe-jelölt egyetlen közvetlen queue-ba kerül a meglévő hostfeloldóhoz; nincs köztes hostlista-mappa.

A fixture tesztek ellenőrzik a Livewire keresési szekciót, az eredeticím-aliasokat, a több évados flattenelést és egyszeri parse-olást, a forráslinkek/iframe kinyerését, a belső URL-validációt, az alias-match pontosságát, a source-picker route-ot, a közvetlen lejátszás queue-t és az új dispatch-et. A csak olvasó élő smoke-próba 2026-12-16-án az „Az aranykor” keresésre 10 kártyát adott, azonosította a „The Gilded Age” eredeti címet, 4 évad 32 epizódját, és az első epizódhoz 3 host-URL-t és 1 iframe-jelöltet. Videó lejátszása nem történt.

## 1.0.17 – epizód kiválasztása közvetlen lejátszással

Az epizódlista elemei lejátszható Kodi-tételek, nem mappák. Kiválasztáskor az addon a meglévő forrás queue-t és ResolveURL/ZiderVision feloldót hívja meg; nem jelenít meg külön hostlistát. A queue az epizód médiatípusát, leírását, évét és poszterét is átadja a playernek. A regressziótesztek ellenőrzik a `IsPlayable=true` jelzést, a `isFolder=false` értéket és a közvetlen resolver route-ot.

## 1.0.16 – eredeti cím alias és epizódlink-összekapcsolás

A Mafab-sorozat csoport kiválasztásakor az addon az eredeti címre is keres a támogatott sorozatforrásokban. Az oldal címeiből az évadszámot normalizálja, a keresési találatok részletes adatlapján az explicit eredeti címet is kiolvassa, és csak pontosan egyező title-key/alias esetén adja hozzá a forrást. A JS-ben megadott rövid kulcs nem katalógusazonosító: az adatlap HTML `askPassword` kulcsával oldjuk fel a scriptben lévő videó URL-t. A MobLand HAR-pillanatkép parserpróbája 10 epizódot adott.

## 1.0.15 – Mafab-központú sorozatkatalógus

A közös sorozatfeed és keresés kizárólag Mafab-forrásból épül. A Filmek-Sorozatok.hu és CineNuovo.hu sorozatlistái a külön, oldalankénti kiegészítő menüben maradnak, és nem bővítik vagy szűkítik a kanonikus Mafab-listát. A teszt ellenőrzi, hogy a sorozatfeed és -keresés nem hívja a kiegészítő oldal-adaptereket; a filmfeed és filmkeresés négyforrásos működése változatlan.

## 1.0.14 – új film- és sorozatforrások

A friss filmfeed és a közös filmkeresés a Mafab.hu, Mozipremierek.hu, Filmek-Sorozatok.hu és CineNuovo.hu forrásokat kezeli. A két új WordPress-oldal külön film- és sorozatlistával, kereséssel, epizódlink-kivonással és JS-játékoskönyvtár-feldolgozással rendelkezik. A film- és sorozatág külön marad; a cím/év szerinti csoportosítás megőrzi az egyes eredeti adatlapokat. A MOZIS megjegyzés feldolgozása célzott unit tesztet kapott.

Az új automatizált tesztek lefedik a listakártyák parse-olását mindkét oldalon, a kért médiatípus szűrését, a MOZIS jelölőt, az epizódlinket, a források közötti deduplikálást, a fresh-only feedet, a sorozatkeresést és a route dispatch-et.

## Helyi tesztek

Futtatás a projekt gyökérkönyvtárából:

```sh
python3 -m py_compile plugin.video.flixvision/main.py \
  plugin.video.flixvision/resources/lib/adapters/sorozat_cc.py \
  plugin.video.flixvision/resources/lib/adapters/film_sites.py \
  plugin.video.flixvision/resources/mafab_app.py \
  plugin.video.flixvision/resources/lib/net.py \
  plugin.video.flixvision/resources/lib/adapters/base.py \
  plugin.video.flixvision/resources/lib/adapters/filminvazio_cc.py \
  plugin.video.flixvision/resources/lib/adapters/filminvazio_pro.py \
  plugin.video.flixvision/resources/lib/adapters/videaletoltes.py \
  plugin.video.flixvision/resources/lib/scraper.py \
  plugin.video.flixvision/resources/lib/aggregator.py \
  plugin.video.flixvision/resources/lib/adapters/mozipont.py \
  plugin.video.flixvision/resources/mozipremierek/default.py \
  tests/test_mafab_search_filters.py tests/test_shared_catalog.py \
  tests/test_film_sites.py tests/test_sorozat_cc.py
python3 -m unittest discover -s tests -v
```

A 90 unit teszt lefedi a Mafab keresési és szűrési útvonalakat, a közös kategória–forrás leképezést, a cím/év szerinti deduplikálást, a Mozipremierek Lunr-indexét, a négy filmes forrás keresését, a Mafab-only sorozatfeedet, az alias-egyezést, a Sorozat.cc Livewire adapterét, az évadmappákat, a getLinks/storage/iframe epizódforrás-route-ot, továbbá a részleges forráshibát és cache-kezelést. Ezek Kodi API-stubokkal és mockolt hálózati válaszokkal futó automatizált tesztek, nem Kodi 21.3-on végzett élő lejátszási próba. A hostlistás regressziók azt is ellenőrzik, hogy a host/minőség/adapter mellett csak a feliratmegjegyzés látszódjon.

A 1.0.7-es új regressziók azt ellenőrzik, hogy a Filminvázió.cc keresési kérései 20 másodperces timeoutot kapnak; a Moziverzum `/links/` normál redirectjének `www.voe.sx` végállomása `voe.sx` hostként jelenik meg, miközben az adapter neve `FILMINVÁZIÓ.CC` marad; valamint a `www.voe.sx` és VOE-aldomainek a VideoLetöltés adapter hostlistáján is egységes `voe.sx` címkét kapnak.

Az 1.0.18 kiadási ellenőrzésen a `py_compile` és a teljes `python3 -m unittest discover -s tests -v` futtatandó; a készítéskor mind a 81 teszt sikeres volt. Ezek Kodi API-stubokkal és mockolt hálózati válaszokkal futó automatizált tesztek, nem Kodi 21.3-on végzett élő lejátszási próba.

A 1.0.8-as regressziók külön tesztelik a sima `voe.sx` cellát, a relatív `/links/` Online hivatkozást, a `DVD` és a feliratmegjegyzés mezőket, valamint a Mozipremierek host-cache 11-es sémáját; ezt az 1.0.12 a 12-es sémára emeli. Az 1.0.12 a Mafab host-cache-t is 6-ra emeli. Az 1.0.9-es teszt ellenőrzi, hogy a Mafab-forrásválasztó `fetch_meta` kikapcsolásakor is betölti a hiányzó adatokat. Az 1.0.10-es teszt a `movies` content type-ot ellenőrzi a forrásválasztón; Kodi-n a közös kártyalista leírásproblémáját ez nem oldotta meg. Az 1.0.11-es kód a listakártyákat ténylegesen metaadattal gazdagítja; a mostani 1.0.12 változtatások élő Kodi 21.3-on történő ellenőrzése továbbra is külön szükséges.

## Élő, csak olvasó smoke-próbák

A Mozipremierek nyilvános keresőoldala a `https://mozipremierek.hu/kereso/?q=D%C5%B1ne` URL-t használja. A találatok kliensoldaliak, ezért a plugin a `https://search.mozipremierek.hu/lunr/index-v3.5.js` indexét olvassa. A 2026-12-10-i sandbox-próba a Dűne keresésre négy deduplikált Mozipremierek-csoportot adott: Dűne (2021), Dűne (1984), Dűne: Második rész (2024) és Dűne: Harmadik rész (2026).

A nyers Mozipremierek feed-parser ugyanazon a napon 105 címet olvasott a kezdőlapról, 516-ot a `https://mozipremierek.hu/filmek/2026/` listáról, és 227-et a `https://mozipremierek.hu/streaming/2026/` listáról. A közös Kodi lista 50 címet jelenít oldalanként.

A sandbox közvetlen Mafab HTTP-kérései `403 Forbidden` választ kaptak. Emiatt az élő Dűne smoke-próbában a Mafab ág hibás forrásként jelent meg, miközben a Mozipremierek index találatai megmaradtak. A Mafab forráslista- és keresőadapterek unit tesztjei stubokkal futottak. A tényleges Kodi 21.3-as telepítésen történő hálózati próba még nem történt meg.

## Külső megfigyelések

A felhasználó által megadott `https://moziverzum.club/film/a-szabadsag-ara-2/` URL 2026-12-10-i nyilvános kivonata az eredeti címet `The Weight` formában mutatta, de a hosttáblázatot nem. A 2026-12-11-i interaktív böngészős megnyitás Cloudflare „Performing security verification” oldalt adott vissza; a védelem megkerülésére nem került sor. Emiatt az addon kódjának élő, konkrét oldallal történő megerősítése nem sikerült. A módosítások fejlesztői megfigyelései és korlátozásai a projekt gyökerében lévő `SHARED-CATALOG-OBSERVATIONS.md` fájlban vannak; ez nem része a telepítő ZIP-nek.
