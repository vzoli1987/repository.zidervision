# Mozipremierek.hu – Kodi-kiegészítő

**Kodi 21.3-hoz készült katalógusböngésző.** A Mozipremierek.hu nyilvános premier-, streaming- és filmadatlap-adatait jeleníti meg.

## Funkciók

- Mozis premierek, online nézhető filmek, műfajok és streaming-szolgáltatók szerinti böngészés
- Rövid és részletes filmleírás, fanart és részletes Kodi-filmmetaadatok: eredeti cím, gyártási év, rendező, szereplők, ország, korhatár, játékidő, premierdátum, forgalmazó, gyártó stúdiók és IMDb-azonosító
- Filmeken jobb klikk → **Keresés az stb.hu-n**; a NapiFilm kereső nem szerepel a jobbklikkes menüben
- A filmre kattintva az adatlap megnyílik, az adapteres hostkeresés pedig automatikusan elindul
- A filmnézetben a lila színű előzetesek a hostlista fölött jelennek meg; az előzetes `>>` jelölést használ, hogy Kodi-skin betűkészletében se vesszen el az ikon
- A felesleges „Adatlap a Mozipremierek.hu-n” listaelem eltávolítva; az előzetesekről is töröltük a nem hasznos adatlap context menüt
- A katalógusoldal, az adatlap-metaadatok, a hostkeresés és a lejátszás aktuális fázisa nem modális Kodi-háttér-progresszben jelenik meg a jobb felső részen; mutatja az éppen feldolgozott filmet, adaptert vagy hostot és a minőségi darabszámokat. A megjelenés pontos helye és stílusa a Kodi-skin függvénye. A felület a Kodi [`DialogProgressBG`](https://xbmc.github.io/docs.kodi.tv/master/kodi-base/dd/d18/group__python___dialog_progress_b_g.html) API-ját használja.
- Az öt adapter keresése és a filmhez tartozó adapter-források kiolvasása korlátozott szálkészlettel párhuzamosan fut; a még folyamatban lévő adapterek időközönként megjelennek a háttér-progresszben; a Filminvázió.pro beküldött tükörlinkjeit is legfeljebb három párhuzamos kéréssel dolgozza fel
- Androidon a katalógusoldal 4 filmet részletez egyszerre (asztali Kodi alatt 8-at), így hideg metaadat-cache esetén is kevesebb külön filmoldalt kér le egy lista megnyitásakor
- A Kodi naplóba `PERF` előtaggal adapterenkénti keresési és forráslistázási idő, valamint a host-cache találat szűrési ideje kerül, hogy eszközönként beazonosítható legyen a lassú szolgáltató
- A filmplakátoknál a HTML `srcset` attribútumából a legnagyobb felbontású képet választja, nem az alapértelmezett kis `src` változatot
- A hostok minőség szerint legjobbtól gyengébb felé rendezve, sorszám nélkül jelennek meg: `minőség | host | adapter | nyelv`; az azonos adapter/host/minőség/nyelv ismétlődő sorokat összevonja
- Nincs külön automatikus lejátszás sor: bármelyik host sorra kattintva először pontosan annak a sornak a közvetlen linkjét vagy saját lejátszóútvonalát indítja; végleges `Video Link Not Found`/404/timeout után nem adja át újra ugyanazt a hibás URL-t az al-addonak, hanem a következő sorra lép. Ha nincs közvetlen URL vagy a resolver nem ismeri fel a hostot, a saját addonútvonal továbbra is használható. A Kodi által már átvett, de később lejátszás közben hibázó plugin-stream után az addon nem minden esetben kap visszajelzést a továbblépéshez.
- Lejátszáskor ugyanaz a jobb felső progressz mutatja, éppen melyik hostot próbálja feloldani/ellenőrizni; az embed oldalát háttérszálon, legfeljebb 4 másodperces várakozással ellenőrzi, a ResolveURL-feloldás legfeljebb 15 másodpercig futhat. Legfeljebb két beragadt háttérkérés maradhat. A stream átadása előtt elutasítja a törlésre utaló válaszokat és az érvénytelen HLS lejátszólistát. A FilmDepo adatlap összes `FD_URLS` playerét külön hostként listázza, az előzetest kihagyja, és a külön adatlapokról jövő linkeket sem vonja össze.
- Lassú adapter HTTP-kéréseknél az általános timeout 15-ről 10 másodpercre, a Mozipremierek katalógus/adatlap-kéréseinek timeoutja 20-ról 12 másodpercre csökkent; a feloldási és stream-ellenőrzési időkorlátok nem változtak.
- A sikeresen összegyűjtött hostlista filmcímenként legfeljebb 1 óráig cache-ben marad, ezért a lejátszás leállítása utáni Kodi-mappafrissítés nem indít új adapterkeresést
- A Kodi saját szülőmappa-navigációja használatos; nincs külön kézi „Előző oldal” listaelem
- Adapterek: Filminvázió.pro, Filminvázió.cc, FilmDepo.hu, NapiFilm és MoziBox
- MoziBox adapter: cím alapján keres a nyilvános katalógusban, majd csak akkor listázza a publikus player iframe-et, ha a telepített ResolveURL engedélyezett resolverével a `HostedMediaFile.valid_url()` támogatottnak jelöli; a `requests` és BeautifulSoup függőségeket nem igényli
- Szerkeszthető host-tiltólista a kiegészítő beállításaiban: alapból a `luluvdo.com` és `lulustream.com` hostot, valamint aldomainjeiket rejti el és hagyja ki lejátszáskor; a lista vesszővel elválasztva bővíthető, a beállítás alkalmazása a cache-re is érvényes
- A közvetlen hostlinkekhez opcionális ResolveURL-feloldás; ha ez nem érhető el, ahol lehet, a forrás-addon meglévő lejátszóútvonala használható

## Telepítés

1. Töltsd le a `plugin.video.mozipremierek-1.8.4.zip` fájlt.
2. Kodi: **Kiegészítők → Kiegészítőböngésző → Telepítés ZIP-fájlból**.
3. Válaszd ki a ZIP-et. Ha a Kodi kéri, előtte engedélyezd az ismeretlen forrásokat.
4. Az stb.hu jobbklikkes kereséshez telepítsd a `plugin.video.stb_hu` addont.
5. Az előzetesekhez legyen telepítve a Kodi YouTube addon (`plugin.video.youtube`).
6. A host tiltólistáját a **Kiegészítők → Saját kiegészítők → Videokiegészítők → Mozipremierek.hu → Beállítások → Források** részen módosíthatod.
6. A közvetlen hostlinkekhez telepítsd a Kodi repository-ból a **ResolveURL** kiegészítőt. Ha telepítve van, az opcionális `script.module.zidervisionurlresolver` modult is használja; ezek hiányában, ahol lehetséges, a forrás addon saját lejátszó-route-ja marad tartalék.

## Hozzáférési korlátok

A kiegészítő nyilvános HTTP-kéréseket használ. Cloudflare-ellenőrzést, CAPTCHA-t, bejelentkezést vagy más hozzáférési védelmet nem kerül meg; ha egy oldal blokkolja a kérést, az adott adapter találat nélkül tér vissza.
