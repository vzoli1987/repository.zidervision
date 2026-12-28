# FLiX ViSiON Kodi-kiegészítő

A FLiX ViSiON egy addonban rendezi a Mafab.hu és a Mozipremierek.hu katalógusát, és online film-/sorozatforrásként a Filmek-Sorozatok.hu és a CineNuovo.hu oldalakat is kezeli. A Sorozat.cc kizárólag pontos Mafab-sorozat alias-találat esetén kiegészítő forrás. Addonazonosító: `plugin.video.flixvision`. A célplatform Kodi 21.3.

## 1.0.22

A Sorozat.cc 1.0.0 addon eredeti epizód-forrásfolyamát portoltam: az epizódsor `getLinks` művelete elsőbbséget kap, minden `storage`/minőség/nyelv rekord külön listázódik, az iframe-only epizód pedig a `setIframeUrl` útvonalat használja. A CSRF meta tag és a Livewire `series.episode-links` komponens felismerése az eredeti addon mintáját követi. A forráslista nem szűri ki előre a ResolveURL által ismeretlen hostokat; lejátszás csak a kiválasztott sor után indul.

A csak olvasó élő próba az „Az aranykor” 1. évad 1. epizódjánál 3 `getLinks` forrást talált. A teljes helyi unittest-csomag 90 tesztje sikeres; Kodi 21.3-on való telepített próba még szükséges.

## 1.0.21

A Sorozat.cc forráslistája nem használja a globális „csak ResolveURL által előre felismert hostok” szűrőt. Így az összes elérhető `getLinks`- és iframe-forrás megjelenik, akkor is, ha a ResolveURL előzetesen nem ismeri fel a hostot. Lejátszás továbbra is kizárólag egy konkrét forrássor kiválasztásakor indul.

A teljes helyi unittest-csomag 85 tesztje sikeres; Kodi 21.3-on történő élő ellenőrzés még szükséges.

## 1.0.20

A Sorozat.cc navigáció most az eredeti addon mappaszerkezetét követi: a sorozat adatlapjáról évadmappák nyílnak, az évadból az epizódok listája, és az epizódra kattintva külön forrásmappa jelenik meg. A forrásmappában látható minden kinyert `getLinks`- és iframe-forrás; lejátszás csak egy konkrét forrássor kiválasztásakor indul.

A teljes helyi unittest-csomag 84 tesztje sikeres. A Kodi 21.3-as telepített addonban történő próba továbbra is szükséges.

## 1.0.19

A Sorozat.cc sorozatoldalán az epizódok mappaként jelennek meg. Az epizódra kattintva az addon lekéri a hozzá tartozó több `getLinks`- és iframe-forrást, majd külön forráslistát nyit; csak a listából kiválasztott host indít lejátszást. Ezzel a sikertelen automatikus első hostfeloldás helyett kézzel választható források vannak.

## 1.0.18

A Sorozat.cc adapter kiegészítő forrásként kapcsolódik a Mafab-alapú sorozatágba. A közös katalógus továbbra is kizárólag Mafab-adatokat mutat; a támogatott Sorozat.cc adatlapokat pontos normalizált cím- vagy eredeticím-alias egyezés után csatoljuk. A Sorozat.cc Livewire keresés csak a sorozatok szekcióját olvassa, az adatlap „Eredeti cím” mezőjét aliasnak használja, több évadot egy lapos epizódlistába rendez, és az epizód kiválasztásakor a nyilvános `getLinks` hostokat és az iframe-jelöltet a meglévő feloldó queue-jába adja. Külön hostlista-mappa nincs; streamet nem játszottam le.

A teljes helyi unittest-csomag 81 tesztje sikeres. A csak olvasó élő próba 10 találatot adott az „Az aranykor” keresésre, megerősítette a „The Gilded Age” eredeti címet, 4 évad 32 epizódját, valamint az első epizód 3 host- és 1 iframe-forrását. Kodi 21.3-on telepített addon lejátszáspróbája ettől függetlenül még szükséges.

## 1.0.17

A sorozatepizódok most már lejátszható tételekként jelennek meg: kiválasztáskor a meglévő forrásfeloldó közvetlenül elindítja a videót, a host-/linkválasztó könyvtár megnyitása nélkül. Az epizód metaadatai és posztere a lejátszásnak is átadódnak.

