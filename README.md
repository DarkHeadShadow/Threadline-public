# Threadline

**Beszélgetések egy idővonalon – forenzikus vizsgálathoz.**

A Threadline a telefonról és számítógépről exportált beszélgetéseket (Facebook Messenger, Instagram, WhatsApp, Telegram, e-mail) egyetlen,
személyekre bontott idővonalon mutatja meg. Egy személy összes üzenete – bármelyik csatornán írt – egy helyen, időrendben olvasható,
kereshető és elemezhető, az eredmény pedig hitelesen, ellenőrizhetően átadható.

- **Offline:** semmit nem küld az internetre; a felület egy helyi, csak a gépről elérhető szerverről fut, saját ablakban.
- **A bizonyíték érintetlen:** az exportot csak olvassa; minden importált fájlnak és mellékletnek SHA-256 ujjlenyomata van, minden üzenetnél
  látszik, melyik fájl melyik rekordjából származik.
- **Nyomon követhető:** minden műveletet hash-lánccal védett audit-napló rögzít; a vizsgáló munkája (jegyzet, jelölés) elkülönül a bizonyítéktól.

## Mit tud

- Importálás: Messenger / Instagram (JSON, E2EE), WhatsApp (szöveges export), Telegram (JSON), e-mail (`.eml`, `.mbox`), névjegyek (vCard, Google CSV);
  ZIP, beágyazott ZIP és jelszavas, több részre bontott tárolók. Importálás előtt automatikus biztonsági mentés.
- Személyek: összevonási javaslatok (azonos azonosító, azonos / hasonló név), összevonás, szétválasztás – minden visszavonható.
- Idővonal szűrőkkel, közös idővonal több személyről, média-nézet, statisztika, hívások, teljes szöveges keresés, kulcsszólisták.
- Elemzés: áttekintő kezdőlap, kapcsolati háló, kommunikációs változások (elhallgatás, megugrás), azonos fájlok.
- Megjelölés, jegyzetek (hivatkozás üzenetre, `#címke`), gyorsbillentyűk.
- Jelentések: önálló, offline HTML (személy, közös idővonal, megjelöltek, kulcsszavak), hash-ellenőrzéssel; átadási csomag
  (ZIP, átadás-átvételi jegyzőkönyv, `SHA256SUMS.txt`); audit-napló nézet és export; biztonsági mentések kezelése; több ügy.

A részletes, magyar nyelvű használati útmutató a vizsgálat menetének folyamatábrájával – oktatóanyagként is:
**[PDF (nyomtatható, A4)](docs/Threadline-hasznalati-utmutato.pdf)** · [HTML](docs/HASZNALATI-UTMUTATO.html) (a programban: **❓ Súgó**). A felépítés és a műszaki döntések: [`docs/ARCHITEKTURA.md`](docs/ARCHITEKTURA.md).

## Telepítés (Windows)

Szükséges: Python 3.12+ és – csak a felület fordításához – Node.js 20+.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
cd ui
npm install
npm run build
cd ..
```

## Indítás

```powershell
Threadline.cmd                         # a legutóbb megnyitott ügy, saját ablakban
Threadline.cmd D:\Ugyek\minta.threadline
.venv\Scripts\python -m threadline.app D:\Ugyek\uj.threadline --create --window
```

Egy ügy egy mappa (`….threadline`): adatbázis, csatolmányok, audit-napló, jelentések. Az ügyek és a mentések soha nem kerülnek a repóba
(a `.gitignore` csak a program fájljait engedi be).

## Készítő

A Threadline-t **DarkHeadShadow** ([github.com/DarkHeadShadow](https://github.com/DarkHeadShadow)) készítette és fejleszti.

© 2026 DarkHeadShadow

## Licenc

[Apache License 2.0](LICENSE). A felhasznált csomagokra és betűkészletekre a saját licencük vonatkozik.

## Adatvédelem

A repóban nincs valódi ügyadat. A programot csak olyan adatokon használd, amelyek kezelésére jogosult vagy.