A teljes helyi unittest-csomag 69 tesztje sikeres. A Kodi 21.3-as élő lejátszást külön ellenőrizni kell; ezen a kiadáson ilyen próba nem történt.

## 1.0.16

A Mafab sorozat adatlapjáról az eredeti címet is kinyerjük, majd a támogatott online forrásokban a magyar és eredeti címre is keresünk. A forrásoldal címéből eltávolítjuk az évadjelölést, szükség esetén az adatlap metaadataiból kiolvassuk az alternatív címet; csak pontos cím/alias-egyezésű oldalt csatolunk a Mafab-sorozat forrásválasztójához. A sorozatlistát továbbra is kizárólag a Mafab adja.

A CineNuovo MobLand mintáján a jelenlegi epizód-parser a HTML `askPassword` kulcsait az oldalhoz betöltött JS-könyvtár linkjeihez rendeli; a HAR-pillanatképen 10 epizódlink oldódott fel. A teljes unittest-csomag 68 tesztje sikeres. Élő Kodi 21.3 lejátszáspróba nem történt.

## 1.0.15

A Sorozatok közös listája és keresése most kizárólag a Mafab.hu katalógusára épül. A Filmek-Sorozatok.hu és CineNuovo.hu sorozatlistái nem keverednek bele a közös katalógusba; a már támogatott oldalak külön, kiegészítő forrásként böngészhetők. Ezzel elkerülhető, hogy a jelenleg részleges sorozat-adapterek határozzák meg a teljes katalógus lefedettségét.

A friss filmkatalógus és a filmkeresés változatlanul négy forrást használ. Új regressziós teszt ellenőrzi a Mafab-only sorozatfeedet és keresést; a teljes helyi unittest-csomag 64 tesztje sikeres. Élő Kodi 21.3 próba nem történt.

## 1.0.14

A friss filmfeed és a közös filmkeresés most a Mafab.hu, Mozipremierek.hu, Filmek-Sorozatok.hu és CineNuovo.hu eredményeit dolgozza fel; a friss címek azonos címmel és évvel deduplikálódnak, a csoport megtartja az eredeti forrásadatlapokat. A mozi- és streamingpremierek feedje továbbra is csak az ezekhez a kategóriákhoz tartozó katalógusokat használja.

A két új oldal külön, oldalankénti filmkatalógusként is elérhető. A Sorozatok főág külön Mafab + Filmek-Sorozatok.hu + CineNuovo.hu katalógust és közös keresést kapott. A sorozatcsoportok deduplikálódnak, de az eredeti sorozat-adatlapok külön választhatók; az új oldalak epizódlistáiból kinyert játékoslinkeket a meglévő host-/ResolveURL-folyamat kezeli.

A JS-játékoskönyvtár MOZIS-jelölésének kiolvasása javítva. Hozzáadott parser-, keresési, deduplikációs és route-tesztek; a teljes helyi unittest-csomag 63 tesztje sikeres. Élő Kodi 21.3 lejátszás nincs ellenőrizve.

## 1.0.13

A beküldött Moziverzum-link hostlistájában az extra adatok közül kizárólag a feliratmegjegyzés jelenik meg. A sor számlálója, időtartama és `Online` státusza nem kerül a menücímkébe; a meglévő minőség, host és adaptercímke megmarad.

## 1.0.12

A Filminvázió.cc adapter a Moziverzum beküldött sorának mezőit tartalom alapján azonosítja, ezért az ismétlődő hostcella nem tolja el a minőség, a feliratmegjegyzés, a számláló, az időtartam és az Online státusz kiolvasását. A hostlista a minőség, host és adapter mellett ezeket a részleteket is megjeleníti; a korábbi hostcache-t a 12-es Mozipremierek- és 6-os Mafab-séma érvényteleníti.

## 1.0.11

A vegyes katalógus tényleges filmlistáján eddig nem töltődött be a Mafab-adatlap metaadata: a kártya csak a feed rövid kivonatát kapta. A látható oldal Mafab-elemei most a korábbi Mafab-addon `load_metas()` rutinján keresztül kapnak leírást és képet, a `fetch_meta`/`meta_limit` beállításokkal és a hétnapos meta-cache-sel összhangban. A részletes metaadatból kapott poster/fanart a kártya art mezőibe is bekerül. Az üres vagy általános placeholdert tartalmazó metaadat nem cache-elődik, a korábban eltárolt üres bejegyzések törlődnek.

Kodi debug módban a napló URL-útvonal szinten jelzi a Mafab metaadat-lekérést, hogy van-e plot/poster/fanart, és hogy a létrehozott listakártya kapott-e plotot. A napló nem ír cookie-t vagy URL query-t. A közös katalógus találatlistái nem mentődnek Kodi-lemezcache-be, így az újranyitás ismét lefuttatja a kártyagazdagítást. Frissítés után egy korábban már megnyitott, régi Kodi-könyvtárnézetet egyszer frissíts, ha a korábbi gyorsítótárazott tartalom jelenne meg.

## 1.0.10

A közös katalógus forrásválasztója `movies` tartalomtípussal zárul le. A későbbi felhasználói ellenőrzés szerint ez nem javította a vegyes katalógus filmlistájának kártyáit; a tényleges hiányzó metaadatbetöltést az 1.0.11 kezeli.

## 1.0.9

A Mafab-forrásválasztó a hiányzó adatlap-leírást és képeket a részletes adatlapból pótolja akkor is, ha a tömeges lista-metaadatok lekérése ki van kapcsolva. Ez a választó csak egy-két forrásbejegyzést jelenít meg; a Mafab-metaadatok meglévő hétnapos cache-e segít elkerülni az ismételt hálózati kéréseket. Külön fanart hiányában a poszter biztosít háttérképet.

## 1.0.8

A Moziverzum-adatlap beküldött sorainak feldolgozása most a sima hostszövegű első cellát és a relatív `/links/` URL-t is kezeli. A `DVD` minőség és a feliratnyelvi megjegyzés is bekerül a listába; a régi üres hostlistákat a 11-es cache-séma érvényteleníti.

A Mafab-könyvtárnézet a posztert/thumbnailt fanartként is használja, ha az adatlap nem ad külön háttérképet. A közös katalógus Mafab-forrássorainál a hiányzó leírást és képet — bekapcsolt metaadat-letöltés mellett — a részletes, gyorsítótárazott Mafab-adatlapból pótolja.

## 1.0.7

A hostlisták külön mutatják a videóhostot és a találatot szolgáltató adaptert: ha egy Moziverzum `/links/` cím normál HTTP-átirányítással VOE-re vezet, a host `voe.sx`, a forrás adapter pedig továbbra is `FILMINVÁZIÓ.CC`. A `www.voe.sx` és a VOE aldomainjei egységes `voe.sx` címkére normalizálódnak. A redirect végső hostjának listázás előtti feloldása legfeljebb 8 másodperces, best-effort művelet; hiba esetén az eredeti szolgáltatócímke marad.

A Filminvázió.cc keresés egyes hálózati kéréseinek timeoutja 20 másodperc lett. A párhuzamos keresés részleges eredményt is megjeleníthet, és a nem válaszoló adapterek hibáját a progresszjelzésben, illetve a találatok alatt jelzi. A cache sémája változott, hogy a korábbi host-cache ne takarja el az új címkézést.

A timeout növelése óvintézkedés; nincs bizonyíték arra, hogy korábban ez okozta a felhasználó által jelzett találat hiányát. A Moziverzum élő adatlapja a 2026-12-11-i ellenőrzés során Cloudflare „Performing security verification” képernyőt adott, ezért a konkrét oldalon lévő hosttáblázatot nem tudtuk megerősíteni. A védelem megkerülésére nem került sor.

## 1.0.6

A Filmek menü Friss filmek, Mozis premierek és Streaming premierek ágai már mindkét katalógusból töltenek. Az azonos című, azonos évű filmek egy kártyába kerülnek, és a címkén megjelenik a Mafab.hu, a Mozipremierek.hu vagy mindkét forrás neve. A kártya megnyitásakor a megtartott eredeti adatlapok közül lehet választani.

A Filmek alatti keresés párhuzamosan vizsgálja a Mafab- és Mozipremierek-katalógust. A Mozipremierek webes keresője kliensoldali Lunr-indexet használ; az addon ezt tölti le, a filmrekordokat helyben kereshetővé teszi, és 12 órán át gyorsítótárazza. Ha az egyik forrás nem elérhető, a másik találatai részleges eredményként megjelennek. A hosszú közös listák 50 cím/oldal bontásban lapozhatók.

A Sorozatok ág továbbra is Mafab-alapú, mert a Mozipremierek filmkatalógusa nem tartalmaz sorozatkeresőt. A források teljes eredeti menüi tartalék útvonalként megmaradnak.

A Mafab-listákból kiszűrjük az olyan hibás címmezőket, mint a `# 4 4.` és a `# 5 5.`. A valódi számos filmcímek, például a `1917` és a `2001: Űrodüsszeia`, megmaradnak.

A MoziPont adaptere a keresőkártya `<small>` metaadatából kiolvassa az évet. A MoziPremierek-adatlapról indított hostkeresés ezt összeveti a célfilm évével: a „A szabadság ára” 2026-os bejegyzéséhez a MoziPont 2009-es, azonos című találata nem kerül be. Az év nélküli találatokat továbbra is megtartjuk, az ismert évek között legfeljebb egy év eltérést engedünk. A host-cache év szerint elkülönül.

## Menü

- **Filmek:** friss feed és közös keresés négy forrásból; a mozi- és streamingpremierek, műfajok, évek és szolgáltatói ágak megmaradnak. A két új online oldal oldalanként is böngészhető.
- **Sorozatok:** a közös katalógus és keresés a Mafab.hu-ra épül; a támogatott forrásoldalak, köztük a Sorozat.cc, csak pontos cím-/eredeticím-alias egyezéssel csatolódnak.
- **Közös katalógus:** friss, mozis és streaming filmes listák, valamint közös keresés.
- **Teljes eredeti menük:** a Mafab.hu és a Mozipremierek.hu korábbi, forrásspecifikus funkciói.

## Telepítés

1. Használd a projekt gyökérkönyvtárában található `plugin.video.flixvision-1.0.22.zip` csomagot.
2. Kodiban válaszd: **Kiegészítők → Kiegészítőböngésző → Telepítés ZIP-fájlból**.
3. Engedélyezd az ismeretlen forrásokat, ha Kodi kéri, majd válaszd ki a ZIP-et.
4. Az előzetesekhez telepítsd a Kodi YouTube-kiegészítőt (`plugin.video.youtube`).

Az addon külön azonosítóval települ. A korábbi Mafab- és Mozipremierek-kiegészítők nem törlődnek automatikusan.

## +18 és Android-frissítés

- A **+18** menü beépített oldalakat (Sex-Tube.hu, Szex-TV, Napiszex, IngyenPorno.tv, Porno.Vegas, Porno1.hu) és a Mafab erotikus listáit tartalmazza; a beállításokban PIN is megadható. Külső felnőtt-addont nem indít.
- **Gyenge eszköz mód** (Beállítások → Lejátszás és keresés): kevesebb részletes adatlap és párhuzamos kérés, nincs teljes képernyős keresőablak.
- Android alatt a Letöltések mappába tett `flix_update.zip` frissítésként felajánlódik (`resources/updater.py`, megerősítés a TV-n).
- A külső hostoknál a talált videó eredeti címe szürke dőlt szöveggel látszik; ha eltér a keresettől, borostyánszínű és `?` jelzi.

## Tesztelés és hozzáférés

A tesztparancs és az ellenőrzés határai a `TESTING.md` fájlban vannak. A 90 helyi unittest Kodi API-stubokat használ; az élő ellenőrzés csak nyilvános oldaladatokat és linkjelölteket olvasott, videót nem játszott le.

Az addon a nyilvános oldalakat közvetlen HTTPS-kérésekkel éri el. Nem kerüli meg a Cloudflare-ellenőrzést vagy más hozzáférési védelmet. Ha valamelyik forrás kérése hibára fut, a működő forrásból érkezett eredmények ettől még megjelenhetnek.

## Licenc

A közös csomag a Mafab addon GPL-3.0-or-later licencét követi. A `LICENSE` tartalmazza a licencszöveget. A Mozipremierek-kód MIT eredetét és a kombinált csomag licencelését a `NOTICE.md` ismerteti.
