# Threadline – alkalmazásszerkezet és felület

Ez a fejezet a Threadline tervét (`PLAN.md`: adatmodell, formátumok, fázisok) egészíti ki. Azt rögzíti, **hogyan épüljön fel a program technikailag**. Ha valami ellentmond a `PLAN.md`-nek, a `PLAN.md` adatmodellje és forenzikus szabályai az erősebbek.

> **Állapot (2026-11-24):** a régi, böngészőben futó egyfájlos változat (`src/`, `dist/threadline.html`) érintetlen, és párhuzamosan él. Az új szerkezet a `threadline/` (Python háttér) és a `ui/` (React felület) mappában épül. Az importálók még nincsenek portolva: ahhoz valódi mintamentés kell.

## 1. Rétegek

```
 Forenzikus mentés / exportok            ← CSAK OLVASÁS
        │
        ▼
 Python háttér (threadline/)
   importálók → közös modell → SQLite (WAL, FTS5) + blobs/ (SHA-256) + audit.log
   API (FastAPI, 127.0.0.1, token)
        │  HTTP/JSON  /api/v1/…
        ▼
 Böngészős felület (ui/): React + TypeScript + zustand
```

## 2. Háttér

- Python 3.13, FastAPI + uvicorn, Pydantic-sémák. Modulokra bontva:

```
threadline/
  app.py            indítás: szerver (véletlen port) + böngésző
  api/              app.py (végpontok), security.py (token, Host, fejlécek), schemas.py
  core/             db.py, schema/NNNN_*.sql, blobs.py, audit.py, case.py
  importers/        (még üres: valódi mintamentés kell)
  tests/            pytest
ui/                 felület (Vite, build: ui/dist, a háttér szolgálja ki)
```

- Az importáló sosem ír a forrásba, és nem nyitja meg írásra. A hosszú importálás háttérfeladat.

## 3. Adatbázis

- SQLite, WAL; minden kapcsolat: `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=3000`, `synchronous=NORMAL`.
- **Egy ügy = egy mappa:** `ugy.threadline/` → `threadline.db`, `blobs/`, `audit.log`. Helyi lemezen, ne hálózati vagy felhővel szinkronizált mappában.
- Normalizált séma: source, account, contact, person, conversation, message, attachment, call, provenance.
- **Verziózott séma:** `PRAGMA user_version` + sorszámozott, tranzakciós migrációk (hibánál teljes visszagörgetés). **Verzióőr:** újabb sémát a program nem nyit meg (`SchemaTooNewError`, írásra és olvasásra sem).
- **FTS5:** `message_fts(body, sender, conversation)`, külső tartalomtábla, triggerekkel; `unicode61 remove_diacritics 2` (az „arvizturo” megtalálja az „árvíztűrő”-t).
- **Csatolmányok:** `blobs/ab/cd/<sha256>`, egyszer tárolva, a hash a sértetlenség bizonyítéka (`verify`).
- **Audit-napló:** csak hozzáfűzés, hash-láncolt (minden bejegyzés az előző hash-ét tartalmazza), `verify()` jelzi a módosítást és a törlést.
- **Időpontok:** UTC (egész ms); az eredeti érték és zóna a provenance-ben. A felület Europe/Budapest szerint mutat, kérésre UTC-t is.
- Indexek: `message(person_id, ts, id)`, `message(conversation_id, ts, id)`, `message(ts, id)`.

## 4. Helyi API és biztonság

- Csak `127.0.0.1`, véletlen port. Indításkor véletlen token, a címben a **fragmentben** (`#t=…`), amit a böngésző sosem küld el. A felület `Authorization: Bearer` fejlécben küldi; token nélkül `401`.
- `Host` fejléc-ellenőrzés (DNS-rebinding ellen), CORS nincs.
- Szigorú CSP, `nosniff`, `no-store`, `no-referrer` minden válaszon.
- Az API kérésenként saját, **csak olvasható** SQLite-kapcsolatot nyit (a kapcsolat szálhoz kötött). Az adatbázisba csak a háttér ír.
- Üzenetszöveg mindig szövegként jelenik meg (nincs `innerHTML`). Keresésnél minden kifejezés idézőjelbe kerül, így a felhasználói szöveg nem lehet FTS-szintaxis.
- Csatolmány: csak ismert, biztonságos típus megy `inline`; SVG, HTML és ismeretlen típus `attachment` + `sandbox` CSP. Futtatható fájlt a program nem indít.
- **Média-kulcs:** az `<img>`/`<video>`/`<audio>` nem tud fejlécet küldeni, ezért a csatolmányok `?k=<média-kulcs>` címmel is elérhetők. A kulcs a tokenből HMAC-kal származik (`core/media.py`), a `/status` adja vissza, és **csak** `GET /api/v1/attachments/<sha256>`-ra érvényes; maga a token sosem kerül URL-be. Így a videó Range-kérésekkel folyamatosan töltődik (a bélyegképhez csak az eleje), nem kell előbb az egész fájlt letölteni.
- Lapozás kurzorral (`?before=<ts>,<id>`), nem eltolással.

Végpontok: `GET /api/v1/status · persons · timeline · search · messages/{id} (provenance-szel) · sources · attachments/{sha256} · media · audit/verify`.

## 5. Felület

- React + TypeScript + zustand, Vite; a build az `ui/dist/`-be kerül, Node csak fejlesztéshez kell.
- **Teljesen offline:** nincs CDN, Google Fonts. A betűkészletek `woff2`-ként az `ui/src/kit/fonts/` mappában vannak (Geist a felülethez, JetBrains Mono a hash-ekhez, azonosítókhoz; változó vastagságú, latin + latin-ext, ami a magyar ő/ű-t is lefedi; SIL Open Font License 1.1, a licencszövegek ugyanott, forrás: Fontsource). A `@font-face` szabályok a `kit/tokens.css` elején; a Vite a `dist/assets`-be másolja őket, a szerver `font/woff2` típussal szolgálja ki (a Windows-regiszter gyakran nem ismeri). Ha egy betű hiányzik, a rendszerbetű lép be. A vizsgálati jelentés szándékosan rendszerbetűket használ (önálló fájl, beágyazott betű nélkül kisebb).
- **Súgó:** a felhasználói útmutató egyetlen forrása a `docs/HASZNALATI-UTMUTATO.html` (önálló, offline, nyomtatható, a vizsgálat menetének folyamatábrájával). A Vite-build (`ui/vite.config.ts`, `threadline-manual` plugin) a `dist/hasznalati-utmutato.html` helyre másolja; a „❓ Súgó” menüpont (`features/Help.tsx`) shadow DOM-ba tölti (a stílusa így nem keveredik a felületével, a `:root`/`body` szabályok a gazdára és a burkolóra kerülnek; a CSP `frame-src 'none'` miatt nem iframe), a tartalomjegyzék hivatkozásai a súgón belül görgetnek; „Megnyitás böngészőben (nyomtatáshoz)” a rendszer böngészőjében nyitja (a statikus fájl token nélkül elérhető, ügyadat nincs benne). A gyorsbillentyű-ablakból is elérhető.
- **UI-készlet:** `kit/themes.ts` (10 alapszín / téma: Grafit, Éjkék, Erdő, Borostyán, Papír, Neon, Matrix) + `kit/tokens.css`. Szabály: komponens csak a származtatott tokeneket használja (`--bg-hover`, `--text-2`, `--accent-soft` …), a `--b-*` alapszíneket soha.
- Elrendezés: címsor (ügy, Ctrl+K keresés) · menü (rail) · oldalsáv (személyek) · fülek · tartalom · jobb panel · állapotsor.
- **Menü:** a vizsgálat menete szerinti csoportokban (`App.tsx` `RAIL_GROUPS`: Ügy · 1. Beolvasás · 2. Feldolgozás · 3. Személyek · 4. Feltérképezés · 5. Átvizsgálás · 6. Értékelés · 7. Jelentés, átadás · Hitelesség, program; a csoportcím kinyitva látszik, súgója a csoport célja; összecsukva vonal választja el őket; ugyanez a felosztás az útmutató „A menü csoportjai” táblázatában és a folyamatábrán). Kinyitva ikon + felirat (232 px), összecsukva csak ikonok (52 px, a felirat súgóként); a „« Menü” / „»” gomb vált, az állapot a `localStorage`-ban (`threadline.rail`) marad; alapból nyitva. Sok menüpontnál a menü maga görget.
- **Jobb panel:** felül a jegyzetszerkesztő (összecsukható, legfeljebb a panel 60%-a), alatta a kijelölt üzenet információi; mindkettő külön görget, ha a tartalma nem fér el.
- Neon: `--n1…--n6` a platformok színkódja; mellette mindig van platformjelvény (rövid felirat), nem csak szín.
- Idővonal virtualizált (`@tanstack/react-virtual`), kurzoros betöltéssel, felfelé görgetve régebbi oldalak, a pozíció megtartásával.
- **Idővonal-szűrők** (a személy idővonala fölött, `PersonTimeline`): csatorna-gombok darabszámmal (több is kijelölhető; a darabszám a többi aktív szűrőhöz igazodik, `GET /timeline/facets`), irány (mindkettő / kapott / küldött), „csak mellékletek” (az e-mail tárolt `eredeti.html`-je nem számít mellékletnek), ugrás dátumra (budapesti nap eleje), elejére, végére. A `GET /timeline` a `platform` (ismételhető), `direction`, `attachments_only` paramétereket és az előre lapozó `after` kurzort is fogadja (`next_after`): dátumra ugrás után mindkét irányba görgethető. A szűrő változásakor csak a legutolsó kérés válasza kerül a listába.
- **Gyorsbillentyűk** (az idővonalon, ha nem szövegmezőbe gépelsz és nincs nyitott ablak; súgó: `?` vagy a szűrősáv „⌨ Billentyűk” gombja, `features/Shortcuts.tsx`): ↓ / ↑ a következő / előző üzenet kijelölése (kijelölés nélkül a legújabbtól; a lista szélén a következő oldal töltődik be); N / Shift+N a következő / előző megjelölt üzenet a nézet szűrői szerint – a szerver keresi meg (`GET /timeline?marked_only=true&after|before=…&limit=1`), így akkor is odaugrik, ha még nincs betöltve; M megjelölés; J jegyzet a kijelölt üzenethez (a jegyzetszerkesztő kinyílik, „Üzenet” tárgy, a kurzor a piszkozat végén); Esc a kijelölés megszüntetése. A billentyűkezelő egyetlen `keydown`-figyelő, amely mindig a friss állapotot látja (ref).
- Állapot zustand-ban; téma és fülek `threadline.` előtaggal a `localStorage`-ban, `try/catch`-ben.

## 6. Asztali ablak

Alapból a rendszer böngészőjében nyílik; `--window` kapcsolóval saját asztali ablakban (`pywebview` 6, Windowson WebView2).

- **Indítás:** `Threadline.cmd [ügymappa]` (alapértelmezés: `ugy.threadline`), vagy a projektmappa `Threadline.lnk` parancsikonja (Threadline-ikonnal; az Asztalra vagy a Start menübe másolható). Mindkettő `pythonw.exe`-vel indít, konzolablak nélkül; ilyenkor a kimenet a `%LOCALAPPDATA%\Threadline\threadline.log` fájlba kerül (benne az aktuális cím).
- **Ablak:** cím „Threadline – <ügy>”, ikon `assets/brand/threadline.ico`, saját tálcaazonosító (AppUserModelID), így a tálcán is a Threadline-ikon látszik. Natív keret; a felület címsorának `app-region: drag` szabálya itt hatástalan, de nem zavar.
- **Bezárás:** az ablak bezárása leállítja a szervert és lezárja az ügyet (ellenőrizve: a folyamat kilép, az ügymappa felszabadul).
- **Letöltés:** a WebView2 alapból eldobná a letöltéseket; bekapcsolva a rendszer „Mentés másként” ablaka kérdezi meg, hova kerüljön a jelentés vagy a melléklet.
- **Linkek:** üzenetbeli link sosem navigálja el az alkalmazást, a rendszer böngészőjében nyílik.
- **Beállítások:** a felület saját beállításai (téma) a `%LOCALAPPDATA%\Threadline\webview` mappában maradnak meg, sosem az ügyben. A hozzáférési token minden indításkor új.
- **Újraindításnál** a futó példányokat `python.exe` és `pythonw.exe` néven is keresni kell.

## 7. Amit tudatosan nem veszünk át

Electron; kétirányú szinkron; külön folyamat, ami közvetlenül írja az adatbázist; „utolsó írás nyer” ütközéskezelés (a vizsgálói megjegyzések és kézi összevonások naplózott, visszavonható műveletek legyenek az audit-naplóban); funkcióburjánzás (előbb a mag: importálás, idővonal, keresés, forrásnézet).

## 8. Futtatás és tesztek

```
py -3.13 -m venv .venv && .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest threadline            # háttér
cd ui && npm install && npm run build && npm test    # felület
.venv\Scripts\python -m threadline.app ugy.threadline --create
```

## 9. Importálók

Szerződés: `importers/base.py`. Az importáló az `Evidence`-t (mappa / ZIP / beágyazott ZIP, csak olvasás, `importers/evidence.py`) olvassa, és semleges rekordokat ad (`ConversationRec` → `MessageRec` + `ProvenanceRec` + `AttachmentRec`). Az adatbázishoz nem nyúl: a tárolást a `core/ingest.py` végzi (forrás, fiók, személy, beszélgetés, üzenet, provenance, blobok, audit-napló, egy tranzakcióban). Ugyanazt a forrásfájlt (SHA-256) nem importálja kétszer.

- **WhatsApp** (`importers/whatsapp.py`): iOS/Android, magyar/angol, az újabb `[Továbbítva]` / `<kép nélkül>` / `[Hívás]` változat; fájlonkénti dátumsorrend (12 órás óra → hónap az első); a média időbélyeg szerint párosítva; az időzóna feltételezett (`Europe/Budapest (assumed)` a provenance-ben).
- **Messenger / Instagram** (`importers/messenger.py`): Facebook „Információid letöltése” JSON és a végpontig titkosított (E2EE) export; ékezethiba (mojibake) javítása, törölt fiók üres neve → „Facebook-felhasználó”, megosztott link szövegként, hívás és visszavont üzenet rendszerüzenetként, a több ZIP-re bontott takeout egy `Evidence`-ként (`import <ügy> rész1.zip rész2.zip …`), az átfedő részek duplikátumainak kiszűrése. A reakciók (`{actor, reaction}`) időpont nélkül kerülnek be, lásd lent a **Reakciók** pontot.
- **Telegram** (`importers/telegram.py`): egy csevegés vagy teljes export (`chats.list` + `left_chats`). Az időpont a `date_unixtime`, a nyers helyi `date` a provenance-ben; a szöveg entitás-tömbje összefűzve; hívás/szolgáltatási üzenet külön fajta; a `personal_information` adja a tulajdonost (a névsorrend nem számít); a csevegés-azonosító (`telegram:<id>`) állandó, így az egyes és a teljes export átfedése nem duplikál.
- **E-mail** (`importers/email.py`, `importers/mimeutil.py`): `.eml`, `.mbox` (Gmail Takeout, Apple Mail) és kiterjesztés nélküli Thunderbird-mappák, ZIP-ből is (a postafiók ideiglenes mappába másolódik a kereshetőséghez, a végén törlődik).
  - **Két menet:** az elsőben a postafiókot egyszer végigolvassa (`From ` elválasztók, csak fejlécek), a levelek Message-ID / In-Reply-To / References alapján szálakba kerülnek; a másodikban szálanként, offset szerint olvassa és értelmezi a leveleket. A memória így lapos marad (1 GB-os, 20 000 leveles mintán 58 MB; kb. 11 MB/s, azaz egy 20 GB-os postafiók nagyságrendileg fél óra).
  - **Fejlécek:** a kódolt szavak (RFC 2047) szomszédos, azonos karakterkészletű darabjai bájtszinten fűződnek össze (a szóhatáron kettévágott UTF-8 sem sérül); nyers 8 bites fejléc UTF-8, tartalék windows-1250; címlista idézőjelet és kódolt nevet is kezel. A törzs karakterkészlete: megadott → UTF-8 → windows-1250. Csak-HTML levélből szöveges nézet készül; az eredeti HTML változatlanul mellékletként (`eredeti.html`) tárolódik, soha nem jelenik meg aktív tartalomként.
  - **Dátum:** `Date` fejléc (a `(CET)` megjegyzések nélkül); hiányában az mbox `From ` sora, majd a `Received` fejléc; a zóna nélküli idő feltételezett (`Europe/Budapest (assumed)`), és a provenance-ben ez áll.
  - **Személyek:** a megjelenített név csak akkor azonosít személyt, ha legalább kétszavas, nem cím, és sem a név, sem a postafiók nem általános (`noreply`, `info`, `support`…); egyébként a cím áll a személy helyén, így egy cég postafiókja nem olvaszt össze idegeneket. Két külön fiók (cím, platform-azonosító) akkor sem lesz magától egy személy, ha a név azonos: ez összevonási javaslat. Kivétel a tulajdonos, akit a név azonosít.
  - **Tulajdonos:** `Delivered-To` / `X-Original-To`, a „Sent / Elküldött levelek” mappa vagy Gmail-címke feladója, végül a levelek ≥40%-ában szereplő cím; vagy `--owner cím@példa.hu`.
  - **Többszemélyes levél:** a levél mindenki idővonalán megjelenik (feladó, Címzett, Másolat) a `message_participant` táblán át (`0003_email.sql`); a fejléc-adatok az `email_meta` táblában vannak. Az összevonás/szétválasztás/visszavonás ezeket is mozgatja.
  - **Duplikátum:** azonos Message-ID (több Gmail-címke, több mappa, több import) csak egyszer kerül be; a válasz a korábbi szálhoz csatlakozik.
  - **Eredeti formázás** (`core/original_html.py`, `GET /messages/{id}/original`): a forráspanelen „Eredeti formázás megnyitása”. A tárolt `eredeti.html` másolatán dolgozik, az eredeti blob érintetlen. Két független védelem:
    - `<iframe sandbox="" srcdoc>` engedély nélkül: nincs szkript, űrlap, felugró ablak, navigáció; átlátszatlan eredet, így a tokent, az API-t és a felületet nem éri el.
    - a dokumentum első eleme (doctype után) egy CSP `<meta>`: `default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; base-uri 'none'; form-action 'none'`. Külső kép (követőpixel) nem töltődik le, csak megszámolja.
    - A `cid:` képek a levél saját mellékleteiből `data:` URL-ként kerülnek a helyükre (csak raszteres kép, SVG nem; legfeljebb 25 MB/levél). Ehhez a MIME Content-ID tárolódik (`0009_attachment_content_id.sql`); régebbi importnál a fájlnév alapján (`<cid>.<kiterjesztés>`).
    - A felület CSP-je nem lazult (`frame-src 'none'` maradt): a `srcdoc` nem kér le semmit. Headless Edge-ben ellenőrizve (2026-11-26): a `srcdoc` megjelenik, a szkript nem fut, a `cid:` kép látszik, külső kérés nem ment ki.
  - **Még nincs:** MSG és PST.
- **Reakciók** (`0008_reactions.sql`, `reaction` tábla): egy sor = egy személy egy emojija egy üzeneten; az üzenet provenance-ét osztja.
  - *Messenger/Instagram* (takeout és E2EE): `[{actor, reaction}]`, **időpont nélkül** (`ts` NULL); a takeout ékezethibája javítva, üres név → „Facebook-felhasználó”.
  - *Telegram*: `[{type, emoji, count, recent:[{from, from_id, date}]}]`. A `date` zóna nélküli helyi idő; az UTC-eltolást az üzenet saját `date` és `date_unixtime` mezőjének különbsége adja (pontos, kivéve ha az üzenet és a reakció között óraátállítás volt), a nyers érték a `raw_ts`-ben. Ha `count` több, mint a megnevezett bejegyzés, a többi névtelen sorként kerül be, hogy az összeg stimmeljen. Egyedi matrica-reakció: `[egyedi matrica]`.
  - A reagáló csak **már meglévő** fiókhoz kapcsolódik (`actor_account_id`), a reakció önmagában nem hoz létre személyt. A beszélgetés üzenetei után kerülnek be, így az is kapcsolódik, aki csak később szól.
  - Ismételt importnál a már meglévő üzenet is megkapja az új exportban megjelent, még hiányzó reakciókat (emoji + név szerint számolva).
  - **Pótlás régebbi importhoz:** `python -m threadline.cli backfill-reactions <ügy> <forrás…>` (ugyanaz a fájl/fájlok, mint az eredeti importnál). A forrást SHA-256 (mappánál útvonal) alapján keresi meg; ha nincs betöltve, nem csinál semmit (kilépési kód 4). Az üzenetet a provenance (forrás + fájl + rekord) azonosítja; ha az üzenet egy korábbi importból már megvolt, a beszélgetésben idő + küldő + szöveg szerint, előfordulási sorrendben. Csak hiányzó reakciót ír be: üzenethez, személyhez, csatolmányhoz nem nyúl, ismételt futtatás nem változtat semmit. Egy tranzakció, egy `reactions.backfill` audit-bejegyzés.
  - API: `reactions: [{emoji, actor, ts}]` minden üzenetnél; felület: csoportosított jelvények a buborék alatt, a forráspanelen ki, mivel és mikor.
- **Többszöri import:** ugyanaz a szál egy másik exportból a meglévő beszélgetéshez kapcsolódik, és csak a még hiányzó üzenetek kerülnek be (az azonos másodpercű, azonos üzenetek száma megmarad). Ha a már meglévő csevegőüzenet egy fájlja hiányzott, és az újabb export hozza, a fájl az üzenethez kerül (`0021_attachment_origin.sql`: melyik forrás hozta; a forrás eltávolításakor lekerül). Azonos nevű, de eltérő tartalmú fájlból mindkettő megmarad.
- Parancssor: `python -m threadline.cli import <ügy> <forrás> [--owner NÉV …]`. Tulajdonos nélkül minden üzenet „bejövő”; a `--owner` (vagy a fájlnévből adódó partner) állítja be az irányt.

## 10. Személyek összevonása és szétválasztása

Minden kézi művelet **egy tranzakció, egy `person_operation` sor és egy audit-bejegyzés**; semmi nem íródik át csendben (`core/people.py`, séma: `0002_person_operations.sql`).

- **Összevonás** (`merge_persons`): a kidobott személy fiókjai (contact), üzenetei és hívásai az egyik személyhez kerülnek; a másik sor megmarad `merged_into`-val (rejtve), hogy visszavonható legyen. Ha bármelyik tulajdonos, az eredmény is az.
- **Szétválasztás** (`split_person`): a kijelölt fiókok új személyhez mennek. Egy-az-egyben beszélgetés egészében (mindkét irány), csoportból csak a fiók saját üzenetei.
- **Átnevezés** (`rename_person`).
- **Visszavonás** (`undo_operation`): pontosan azt mozgatja vissza, amit a művelet mozgatott (a payload tárolja az azonosítókat); a sor nem törlődik, csak `undone_ts` kerül rá. **Utolsónak be, elsőnek ki:** ha egy későbbi, még aktív művelet ugyanazokat a személyeket érinti, előbb azt kell visszavonni.
- **Új importok követik az összevonást:** a később betöltött üzenet a fiók kapcsolt személyéhez kerül, nem egy új, azonos nevű személyhez.
- API: `POST /persons/merge`, `/persons/{id}/split`, `/persons/{id}/rename`, `/operations/{id}/undo` (szabálysértés → `409`), `GET /persons/{id}`, `/operations`. Az írás kérésenként külön írható kapcsolaton megy, az olvasás csak olvashatón.
- Felület: a személylistán két személy kijelölése → **Összevonás**; a személy fejlécében fiókonként jelölőnégyzet → **Leválasztás új személyként**; a **Személy-műveletek** nézet a naplót és a visszavonást mutatja.

## 11. Tulajdonos-felismerés

A küldött/kapott irány és az, hogy egy beszélgetés kinek az idővonalára kerül, a tulajdonostól függ (`core/owner.py`).

- **Jelzések** (`owner_signal`, minden importnál rögzítve, súllyal): kézi megadás (5), Telegram `personal_information` (3), postafiók-fejlécek – `Delivered-To`/`X-Original-To`, „Sent/Elküldött” mappa vagy címke (2,5), a legtöbb beszélgetés résztvevője (2), a WhatsApp-fájlnévben szereplő partner párja (1,5).
- **Gyakoriság-szabály** (ha az export nem mondja meg): az a név, amely a beszélgetések legalább felében és legalább kettőben szerepel, és egyértelműen megelőzi a másodikat. Egyetlen csevegésből, döntetlennél vagy ha senki nem éri el a felet, nem dönt.
- **A már ismert tulajdonost a későbbi importok újrahasznosítják** (név és e-mail-cím szerint), így egy WhatsApp- vagy Messenger-export a Telegram-profilból megismert névvel is helyes irányt kap.
- **Utólagos felismerés:** ha egy import megmutatja, hogy a már betöltött egyik személy a tulajdonos, az irányok és idővonalak újraszámolódnak (`apply_owner`), egy naplózott és visszavonható „Tulajdonos” műveletként (`actor: import`).
- **Kézi javítás:** `GET/POST /owner`; a Beállítások nézetben a jelöltek pontszámmal és indoklással (pl. „a legtöbb beszélgetés résztvevője: …”). Több személy is megjelölhető, ha ugyanannak az embernek több fiókja külön személyként szerepel. Az újraszámolás a pontosan megváltozott sorokat menti el, így a visszavonás tökéletesen visszaáll.
- **Ütközési szabály:** a tulajdonosváltás minden idővonalat érint, ezért minden későbbi, még aktív művelet blokkolja a visszavonását (és fordítva).
- Ha nem ismerhető fel: sárga sáv a felületen, gombbal a beállításokhoz.

## 12. Azonosítók szerkesztése és összevonási javaslatok

Az azonosítók (telefonszám, e-mail-cím, felhasználónév) kétféle forrásból jönnek, és a felület mindkettőt megmutatja (`core/identity.py`):

- **Importból:** a személy fiókjaiból olvassa ki (egy WhatsApp-küldő, aki telefonszámként szerepel; egy e-mail-fiók címe). Ezek csak olvashatók; a hibás fiókot áthelyezni, nem törölni kell.
- **Kézzel hozzáadva** (`person_identifier`): a telefonszám normalizált (`+36 30 123-4567` = `06301234567` = `0036…`), a cím kisbetűs. Eltávolítás csak puha törlés (`removed_ts`), így visszavonható, és látszik a naplóban.

Műveletek, mind naplózott és visszavonható (`person_operation`, audit-napló):

- **Azonosító hozzáadása / eltávolítása** (`identifier`).
- **Fiókok áthelyezése másik, már meglévő személyhez** (`move`): hibás automatikus összekapcsolás javítására. Ugyanazt a tervet használja, mint a szétválasztás (az egy-az-egyben beszélgetés egészében, a csoportból csak a fiók saját üzenetei, a levelek résztvevői is), a cél-személyt a visszavonás nem rejti el.
- **Összevonáskor** a kézzel hozzáadott azonosítók a megmaradó személyhez kerülnek; ha az már rendelkezik ugyanazzal, az ütköző puhán eltávolítódik, és a visszavonás mindkettőt visszaadja.

**Összevonási javaslatok** (`GET /suggestions`): *erős*, ha két személynek azonos a telefonszáma vagy e-mail-címe (fiókból vagy kézzel megadva); *gyenge*, ha csak a név utal rá. A neveket ékezet, kis- és nagybetű, szósorrend és a szavak végi írásjelek nélkül veti össze; a gyenge javaslatok fajtái (a listán szűrhetők, ebben a sorrendben):
- **azonos név:** ugyanazok a szavak („Próba Etelka” és „Etelka Proba”);
- **hasonló név:** a rövidebb név minden szava párt talál a másikban, legalább annyi pontosan egyezik, ahány csak hasonlít. Hasonló: egy betű eltérés (beszúrás, elhagyás, csere, szomszédos betűk felcserélése; legalább 4 betűs szónál: „Annamária” / „Anamária”), rövidebb alak (legalább 4 betűs előtag: „Kriszt” / „Krisztina”), -né alak („Mintás” / „Mintásné”; az ok kiírja, hogy ez a házastárs is lehet). Így esik ki például a „Teszt” / „Próba” pár (több betű eltérés);
- **névrészlet:** az egyik név szavai mind a másikban vannak („Anna” és „Teszt Anna”; egyszavas névnél a 40-nél több személynél előforduló szó nem számít).

A párokat csak közös szóval rendelkező személyek közt keresi (150-nél több személynél előforduló szó nem horgony), a Marketplace-hirdetések „Név · hirdetés” alakú szálneveit kihagyja. A tulajdonost és egy ismerőst soha nem javasolja egymásnak. Semmi nem olvad össze magától: az elfogadás a szokásos, naplózott összevonás; az elvetés (`suggestion_dismissal`) véglegesen elrejti a párt.

**Csoportosítás** (`identity.group_suggestions`, `GET /suggestions/groups`): aki két vagy több párban szerepel, csoport közepe lesz (a legtöbb párú előbb), a párok másik tagja a jelölt; a többi pár egyedül marad. Sorrend: erős csoportok, aztán a világos névpárok, végül a kétértelmű csoportok (csak név, legalább 3 jelölt: `ambiguous`). Jelöltenként a `persons` adatai (üzenetszám, időszak) és a közös beszélgetések száma (`shared_conversations`: a beszélgetések, ahol saját üzenete van vagy résztvevő). Tömeges elvetés: `POST /suggestions/dismiss-many {pairs}` (`dismiss_suggestions`: előbb minden párt ellenőriz, így egy elavult lista semmit sem vet el félig; páronként külön `person.suggestion.dismiss` audit-bejegyzés). „Ez az”: a felület előbb a csoport többi párját veti el, aztán összevon (`MergeDialog` `before`); az ablak alapból a több üzenetű, egyenlőnél a hosszabb nevű személyt tartja meg.

### Névjegyzék (address book)

Az importáló opcionálisan névjegyeket is ad (`iter_contacts`, `ContactRec`). A Telegram teljes exportjából a `contacts.list` (név + telefonszám) és a tulajdonos saját száma (`personal_information`) kerül az `address_book_entry` táblába (`0006_address_book.sql`). Egy névjegyzék **soha nem hoz létre személyt**; azt magyarázza, ki mögött áll egy szám.

- A szám normalizált, az ismételt import nem duplikál.
- Ha a bejegyzés a fiók platform-azonosítóját is tudja (a `user_id` megegyezik a `from_id`-vel, pl. a tulajdonosnál), a szám az adott fiók azonosítója lesz (`<platform> névjegyzék`).
- A személy fejlécében egy szám mellett látszik, hogyan hívja a névjegyzék („névjegyzék: Elek Teszt”), és egy gombbal átvehető a név (átnevezés, visszavonható).
- Ha egy személy neve megegyezik egy névjegyzék-névvel, a hozzá tartozó szám is megjelenik, **„név alapján”** jelöléssel (valószínű, nem biztos egyezés).
- **Javaslatok:** ha egy telefonszámot egy fiók birtokol (pl. egy WhatsApp-küldő, aki csak számként szerepel), és a névjegyzék ezt a számot egy névhez köti, akinek van személye, a kettő erős javaslatként jelenik meg: „a névjegyzékben (telegram) a(z) +36… szám „Elek Teszt” néven szerepel”.

### Névjegyforrások

A névjegyzék bejegyzése (név, **telefonszám vagy e-mail-cím**; `0007_address_book_kinds.sql`) többféle forrásból jöhet, mind ugyanazon az `iter_contacts` szerződésen:

- **Telegram** (`contacts.list` + a tulajdonos saját száma).
- **vCard (.vcf)** és **Google Névjegyek CSV** (`importers/contacts.py`, `importers/vcard.py`): Google Takeout „Contacts” mappája, vagy egy telefonról exportált névjegyfájl. vCard 2.1 / 3.0 / 4.0, hajtogatott sorok, quoted-printable (karakterkészlettel, lágy sortöréssel), Apple `item1.TEL` csoportok; Google CSV több értékkel egy cellában (` ::: `). Egy ilyen forrásnak nincsenek beszélgetései: önállóan importálható (`import <ügy> Contacts.vcf`).
- **WhatsApp**: a WhatsApp nem exportál névjegyzéket, de a csevegésben megosztott névjegykártyák (.vcf) bekerülnek, „WhatsApp (megosztott névjegykártya)” jelöléssel.
- **Viber**: nincs. A Viber-névjegyek formátumához valódi minta (CSV vagy `viber.db`) kell; a telefonról exportált `.vcf` addig is használható.

Az e-mail-címes bejegyzések is javaslatot adnak: ha egy személy csak címként szerepel, és a névjegyzék ezt a címet egy névhez köti, akinek van személye, erős javaslat jön.

## 12a. Vizsgálati jelentés

Egy személy idővonalának (opcionálisan időszakra szűkítve) önálló, offline HTML-fájlja: ezzel adható ki a vizsgálat eredménye (`core/report.py`).

- **Tartalom:** összefoglaló (személy, terjedelem, első/utolsó üzenet, kapott/küldött/rendszer, csatornák), az azonosítók (importált fiókok és kézzel megadottak), a felhasznált források (útvonal, SHA-256, importálás ideje), az ügy állapota (séma, az audit-lánc épsége a készítés pillanatában), majd napokra bontva minden üzenet: budapesti és UTC időpont, irány, csatorna és beszélgetés, szöveg, levélnél tárgy/feladó/címzett, reakciók, mellékletek (név, típus, méret, SHA-256; hiányzónál jelölve), és lenyitható „Forrásadatok” (forrás, fájl, rekord, eredeti időbélyeg + zóna-megjegyzés, fájl-hash). Nyomtatásnál a forrásadatok kinyitva jelennek meg.
- **Biztonság:** a fájlban nincs szkript; saját CSP: `default-src 'none'; img-src data:; media-src data:; style-src 'unsafe-inline'`. Minden szöveg escape-elve, a HTML-levél a szöveges változatával szerepel.
- **Média:** a megjeleníthető képek, hangok, videók `data:` URL-ként beágyazva (fájlonként ≤ 25 MB, összesen ≤ 500 MB), a többi a hash-ével. `--no-media` / a jelölőnégyzet kikapcsolásával csak a hash-ek.
- **Hitelesség:** a fájl `<ügy>/reports/<időpont>-<név>.html` (előbb `.partial`, kész állapotban átnevezve, írás közben hash-elve). A teljes fájl SHA-256-ja a `report.create` audit-bejegyzésbe kerül (a fájl a saját hash-ét nem tartalmazhatja). Az ellenőrzés újraszámolja a hash-t, és összeveti a rögzítettel; a jelentések listája az audit-naplóból jön, nem a mappából.
- **Felület:** a személy fejlécében „Jelentés készítése” (kezdő- és utolsó nap, beágyazás); a **Jelentések** nézetben lista, letöltés (mindig letöltésként, sosem a program eredetén belül megnyitva) és ellenőrzés.
- **API:** `POST /reports`, `GET /reports`, `GET /reports/{név}`, `GET /reports/{név}/verify`. Parancssor: `report <ügy> --person ID [--from ÉÉÉÉ-HH-NN] [--to ÉÉÉÉ-HH-NN] [--platform …] [--direction …] [--attachments-only] [--no-media]`, `verify-report <ügy> <fájlnév>` (kilépési kód 1, ha eltér).
- Összevont (rejtett) személyre nem készül jelentés: a megmaradt személyre kell.
- **Szűrt (részleges) jelentés:** a szűrősáv beállításai (csatornák, irány, csak mellékletek) átvehetők: a szűrősáv „Jelentés ebből a nézetből” gombja, API: `platforms`, `direction`, `attachments_only`, parancssor: `--platform` (ismételhető), `--direction in|out|system`, `--attachments-only`. A jelentés fejlécének „Szűrők” sora ekkor pirossal „RÉSZLEGES JELENTÉS”, a szűrők leírásával és azzal, hogy a terjedelem hány üzenetéből hány szerepel; szűretlen jelentésnél: „nincs: a terjedelem minden üzenete szerepel”. A szűrők és a terjedelem teljes üzenetszáma az audit-bejegyzésbe is bekerül (`filters`, `period_messages`), a Jelentések listában „részleges” jelölés látszik. Egy szűrt nézet így nem tűnhet a teljes idővonalnak.
- **Statisztika:** az összefoglaló után, pontosan a jelentés üzeneteire (szűrt jelentésnél a szűrők után, ezt ki is írja), Europe/Budapest idő szerint, a `core/stats.py` számolásával: aktív napok, leghosszabb csend, medián válaszidő mindkét irányba (hány váltásból), havi bontás csatornánként sávval (üres hónap is), a hét napjai, napszakok, a 15 legnagyobb beszélgetés (üzenetszám, időszak), fájlok fajtánként. Sima táblázat, szkript nélkül, nyomtatható.
- **Időszak:** a felületen és a parancssorban is a kezdőnap és az utolsó nap is beleszámít (budapesti naptári napok, óraátállítás-helyesen); a jelentés napokként írja ki.

## 12al. Jellemző kifejezések

`core/terms.py`, `GET /terms?person_id= | conversation_id=`, `GET /terms/users?word=`, `features/Terms.tsx` (az Adatlapon, a csoportkártyán, az összevetésben).

- Szó: `[^\W\d_]{3,}` kisbetűsítve, a webcímek előbb kivéve; magyar töltelékszó-lista és az exportok rendszerszövegei (`STOPWORDS`). Csak szöveges, nem rendszer- és nem hívásüzenet.
- Összevetés: a hatókör (személy saját üzenetei: négyszemközti beszélgetésben a bejövők, csoportban a küldő fiókja szerint; vagy egy beszélgetés minden üzenete) az ügy többi része ellen, súlyozott log-esélyhányados informatív priorral (Monroe–Colaresi–Quinn 2008; a prior súlya `min(500, szavak/10)`); z > 1,96, legalább 3 előfordulás, legalább 2 üzenetben; az első 40 (az adatlapon 24).
- Közös szóhasználat (`shared_characteristic`): a két személy saját üzenetei együtt az ügy többi része ellen, és mindketten legalább kétszer; az első 30. A `compare` és a `profile` a szerver által tartott ügyszintű szógyakoriságot kapja (`terms_cache`, kulcs: üzenetszám és legnagyobb üzenet-id).
- `users`: kik írják a szót saját üzenetben (LIKE előszűrés, majd pontos szóegyezés), hányszor, első / utolsó.

- **Időben** (menü: „🔤 Kifejezések időben”, `features/TermsTime.tsx`): `GET /terms/path?word=` (`word_path`: havi használat összesen és a hat fő használó szerint, a terjedés sorrendje: személyenként az első saját előfordulás, üzenet-id-vel) és `GET /terms/emerging` (`emerging`, gyorsítótárazva). Új, terjedő szó: első előfordulása az ügy kezdete után legalább 60 nappal, összesen legalább 10, és legalább 2 *átvevő*: olyan személy (nem az első író), aki a saját első használata előtt legalább 300 szót írt, utána legalább kétszer használta, és a használati gyakorisága szerint korábbi szövegében legalább 3 előfordulás lett volna várható (`n / írt_utána × írt_előtte ≥ 3`).

## 12ak. Két személy összevetése

Menü: „⚖ Két személy összevetése” (`core/compare.py`, `GET /compare?a=&b=`, `features/Compare.tsx`; a store `comparePair` / `openCompare`).

- A tulajdonos nem vethető össze, összevont személy sem (`CompareError` → 409). „Beszélgetései” az idővonal szerint (`message.person_id` vagy `message_participant`).
- Forgalom személyenként (üzenet, tőle, időszak, csatornák, aktív napok budapesti naptári napként, megjelölt), hónapok a közös tartományban, a mindkettejük által aktív napok száma és első / utolsó napja.
- Közös csoportok: `groups._writers` (a küldő fiókja szerint, összevonás követve) és `groups._listed` (taglista); egymásra reagálás: a közös csoportok üzenetei időrendben, a következő üzenet a másiktól legfeljebb 10 percen belül (`REPLY_WINDOW_MS`).
- Közös adatok: `shared_ids.shared` azon tételei, amelyekben mindkét személy szerepel. Említések: a személy kétszavas nevei (a sajátja és a fiókjai megjelenített neve), az utolsó szó ragozott alakjával (`_name_pattern`: a záró a/e → á/é, bármilyen végződés), valamint az azonosítói (`account_identifier`, `person_identifier`) a kinyert adatok előfordulásaiból; az első 20 tétel.
- Jelentésszerkesztő-tétel: `kind = "compare"`, `ref = "<kisebb id>-<nagyobb id>"` (a pár sorrendtől független); a jelentésben összesítő táblázat és az említések első 10-e.

## 12aj. Jelentésszerkesztő (összefoglaló jelentés)

Menü: „🧩 Jelentésszerkesztő” (`core/report_builder.py`, `core/report_layout.py`, `features/ReportBuilder.tsx`, `features/AddToReport.tsx`, `features/ReportLayout.tsx`).

- **Terv** (séma `0020_report_draft.sql`, v20): `report_draft` (cím, `sections` JSON: `{key, on, title, text}` sorrendben; saját fejezet `custom-<n>`; törlés: `deleted_at`) és `report_item` (`kind`: message / person / group / data / event / note / compare, `ref`: azonosító vagy `fajta:érték`, `position`, `comment`; `(draft_id, kind, ref)` egyedi). A hiányzó beépített fejezet kikapcsolva visszakerül. Minden változás naplózott: `report.draft.create|edit|delete`, `report.items.add|remove|edit|order`.
- **API:** `GET/POST /report-drafts`, `GET/PUT/DELETE /report-drafts/{id}`, `POST /report-drafts/{id}/items`, `PATCH|DELETE /report-drafts/{id}/items/{item_id}`, `POST /report-drafts/{id}/order`, `POST /report-drafts/{id}/generate`. A felület az aktív tervet ügyenként a `localStorage`-ban tartja (`threadline.reportDraft.<case_key>`); a „+ Jelentésbe” gomb (`AddToReport`) az első hozzáadáskor tervet hoz létre.
- **Elkészítés** (`generate`): egyetlen, szkript nélküli HTML a `reports/` mappába, a meglévő jelentés építőköveivel (`report.CSS`, `_write_messages`, `_stats_html`, `_note_html`; `chronology_report._event_html`); a fejezetek: ügy, források (az utolsó `source.verify` eredményével), folyamat (`overview.progress` lépései inline SVG folyamatábraként + az audit-napló műveletei), statisztika (havi SVG oszlopdiagram + táblázatok), személyek, csoportok (`groups`), közös adatok (`shared_ids`), kijelölt anyag, megjelöltek, kronológia, jegyzetek, összegzés, hitelesség. Az üres szöveges fejezet kimarad. `report.create` bejegyzés `kind: "composite"`, `draft_id`, `sections`, `items`, `layout` mezőkkel; így a lista, az ellenőrzés és a PDF (`core/pdf.py`) változatlanul működik.
- **Fejléc / lábléc:** három rész (bal, közép, jobb) mezőkkel (`{szervezet}`, `{ügy}`, `{ügyszám}`, `{készítő}`, `{szerep}`, `{jelentés}`, `{dátum}`, `{oldal}`, `{oldalak}`). A program beállítása a felhasználó mappájában (`report_layout.json`, `paths.data_dir()`), az ügy saját változata a `case_meta` `report_layout` kulcsán (`case.update` naplózva). Nyomtatásban CSS `@page` margódobozok (`@top-left` … `@bottom-right`, `counter(page)` / `counter(pages)`), amelyeket a Chromium-alapú böngésző PDF-nyomtatása megrajzol; a CSS-szöveg escape-elt (idézőjel, sortörés, `<` `>`), így nem zárhatja le a `<style>` elemet. Képernyőn a fejléc és lábléc a dokumentum elején / végén, az oldalszám-mezők nélkül (`screen_text`).
- **Ábrák** (`core/figures.py`, tétel: `kind = "figure"`, `ref` = a beállítások kanonikus JSON-ja: rendezett kulcsok, szóköz nélkül, üres értékek nélkül; a felület `figureRef.ts` ugyanígy képzi, ezt UI-teszt ellenőrzi): `heatmap` (hét napja × óra, `activity`), `months` (havi üzenetszám), `network` (`contact_network`, körkörös elrendezés, a tulajdonos középen), `compare` (két személy havonta), `word` (`word_path`, halmozott oszlopok). A hőtérkép és a havi ábra hatóköre: `person_id` | `person_ids` | `conversation_id` | az egész ügy, plusz `platforms`, `direction`, `marked_only`, `attachments_only`, `from_ts`/`to_ts` – a képernyő szűrői. A szerver ellenőrzi (`clean`: ismert fajta, létező személy / beszélgetés, típusok), és a jelentés készítésekor rajzolja meg sima inline SVG-ként (szkript és külső hivatkozás nélkül; világos háttérre, egyszínű skála a hőtérképen, ellenőrzött kategóriaszínek), képaláírással: a beállítások szavakban és a fő számok. Képernyőképet nem fogad el: a jelentésbe csak az ügy adataiból rajzolt ábra kerül.
- **Környezet:** az `items` fejezet `context` mezője (0 / 2 / 5 / 10): minden kijelölt üzenet mellé ennyi előtte és utána lévő üzenet ugyanabból a beszélgetésből (`_with_context`); a `_write_messages` a `totals["focus"]` szerint `focus` / `ctx` osztályt ad (kiemelt / halvány). A környezet nem számít kijelölt anyagnak (az audit `messages` száma csak a kijelölteket számolja), a jegyzethivatkozások szempontjából viszont a jelentésben van.
- **Alcím:** `kind = "heading"`, `ref = "h<szám>"`, a szövege a `comment` mezőben (egysoros, nem üres; `add_items` a `comment`-et is átveszi); a jelentésben `<h3 class="item-heading">`, a tételek számozása átlépi. A felületen húzással (HTML drag & drop, a húzott elem `ref`-ben) és nyilakkal rendezhető. Az első „+ Jelentésbe” egyetlen tervet indít akkor is, ha több kattintás egyszerre érkezik (közös ígéret a store-ban).
- **Előnézet:** `POST /report-drafts/{id}/preview` – a `generate` `preview_dir`-rel egy ideiglenes mappába ír, auditbejegyzés nélkül; a HTML a felületen `iframe sandbox srcdoc`-ban jelenik meg (mint a levelek eredetije), a mappa a válasz után törlődik.
- **Idővonal:** a buborék melletti „+” (`AddToReport compact`), az `R` billentyű, és `GET /marks/ids` (a nézet megjelölt üzenetei az idővonal szűrőivel, `_timeline_filters(..., marked_only=True)`, legfeljebb 1000) a „★ A megjelöltek a jelentésbe” gombhoz.
- **Méret:** a kijelölt tételek száma legfeljebb 2000, egy hozzáadás legfeljebb 1000 tétel; a közös adatokból az első 40, egy adat előfordulásaiból az első 30 kerül be (a többi a programban).

## 12b. Levél-szálnézet

Egy levélnél a teljes levélváltás válaszfaként (`core/threads.py`, `GET /messages/{id}/thread`; a részletpanel „Levélváltás megnyitása” linkje).

- **Csak a fejlécek számítanak:** Message-ID, In-Reply-To, References. A szülő az In-Reply-To, ennek híján a References utolsó eleme. Hasonló tárgy alapján a szál nem kapcsol össze leveleket, mert az találgatás lenne.
- **A teljes összefüggő komponens:** az importáló beszélgetésén túl azokat a leveleket is követi, amelyekre a szál hivatkozik, vagy amelyek a szálra hivatkoznak (In-Reply-To pontosan, References LIKE-szűréssel, majd pontos egyezéssel). Így egy későbbi import által hozott, két korábbi beszélgetést összekötő levél is látszik. Legfeljebb 2000 levél, efölött jelzi, hogy a szál csonka.
- **Hiányzó láncszem:** ha a fejlécek olyan levélre hivatkoznak, amely nincs az ügyben, az a helyén szaggatott keretes „Hiányzó levél” sorként jelenik meg, a Message-ID-jával. A References sorrendje megmarad, így több egymást követő hiány is a helyén áll.
- **Időrendi ellentmondás:** ha egy válasz dátuma korábbi, mint a levélé, amelyre válaszol, ezt a sorában és az összesítőben is jelzi (rossz óra, időzóna-hiba vagy módosított levél).
- A References-hurkot a legrégebbi láncszemnél vágja el, így levél nem tűnhet el. A testvérek időrendben követik egymást (egy hiányzó levél helye az utódai legkorábbi dátuma szerint). Egy sorra kattintva az a levél lesz kiválasztva, és a részletpanel a forrását mutatja.

## 12c. Statisztika

A személy idővonal-nézetének szűrősávjában „Idővonal / Statisztika” váltó (`core/stats.py`, `GET /timeline/stats`; a felület: `ui/src/features/Stats.tsx`).

- **Ugyanazok az üzenetek:** a statisztika ugyanazokat a szűrőket kapja, mint az idővonal (személy, csatornák, irány, csak mellékletek), és ugyanazzal a feltétellel választja ki az üzeneteket (`_timeline_filters`), így mindig az éppen látott nézetet számolja.
- **Budapesti idő:** a hónap, a hét napja és az óra `Europe/Budapest` szerint, óraátállítás-helyesen, ugyanúgy, ahogy az idővonal napelválasztói.
- **Csempék:** üzenetszám és időszak, tőle/tőled (és rendszerüzenet), aktív napok az időszak napjaiból, medián válaszidő mindkét irányban (csak beszélgetésen belül, amikor a szó egyik féltől a másikhoz kerül), leghosszabb csend a két határoló üzenet dátumával.
- **Havi oszlopdiagram:** csatornánként egymásra rakva; az üres hónapok is a tengelyen maradnak, mert a csend is adat.
- **Hőtérkép:** a hét napja × óra, egyetlen árnyalat világostól sötétig.
- **Akadálymentesség:** mindkét grafikonnak van „Táblázat” nézete a pontos számokkal, egérrámutatásra pontos érték, a csatornákat jelmagyarázat és a csatorna neve is azonosítja (a szín sosem egyedül).
- **Csatornaszínek:** a halmozási sorrend rögzített (Messenger, WhatsApp, Instagram, Telegram, e-mail, Viber), és a palettaellenőrzőn világos és sötét felületen is átmegy. A Messenger (`#7a4ce0`) és a Viber (`#7a5cc0`) színe szinte azonos (ΔE 6,2), ezért a két szélre kerültek; ha mindkettő szerepel, a jelmagyarázat és a táblázat különbözteti meg őket.

## 12d. Vizsgálói jegyzetek

A vizsgáló saját megjegyzései egy üzenethez, egy személyhez vagy általánosan az ügyhöz (`core/notes.py`, séma `0010_notes.sql`, `0011_note_links.sql`).

- **Írás:** a jobb oldali sáv tetején mindig ott a jegyzetszerkesztő (összecsukható). Tárgya: a megnyitott személy, a kijelölt üzenet vagy „Általános” (az ügyhöz). A meg nem mentett piszkozat megmarad üzenet- és személyváltáskor, újraindításkor is. Ctrl+Enter: mentés.
- **Hivatkozás üzenetre:** a szövegben `[[üzenet:<id>]]`. Beszúrása: jelöld ki az üzenetet az idővonalon, majd „🔗 Kijelölt üzenet” vagy Ctrl+L (a kurzor helyére kerül, szerkesztéskor is). A jegyzetben a hivatkozás a küldő, az idő és a szöveg eleje; rákattintva megnyílik a személy idővonala annál az üzenetnél (szűrők nélkül), és a részletpanel mutatja. A program nem létező üzenetre mutató hivatkozást nem ment el. A hivatkozások a `note_link` táblába is bekerülnek: egy üzenetnél (részletpanel, 📝-jel a buborékon) és a személy „Jegyzetek” nézetében („Más jegyzetek, amelyek az üzeneteire hivatkoznak”) a rá hivatkozó jegyzetek is látszanak. Az audit-bejegyzés a hivatkozott üzenetek azonosítóit is rögzíti.
- **A 11-es séma** a `note` táblát újraépíti (az általános jegyzet miatt lazább CHECK). Ehhez a migráció-futtató az SQLite által leírt módon idegen kulcsok nélkül fut, és véglegesítés előtt `foreign_key_check`-et végez, különben a tábla eldobása a jegyzetváltozatokat is törölné.

- **Nem bizonyíték:** külön táblában (`note`), az importált adatoktól elválasztva; a felületen sárga, szaggatott keretben, a jelentésben „Vizsgálói jegyzet – nem a bizonyíték része” jelöléssel.
- **Nem írható át nyomtalanul:** minden mentés és a törlés is egy-egy változat (`note_revision`); törléskor a jegyzet csak rejtett lesz, a szövege a változatokban megmarad. Az audit-naplóba `note.create` / `note.edit` / `note.delete` kerül a szöveg SHA-256 hash-ével és hosszával (a szöveg maga nem: az a naplóban nem lenne javítható, és nem is kell). Változatlan szöveg mentése nem hoz létre új változatot. Az „Előzmények” ablak minden változatot a hash-ével mutat.
- **Összevonás:** egy összevont (eltűnt) személy jegyzetei a megmaradt személynél látszanak; összevont személyhez új jegyzet nem írható.
- **Felület:** üzenethez a részletpanelen (Ctrl+Enter: mentés); a buborékon 📝 jelzi, ha van jegyzete. A személy szűrősávjában „Jegyzetek” nézet: a személyről írtak és a személy üzeneteihez írtak, az üzenetre kattintva a részletpanel mutatja. Az oldalsáv „Jegyzetek” része az ügy összes jegyzete, szövegszűréssel.
- **Jelentés:** alapból benne vannak (a személyről a fejlécben, az üzenetekhez írtak és a rájuk hivatkozók az üzenet alatt; a hivatkozás a jelentésen belül az üzenetre ugrik, vagy kiírja, hogy az üzenet nincs ebben a jelentésben); a jelentés ablakában kikapcsolható, parancssorban `--no-notes`. Az audit `report.create` bejegyzése a jegyzetek számát is rögzíti.
- **Címkék és webcímek:** a szövegben `#szó` címke (betű, szám, `_`, `-`; szó belsejében vagy webcímben lévő `#` nem az), kattintásra a Jegyzetek nézet arra a címkére szűr; a címkék ékezet és kisbetű nélkül egyeznek („#Fenyegetes” = „#fenyegetés”), a nézet a címkéket darabszámmal sorolja fel. A `http(s)://` címek linkek, az asztali ablakból a rendszer böngészőjében nyílnak (a mondatzáró írásjel nem része a címnek); a jelentésben is linkek. Adatbázis-változás nincs: mindkettő a szövegből jön (`ui/src/features/noteLinks.ts`, a jelentésben `report._text_with_urls`).
- **Keresés:** a Jegyzetek nézetben ékezetfüggetlen, több szónál mindegyiknek szerepelnie kell a jegyzetben, a személy nevében, az üzenetben vagy a hivatkozott üzenetekben; fajtaszűrő (személyről / üzenethez / általános) és találatszám.
- **API:** `GET /notes[?person_id|message_id]`, `POST /notes`, `POST /notes/{id}/edit`, `POST /notes/{id}/delete`, `GET /notes/{id}/history`; az üzenetek `notes` mezője a jegyzetek száma.

## 12g. Megjelölt üzenetek és a válogatás-jelentés

A vizsgáló a lényeges üzeneteket megjelöli, személytől és beszélgetéstől függetlenül; a megjelöltekből időrendi jelentés készül (`core/marks.py`, séma `0012_message_marks.sql`).

- **Jelölés:** az idővonalon a buborék melletti ☆ (rámutatáskor látszik; megjelölve ★ marad), a részletpanel „☆ Megjelölés” gombja, vagy kijelölt üzenetnél az <kbd>M</kbd> billentyű (beviteli mezőben nem). Rendszerüzenet nem jelölhető.
- **Nem bizonyíték, de nyomon követhető:** a `message_mark` tábla csak az aktuális állapotot tartja; minden jelölés és levétel `message.mark` / `message.unmark` bejegyzés az audit-naplóban az érintett üzenetazonosítókkal (változás nélküli kérés nem kerül a naplóba).
- **„Megjelölt üzenetek” nézet** (oldalsáv ★): időrendi lista személyenkénti darabszámmal; kattintásra megnyílik a személy idővonala az üzenetnél; jelölés levétele egyenként vagy mind (megerősítéssel).
- **Szűrő:** a szűrősávban „★ Csak megjelöltek” (idővonal, média, statisztika és a „Jelentés ebből a nézetből” is követi; API: `marked_only`).
- **Válogatás-jelentés:** `POST /reports` `{"marked_only": true}` személy nélkül (parancssor: `report <ügy> --marked`): címe „Vizsgálati jelentés – megjelölt üzenetek”; a „Személyek” sor az érintetteket sorolja üzenetszámmal, az „Azonosítók” táblában személy oszlop van, a „Szűrők” sor pirossal „RÉSZLEGES JELENTÉS – csak a vizsgáló által megjelölt üzenetek”, az ügy összes üzenetéhez viszonyítva. A statisztikából a válaszidő kimarad (egyes üzenetekből nem értelmes). Az audit `report.create` bejegyzésébe a megjelölt üzenetek azonosítói és az érintett személyek is bekerülnek. Minden jelentésben a megjelölt üzenet fejlécében „★ megjelölt” áll.
- **API:** `GET /marks`, `POST /marks` `{"message_ids": […], "marked": true|false}` → `{"changed": […], "total": n}`; az üzenetek `marked` mezője.

## 12h. Közös idővonal

Több személy (legfeljebb 6) üzenetei egy idővonalon, időrendben: ki mikor kinek mit írt egy eseményről.

- **Megnyitás:** a személylistában jelöld ki őket (jelölőnégyzet), majd „Közös idővonal (n)”; új fül nyílik a nevekkel. Két kijelöltnél ott marad az „Összevonás…” is.
- **Mi van benne:** ugyanaz, mint az egyes idővonalakon (a csoportos üzenet a küldője idővonalán, a levél mindenkién, aki rajta van), összefésülve; egy üzenet, amely több kijelölt személyhez is tartozik, egyszer szerepel. A buborékon a beszélgetés neve is látszik. A szűrősáv, a Média és a Statisztika ugyanígy működik; a személyes „Jegyzetek” nézet itt nincs.
- **Jelentés:** „Jelentés ebből a nézetből” → „Vizsgálati jelentés – közös idővonal: A, B”; a „Személyek” sor személyenként mutatja az üzenetszámot (egy közös üzenet mindkettőnél számít), az „Azonosítók” táblában személy oszlop, a személyekről írt jegyzetek a nevükkel. Az audit-bejegyzésben `person_ids`. Parancssor: `report <ügy> --person 3 --person 7`.
- **API:** a `timeline`, `timeline/facets`, `timeline/stats`, `media` végpont `person_ids` paramétert is elfogad (ismételhető, legfeljebb 6); `POST /reports` `{"person_ids": [...]}`.

## 12i. Kulcsszólisták

Elmentett kifejezéslisták (pl. fenyegetés, pénz, drog), amelyeket a program az ügy összes üzenetének szövegében megkeres (`core/keywords.py`, séma `0013_keyword_lists.sql`).

- **Szabályok:** soronként egy kifejezés, `#` kezdetű sor megjegyzés. Kis- és nagybetű, ékezet nem számít (az FTS-index `unicode61 remove_diacritics 2`). A szó végi `*` bármilyen toldalékot enged (`fenyeget*`: fenyegetés, fenyegetett), `*` nélkül csak a pontos szó; több szó kifejezés (ebben a sorrendben, egymás mellett). Az üzenet szövegében keres (a küldő nevében, a beszélgetés címében nem), és a mellékletekből kiolvasott szövegben: `image_text_fts` és `audio_text_fts` (`keywords.ATTACHMENT_TEXTS`, oszlop `text`; csak hiba nélküli olvasat). Az ilyen találat a melléklet üzenetéhez számít; a kifejezés darabszáma üzenetekben értendő (egy üzenet egyszer, akárhol a találat). `search_terms(..., where)` üzenetenként a forrásokat is visszaadja; a `Hit.found_in` (`message`/`image`/`audio`) és az oldalon látható találatoknál `Hit.attachment_text` (az első találatot tartalmazó kiolvasott szöveg). A jelentésben a melléklet alatt a kiolvasott szöveg kiemelve, „gépi felismerés – a fájl a mérvadó” címkével (`report._read_text_html`); az exportban „Hol található” és „Melléklet szövege (gépi)” oszlop. A régebbi sémájú ügy (tábla nélkül) hibátlanul fut, csak az üzenetekben keres. A beírt szöveg csak szavakként kerül az FTS-lekérdezésbe, idézőjelek közé, így FTS5-szintaxisként semmi nem hat.
- **Eredmény:** kifejezésenként és személyenként a találatok száma, a találatok időrendben, a talált szavak kiemelve (a felület ugyanazzal a szabállyal emeli ki: `ui/src/features/keywordMatch.ts`); kifejezésre és személyre szűrhető; kattintásra az idővonal az üzenetnél nyílik. „★ Mind megjelölése”: a (szűrt) találatok megjelölése (legfeljebb 5000), így a megjelöltek jelentésébe kerülnek.
- **Jelentés a találatokból:** a lista találatai fölötti „Jelentés a találatokból…” gomb a kiválasztott kifejezéssel és személlyel (`POST /reports` `{"keyword_list_id", "keyword_term", "person_id"}`, parancssor: `report <ügy> --keywords ID [--term "pénz*"] [--person ID]`). Címe „Vizsgálati jelentés – kulcsszavak: <lista>”; a „Szűrők” sor „RÉSZLEGES JELENTÉS – csak a(z) „…” kulcsszólista találatai”; külön „Kulcsszavak” szakasz a lista akkori kifejezéseivel és kifejezésenként a jelentésben lévő találatok számával; az üzenetek szövegében a talált részek `<mark>`-kal kiemelve (ugyanaz a szabály: `keywords.match_ranges`, a felületen `keywordMatch.ts`), alatta „Kulcsszó: …”. Az audit `report.create` bejegyzésébe a lista neve és akkori kifejezései is bekerülnek (a lista később változhat). Egy jelentésbe legfeljebb 20 000 találat fér.
- **Nyomon követhető:** a listák létrehozása, módosítása (az előző kifejezésekkel) és törlése a kifejezésekkel együtt az audit-naplóba kerül (`keywords.create` / `keywords.edit` / `keywords.delete`).
- **API:** `GET /keyword-lists`, `POST /keyword-lists`, `POST /keyword-lists/{id}/edit`, `POST /keyword-lists/{id}/delete`, `GET /keyword-lists/{id}/hits?term=&person_id=&offset=&limit=`.

## 12j. Azonos fájlok

Ugyanaz a fájl (azonos SHA-256) több üzenetben: továbbított kép, ugyanaz a videó több beszélgetésben (`core/duplicates.py`). A blobok tartalom szerint vannak tárolva, így ez egy csoportosítás, új adat nem kell hozzá.

- **„⧉ Azonos fájlok” nézet:** a többször előforduló fájlok csoportjai előnézettel: hány helyen, hány beszélgetésben, hány személynél, a legkorábbi előfordulás (ki, mikor, melyik beszélgetésben), a SHA-256; „Előfordulások”: időrendi lista, kattintásra az idővonal az üzenetnél. Sorrend: a legtöbb beszélgetésben előfordulók elöl. Fájltípus-fülek; alapból csak a több beszélgetésben előfordulók és a 10 KB feletti fájlok (a kis fájlok főleg matricák, ikonok) – mindkettő kikapcsolható. Az e-mailek tárolt HTML-eredetije nem számít.
- **Óvatosan értelmezendő:** a „legkorábbi” csak a betöltött forrásokon belül az; egy korábbi példány lehet olyan beszélgetésben, amely nincs az ügyben. A felület ezt ki is írja.
- **Részletpanel:** ha egy üzenet melléklete máshol is előfordul: „⧉ <név> még N helyen előfordul” – rákattintva az Azonos fájlok oldal tetején a fájl előfordulásai.
- **API:** `GET /duplicates?kind=&min_conversations=&hide_small=&person_id=&offset=&limit=`, `GET /duplicates/{sha256}`; az üzenet-részletek mellékleteinél `copies`.

## 12ag. Csoportok

Menü: „👥 Csoportok” (`core/groups.py`, `GET /groups`, `GET /groups/{conversation_id}`, `features/Groups.tsx`).

- Csoportonként (`conversation.is_group = 1`): üzenetszám, időszak, tagok (aki írt benne: a küldő fiókja → személy, összevonás után a végső személy; e-mailnél a `message_participant` címzettjei is), ebből író, és a tulajdonos üzenetei. A Messenger / Instagram-export taglistája (`participants`) a `conversation_member` táblába kerül (séma `0019_conversation_member.sql`, v19; `ConversationRec.members`, `ingest.store_members`): így a soha nem író tag is látszik. A név olvasáskor kötődik személyhez (a beszélgetés küldőnevei, majd az azonos platform fiókjainak megjelenített neve, kisbetűsítve); egyezés nélkül a név magában áll, személy nem keletkezik.
- Korábbi importok pótlása: `ingest.backfill_members` (a forrás az ujjlenyomata alapján, `find_source`; csak a taglista kerül be, egy tranzakció, `members.backfill` audit-bejegyzés, ismételve semmit nem ad), `POST /groups/members/backfill`: az ügy összes `messenger` forrásán, az importáláskori útvonalon; hiányzó fájl `missing`, eltérő ujjlenyomat `changed`, nem Messenger-export `not_recognised`. A felület a gombot akkor mutatja, ha van taglista nélküli Messenger/Instagram-csoport (`Group.listed = 0`).
- Részletek: tagonként üzenetszám és időszak, a csoport üzenetei havonta (budapesti idő, üres hónap is).
- A csoport saját fülön nyílik (`Tab.kind = 'conversation'`, `openConversation`): a `PersonTimeline` „ki” paramétere (`who.ts` `Who`) most `{conversation: id}` is lehet, ami `conversation_id`-ként megy a `/timeline`, `/timeline/facets`, `/timeline/stats`, `/media` kérésekbe (ezek eddig is tudták). Beszélgetésnél nincs Hívások, Jegyzetek, Jelentés és Táblázat-export (azok személyre szólnak).

## 12ah. Személyi adatlap

A személy nézetének „Adatlap” füle (`core/profile.py`, `GET /persons/{id}/profile`, `features/Profile.tsx`): a személy üzenetei az idővonal szerint (`message.person_id` vagy `message_participant`); forgalom (összes, tőle / neki, hívás, időszak, csatornánként, évenként budapesti idő szerint, négyszemközti és csoportos beszélgetések száma), fiókok üzenetszámmal, csoportok (ahol írt – a küldő fiókja szerint –, vagy a taglista szerint tag; `groups._writers`, `groups._listed`), kinyert adatok a beszélgetéseiből (a szerver által tartott `entities` eredményből, előfordulás `person_id` szerint; fajtánként a 8 leggyakoribb, a tőle érkezettek száma, forrás), visszavonások (`unsent` eredményből), mellékletek fajtánként, a hangüzenet-átiratok ellenőrzöttsége, megjelölések, jegyzetek (a személyről vagy az üzeneteihez), kronológia-események. Semmit nem tárol.

## 12ai. Közös adatok

Menü: „⛓ Közös adatok” (`core/shared_ids.py`, `GET /entities/shared?include_urls=&kind=&person_id=`, `features/SharedIds.tsx`).

- A kinyert adatok (`entities.scan`, a szerver gyorsítótárából) közül azok, amelyek legalább két különböző személy beszélgetéseiben fordulnak elő. A személy az előfordulás `person_id`-ja (az idővonal szerint: négyszemközti beszélgetésben a másik fél, csoportban az író; a tulajdonos csoportüzenete senkié), a tulajdonos(ok) kihagyva. A webcímek csak kérésre (`include_urls`).
- Adatonként személyenként: üzenetek, ebből a személytől érkezett (`direction = 'in'`), első és utolsó előfordulás; a személyek az első előfordulás szerint. `pairs`: személypárok a közös adatok száma szerint (az első 30), fajtánként.
- Az adatlap (`profile`) `shared_with` mezője: kiknél fordulnak elő ugyanezek az adatok (webcímek nélkül, az első 8).

## 12af. Visszavont üzenetek

Menü: „↶ Visszavont üzenetek” (`core/unsent.py`, `GET /unsent?person_id=&by=owner|others&offset=&limit=`, `GET /unsent/{message_id}/context`, `features/Unsent.tsx`).

- Felismerés: a Messenger-importáló a `is_unsent` / `isUnsent` üzenetet „Üzenet visszavonva” rendszerüzenetként tárolja (a küldő nevével, fiók nélkül); a WhatsApp törölt üzenetének nyoma a szövegben marad („This message was deleted”, „Ez az üzenet törölve lett”, „Törölted ezt az üzenetet” – `unsent.DELETED`). A szöveg az exportból nem állítható vissza.
- Ki vonta vissza: a küldő neve (kisbetűsítve, szóközök egységesítve) a tulajdonos neveivel (személynév, fiókok megjelenített neve) összevetve; egyébként a beszélgetés többi, fiókkal rendelkező üzenetének küldőneve → személy (`_final_person`). A beszélgetés gazdája a `message.person_id`.
- Hullám (`bursts`): ugyanaz a küldő, ugyanaz a beszélgetés, legalább 3 visszavonás, egymás után legfeljebb 10 perccel; a nagyobbak elöl. Összesítés (`summary`): összes / tulajdonos / mások, személyenként (tulajdonos / ő-mások bontásban), havonta (budapesti idő, üres hónap is). Környezet (`context`): a beszélgetés előtte és utána lévő 3–3 üzenete.
- Semmit nem tárol; a szerver addig tartja az eredményt, amíg az üzenetek, az összevonások, a tulajdonos vagy a személyhez rendelés nem változik.

## 12k. Hívások

A hívásokat az importálók üzenetként tárolják (`kind = 'call'`); a `core/calls.py` ezekből számol, új adat és újraimportálás nem kell. A (régi, üres) `call` táblát semmi nem használja.

- **Ami ismert:** a Telegram megadja, ki kezdeményezte (a rekord küldője), a fogadott hívás időtartamát, és hogy nem fogadták-e (nem fogadott / foglalt → „nem fogadott”); a Messenger csak az időtartamot. Az importáló ezt a szövegbe írja („Hívás · 42 mp”, „Hívás (nem fogadott)”), innen olvasható vissza.
- **Ki hívott:** a tulajdonos, ha a hívó neve olyan név, amellyel a tulajdonos azon a csatornán üzenetet küld, vagy a tulajdonos neve / fiókjainak megjelenített neve; különben a másik fél; ha a csatornán a tulajdonos neve nem ismert: ismeretlen irány.
- **Állapot:** fogadott (van időtartama), nem fogadott (az export így jelöli), időtartam nélkül (egyik sem: pl. letették, mielőtt felvették volna).
- **„📞 Hívások” nézet** és a személy szűrősávjának „Hívások” füle (közös idővonalon is): összesítő (hívás, ki hívott, fogadott / nem fogadott, beszélgetési idő), havi bontás sávval (üres hónap is), személyenként táblázat (kattintásra szűr), időrendi lista irány- és állapotszűrővel; kattintásra az idővonal az üzenetnél.
- **Jelentés:** a „Statisztika” szakaszban „Hívások” (szám, ki kezdeményezte, fogadott / nem fogadott, beszélgetési idő), a jelentés üzeneteire.
- **API:** `GET /calls?person_id=&person_ids=&direction=in|out&status=answered|missed|unknown&offset=&limit=`.

## 12l. Áttekintés (kezdőlap)

Az ügy egy pillantásra (`core/overview.py`, `GET /overview`); induláskor és akkor is ez látszik, ha nincs nyitott fül (menü: „🏠 Áttekintés”).

- **Tartalom:** üzenet-, személy-, melléklet- (ebből hiányzó), hívás- és forrásszám, az időszak, a csatornák darabszámmal; üzenetek havonta (oszlopdiagram, üres hónap is, a legforgalmasabb kiírva); a legaktívabb 8 kapcsolat (üzenetszám, időszak, kattintásra az idővonal); „Hol tart a vizsgálat” sáv (`overview.progress`, az `Overview.progress` mező: lépésenként `{key, title, section, state, items: [{label, value, section, state, hint}]}`, a menü csoportjai szerint; az állapot `done` / `partial` / `warn` / `todo` / `info`, a felületen jellel és szóval, nem csak színnel; forrás: a források, `ocr.status`, `speech.status` (hangüzenetek, külön a videók), a tulajdonos, `identity.suggestions` függő darabszáma, összevonások, kulcsszólisták, megjelölések, jegyzetek, kronológia, az audit-napló bejegyzései (forrásellenőrzés, export, jelentés, átadási csomag) és az ügy melletti `*.mentes-*` mappák legújabb adatbázisának ideje – egyik mentést sem nyitja meg; a nézetek megtekintését nem követi, ezért a 4–5. lépésnek nincs „kész” állapota); a 10 legutóbbi audit-bejegyzés magyar megnevezéssel és rövid összefoglalóval (a teljes rekord az audit-napló marad); a források (típus, útvonal, üzenetszám, importálás ideje).
- Semmit nem tárol, mindig a pillanatnyi állapotot számolja; a havi bontás UTC-óránként SQL-ben, majd órákból budapesti hónapba (az eltolódás mindig egész óra, így pontos).

## 12m. Biztonsági mentések kezelése

A Beállítások „Biztonsági mentések” része (`core/backup.py`: `list_backups`, `check_backup`, `delete_backup`).

- **Mi számít mentésnek:** az ügy mappája mellett lévő `<ügy>.mentes-…` mappák (az importálás előtti automatikusak és a kézzel készültek is).
- **Lista:** mappa, időpont, méret, a *kiolvasott* sémaverzió (nem a mappanévből), üzenetszám, az audit-napló bejegyzéseinek száma; jelzi a régi, csatolmány-másolatot is tartalmazó mentést. Az adatbázist `mode=ro&immutable=1` módon nyitja, így a megtekintés semmit nem ír a mentésbe (`-shm`, `-wal` sem keletkezik).
- **Ellenőrzés:** SQLite `integrity_check` és a mentett audit-napló hash-lánca (`audit.verify_file`, írás nélkül), az adatbázis SHA-256-ja.
- **Mentés most:** `backup_case(…, "kezi")`, naplózva (`backup.create`).
- **Törlés:** megerősítéssel (a legfrissebbnél külön figyelmeztetés); csak olyan mappa törölhető, amelynek neve a mintára illik, az ügy mellett van, és csak mentésfájlokat tartalmaz (`threadline.db`, `-wal`, `-shm`, `audit.log`, régi `blobs/`) – más fájl esetén a program megtagadja. Előtte az adatbázis SHA-256-ja, mérete, sémája és üzenetszáma `backup.delete` bejegyzésként az audit-naplóba kerül.
- **API:** `GET /backups`, `POST /backups`, `GET /backups/{név}/check`, `POST /backups/{név}/delete`.

## 12n. Audit-napló nézet

A menü „Audit” oldala (`features/Audit.tsx`; `core/overview.py`: `audit_page`, `audit_export`; `core/audit.py`: `verify_file`).

- **Állapot:** a hash-lánc ellenőrzése (sérülésnél a *első hibás bejegyzés sorszáma*, és a lista azt pirossal jelöli), a lánc utolsó hash-e (aki ezt feljegyzi, később a napló végének levágását is kimutathatja), a fájl SHA-256-ja és mérete.
- **Lista:** minden bejegyzés, a legfrissebb elöl: sorszám, időpont, magyar megnevezés, rövid összefoglaló, ki végezte (vizsgáló / rendszer / importálás / parancssor); kibontva a művelet kódja, a nyers időbélyeg, a hash, az előző hash és a teljes `details` JSON. Szűrés műveletre (darabszámmal), napokra (Europe/Budapest, mindkét nap beleértve) és szavakra (ékezet- és kisbetűfüggetlen, a részletekben is keres); 100-asával lapoz.
- **Export:** ZIP: az `audit.log` változatlanul és egy `ELLENORZES.txt` (SHA-256, méret, bejegyzésszám, utolsó hash, az ellenőrzés eredménye, a lánc képlete és a `certutil` parancs a hash ellenőrzéséhez). Az export maga is bejegyzés (`audit.export`, az exportált példány hash-ével).
- **API:** `GET /audit/verify` (`bad_entry`, `last_hash`, `sha256`, `size` is), `GET /audit/entries?action=&from_ts=&to_ts=&q=&offset=&limit=`, `GET /audit/export`.

## 12o. Átadási csomag

Jelentések és táblázatok átadása hatóságnak, ügyvédnek, szakértőnek egyetlen ZIP-ben (`core/handover.py`). Táblázat (`exports`, `tablazatok/…`) és a jelentés PDF-je (`jelentesek/….pdf`) is bekerülhet, ugyanúgy hash-ellenőrzéssel: eltérő fájlt a program nem csomagol.

- **Indítás:** a Jelentések oldalon a sorok elején kijelölt jelentésekből „Átadási csomag…”; megadható az ügyszám / hivatkozás, az átadó, az átvevő és megjegyzés, és hogy az audit-napló is kerüljön-e bele.
- **A ZIP tartalma:** `jelentesek/…html` (mindegyik csak akkor, ha a hash-e egyezik a készítéskor az audit-naplóba rögzítettel; különben a program megtagadja), `audit/audit.log` + `audit/ELLENORZES.txt` (ha kérték; a csomagolás pillanatának állapota – magát az átadást rögzítő bejegyzést így még nem tartalmazza), `SHA256SUMS.txt` (minden fájl SHA-256-ja, a jegyzőkönyvé is; `sha256sum -c`-vel ellenőrizhető formátum), `ATADAS-ATVETELI-JEGYZOKONYV.html` (nyomtatható: ügy, hivatkozás, időpont, átadó, átvevő, a fájlok listája méretükkel és hash-ükkel, aláírási helyek; szkript nélkül, saját CSP-vel).
- **A csomag hash-e:** a ZIP a saját hash-ét nem tartalmazhatja, ezért a felület kiírja, az audit-naplóba `handover.create` bejegyzésként kerül (a benne lévő fájlok hash-ével együtt), a jegyzőkönyvben pedig üres sor van a kézi beírásához.
- **Megőrzés:** `<ügy>/atadas/<időpont>-<hivatkozás>.zip`; a Jelentések oldal alján a csomagok listája (az audit-naplóból) letöltéssel és ellenőrzéssel (a fájl hash-e egyezik-e a rögzítettel).
- **API:** `POST /handovers`, `GET /handovers`, `GET /handovers/{név}`, `GET /handovers/{név}/verify`.

## 12p. Kapcsolati háló

Menü: „🕸 Kapcsolati háló” (`core/network.py`, `GET /network?limit=`, `features/Network.tsx`).

- **Csomópontok:** a legtöbb üzenetet váltó N személy (csúszka: 10–80); középen a tulajdonos. A távolság logaritmikus: a legaktívabb a legbelső, a legkevésbé aktív a legkülső körön; a kör mérete az összes üzenet. A tulajdonossal összekötő vonal vastagsága a négyszemközti üzenetek száma (pontozott, ha csak csoportban írt).
- **Csoportkapcsolat:** két személy között szaggatott ív, ha ugyanabba a csoportos beszélgetésbe írtak; vastagsága a közös csoportok száma. Az exportok tagsági listát nem adnak, ezért „résztvevő” = aki írt a csoportba (a felület ezt kiírja). Egymás mellé kerülnek, akiknek ugyanaz a legaktívabb csoportjuk.
- **Kezelés:** rámutatáskor (vagy billentyűzetfókusznál) kiemelődnek a személy kapcsolatai, és az adatlap mutatja az üzenetszámokat, az időszakot és a közös csoportokat a társakkal; kattintásra / Enterre az idővonal. A csoportkapcsolatok kikapcsolhatók. Az ábra alatt táblázat ugyanezekkel az adatokkal és a csoportok aktív résztvevőivel.

## 12q. Kommunikációs változások

Menü: „📈 Változások” (`core/changes.py`, `GET /changes`, `features/Changes.tsx`). Egyszerű, kézzel ellenőrizhető szabályok; a program nem ítél, csak megmutatja, hol érdemes megnézni.

- **Elhallgatás:** legalább `silence_days` (alap: 30) nap üzenet nélkül, közvetlenül egy forgalmas szakasz után (az utolsó üzenet előtti 30 napban legalább `min_before`, alap: 50 üzenet). A végén is: ha a személy utolsó üzenete ennyivel az ügy utolsó üzenete előtt van („azóta nincs üzenet, a bizonyíték végéig”). Kiírja a csend hosszát, az előtte és az utána lévő 30 nap üzenetszámát.
- **Megugrás:** egy hét (hétfő–vasárnap, Europe/Budapest), amelyben legalább `min_surge` (alap: 50) üzenet volt, és ez legalább `factor` (alap: 5)-szöröse a személy szokásos hetének (azoknak a heteknek a mediánja, amelyekben írt); az egymást követő ilyen hetek egy esemény.
- **Éjszakai aktivitás:** egy hét, amelyben 0 és 6 óra között (budapesti idő) legalább `min_night` (alap: 20) üzenet volt, és ez legalább `night_factor` (alap: 4)-szerese a személy szokásos éjszakai forgalmának (éjszakai üzenetek / aktív hetek); az egymást követő hetek egy esemény. A heti éjszakai számok a `Series.nights`-ban.
- **Csatornaváltás:** egy csatorna (platform), amelyen a személlyel a beszélgetés legalább `channel_after_days` (alap: 30) nappal az első üzenete után indul, és ott legalább `min_channel` (alap: 20) üzenet van. „Átköltözés” (`moved`), ha az indulás utáni 30 napban a többi csatorna forgalma legfeljebb a fele az előtte lévő 30 napénak (és az legalább 10 volt), különben „új csatorna a régi mellett”. Csak egy személyhez tartozó fiókok között látszik (azonos név, vagy összevonás után).
- Csak a legalább `min_messages` (alap: 100) üzenetes kapcsolatok; az üzenetek a személy idővonaláé (küldött és kapott). A küszöbök a felületen állíthatók.
- **Felület:** fajtaszűrő darabszámmal, rendezés súly (elhallgatás: előtte-üzenetszám × ln(napok); megugrás: csúcs / szokásos) vagy idő szerint; minden eseménynél heti oszlopdiagram az ügy végéig, az esemény szakasza kiemelve; „Megnyitás az idővonalon” (az utolsó üzenet a csend előtt / a hét első üzenete).
- A jelentésszerkesztő „Kommunikációs változások” fejezete az alapküszöbökkel a 30 legjelentősebbet adja (időrendben).

## 12r. Ügyek: váltás és új ügy a felületről

A címsor ügygombja („📁 <ügy> ▾”) nyitja az „Ügyek” ablakot (`threadline/cases.py`, `GET /cases`, `POST /cases/open`, `features/Cases.tsx`).

- **Legutóbbi ügyek:** a gépen megnyitott ügyek (legfeljebb 20) a felhasználó saját mappájában (`%LOCALAPPDATA%\Threadline
ecent.json`), sosem egy ügyben; mindegyiknél útvonal, üzenetszám, séma, időszak, utolsó megnyitás. A többi ügyet a program csak olvassa: változtathatatlan módban, kivéve ha `-wal` fájllal maradt (akkor sima csak-olvasó kapcsolat, amely legfeljebb a `-shm` indexet hozza létre, ahogy megnyitáskor is), az adatukat sosem változtatja.
- **Váltás:** egy ügy a listából, vagy útvonallal / a Windows mappaválasztójával; megerősítés után a program elindít egy új Threadline-folyamatot a választott üggyel (ugyanabban a módban: ablak vagy böngésző), és a régit bezárja (az ablakot, böngészős módban a szervert). Egy folyamat = egy ügy. Csak olyan mappa nyitható meg, amelyben van `threadline.db` (egy üres mappában az `open_case` csendben létrehozná).
- **Új ügy:** szülőmappa + név (tiltott karakterek nélkül, `.threadline` végződéssel); csak nem létező vagy üres mappába.
- **Indítás:** `Threadline.cmd` ügy nélkül a legutóbb megnyitott (még létező) ügyet nyitja, ha nincs, az `ugy.threadline`-t; `python -m threadline.app` ügy nélkül ugyanígy.
- Tesztelve böngészős és ablakos módban is (ideiglenes `LOCALAPPDATA`-val, hogy a próbák ne kerüljenek a valódi listába).

## 12s. Ügyadatok, új ügy, folytatás

- **Ügyadatok** (`core/casemeta.py`, séma `0014_case_meta.sql`, kulcs–érték tábla az ügyben): ügyszám (az ügyet mindenhol ez nevezi meg; ha nincs, a mappanév), státusz (`active` Folyamatban, `suspended` Felfüggesztve, `closed` Lezárva), leírás, a vizsgálatot készítő neve és szerepköre (`investigator` Vizsgáló, `analyst` Elemző – a programot vizsgálók és elemzők használják). A korábbi `title` mezőt a program még olvassa, de nem mutatja; ismeretlen szerepkör olvasáskor Vizsgálóként jelenik meg. Az ügymappával együtt utazik; minden változás `case.update` audit-bejegyzés a régi és az új értékkel (változatlan mező nem kerül a naplóba). API: `GET /case`, `POST /case`.
- **Jelentés:** az összefoglalóban „Ügyszám” és „A vizsgálatot készítő” (név, szerepkör) sor; a `report.create` bejegyzésben `author` és `case`. Az átadási csomag átadója és hivatkozása ebből töltődik elő.
- **Új ügy** (címsor „＋ Új ügy”, Ügyek oldal): a szerver maga hozza létre (`CaseDirectory.create`: mappa, adatbázis, ügyadatok, audit), majd átvált rá; a név és a szerepkör a nyitott ügyből előtöltve. **Ügyek oldal:** az ügy adatai szerkeszthetők; a gépen megnyitott ügyek (legfeljebb 100) státusszal, ügyszámmal, a vizsgálatot készítővel, státuszszűrővel – az adatokat a többi ügyből csak olvasva veszi; „Levétel a listáról” csak a listát érinti. Nem folyamatban lévő ügynél sáv jelzi a státuszt; a munka folytatható.
- **Folytatás:** a fülek, az aktív fül és a jegyzetpiszkozat ügyenként tárolódik (`threadline.tabs.<ügykulcs>` stb.; az ügykulcs a `/status` `case_key`-e, az ügy útvonalának hash-e) – korábban közösek voltak, így ügyváltás után egy másik ügy fülei (más személyazonosítókkal) jelenhettek meg. A régi közös listát egyszer az első megnyitott ügy veszi át.
- **Állandó port:** az ablak a tárolóját az oldal eredete (port is) szerint tartja, és a program eddig minden indításkor véletlen portot kapott, így a fülek, piszkozatok, beállítások egy újraindítást sem éltek túl. Most a program a felhasználói adatmappában (`port`) megjegyzi a portját, és legközelebb azt kéri; ügyváltáskor néhány másodpercig vár rá (a régi ablak még fogja), utána szabad portot választ, és azt jegyzi meg. A hozzáférési kulcs továbbra is indításonként új.

## 12t. Kinyert adatok

- `core/entities.py`: az üzenetszövegekből és a mellékletekből kiolvasott szövegből (`image_text`, `audio_text`, csak hiba nélküli olvasat; `Occurrence.source` = `message`/`image`/`audio`, `Occurrence.attachment` = a fájl neve, `Entity.sources`; ugyanaz az adat egy üzenetben és a mellékletében: egy üzenet, két előfordulás; az export „Hol található” és „Melléklet” oszloppal; a gyorsítótár kulcsa a két tábla darabszámát és utolsó idejét is figyeli) telefonszám, e-mail, webcím, IBAN, magyar bankszámlaszám, kriptocím. Minden jelölt ellenőrzött: telefon csak `+`, `00`, `06`, `36` kezdettel, 9–15 számjeggyel (magyar szám pontosan 36 + 8 vagy 9 jegy), dátumszerű sorozat nem; normalizálás a program többi részével azonos `normalize_phone`-nal; IBAN országonkénti hossz és mod-97; bankszámla 2×8 vagy 3×8 jegy, blokkonként 9-7-3-1 ellenőrzés; kriptocím pénznemenként (`crypto_currency`): Bitcoin és Litecoin (Base58Check verzióbájt vagy bech32/bech32m ellenőrzőösszeg), Dogecoin, Tron és XRP (Base58Check, az XRP saját ábécéjével), Ethereum / EVM (`0x` + 40 hex; EIP-55 nincs ellenőrizve, mert a Keccak nincs a szabványkönyvtárban), Monero (95 jel, 4/8 kezdet), Solana (32 bájt Base58 – csak ha az üzenet „sol”/„solana”/„phantom” szót tartalmaz, különben bármely hosszú Base58 szó átmenne). A pénznem az `Entity.detail`; `GET /entities?kind=crypto&currency=` szűr, a válasz `currencies` darabszámot ad. A Kulcsszólisták „+ Kész lista” menüje kész listákat nyit a szerkesztőben (Kriptovaluta, Csatornaváltás, Nyomeltüntetés, Találkozó-szervezés; `ui/src/features/keywordPresets.ts`; csak mentéskor jönnek létre, naplózva). Átfedő találatokból az elsőként felismert fajta marad (webcím → e-mail → IBAN → számla → kripto → telefon).
A *Kié* az ügy fiókjaiból, a megadott azonosítókból és a névjegyzékből.
- API: `GET /entities?kind=&q=&offset=&limit=` (fajtánkénti darabszám, előfordulások nélkül), `GET /entities/{kind}/{value}` (az előfordulások üzenetenként, kivonattal). Felület: „Kinyert adatok” menüpont; az előfordulásból ugrás az idővonalra, megjelölés egyenként vagy mind.

## 12u. Képek metaadatai (EXIF)

- `core/exif.py`, külső csomag nélkül: JPEG (APP1 „Exif”), PNG (`eXIf`), WebP (`EXIF` darab), HEIC/HEIF/AVIF (a `meta` doboz `iinf`/`iloc` szerinti „Exif” eleme), TIFF. Csak a TIFF-szerkezetet értelmezi (IFD0, Exif IFD, GPS IFD); minden eltolás határellenőrzött, minden IFD egyszer olvasott (hurok ellen), legfeljebb 500 bejegyzés/IFD, a fájl elejéből 512 KB-ot olvas (HEIC-nél az elemet a helyéről). Sérült fájl: nincs eredmény, nincs hiba.
- Mezők: gyártó, típus (a típusba beleírt gyártó nem ismétlődik), szoftver, objektív, sorozatszám, képazonosító, szerző, jogtulajdonos, leírás, készítés (`DateTimeOriginal`, ha nincs, `DateTimeDigitized`) és időeltolása (`OffsetTimeOriginal`), módosítás, méret, tájolás, GPS (fok, magasság, UTC-idő). Időeltolás nélkül a készítési idő Europe/Budapest szerint számolódik, `taken_zone_known = false` jelzéssel.
- Jelzők: `gps`; `later` (a készítés több mint 10 perccel a küldés után – időzóna nélkül 3 óra ráhagyással); `old` (30 napnál régebbi a küldéskor); `edited` (szoftver van, készülék nincs).
- Nincs tárolva: az ügy képein kérésre fut végig (egy fájl egyszer, akkor is, ha többször küldték), az eredményt a szerver a mellékletek/összevonások változásáig tartja. API: `GET /images/meta?flag=&q=&person_id=&offset=&limit=` (`checked`: az átnézett képek száma, `counts`, `devices`), `GET /images/exif/{sha256}` (egy kép, az üzenet részleteihez; nem a médiakulcsos útvonalon).

## 12v. Export táblázatba (CSV / Excel)

- `core/export.py`, csak a szabványkönyvtárral. `Table` (oszlopok fajtával: szöveg, egész, tört, idő) → `write_csv` (UTF-8 BOM, `;`, képletvédelem: `= + - @` kezdetű cella elé `'`) vagy `write_xlsx` (saját SpreadsheetML: inlineStr cellák, valódi dátum Europe/Budapest szerint `yyyy.mm.dd. hh:mm:ss` formátummal, rögzített és szűrhető fejléc, oszlopszélességek, második lap „Forrás”; XML-ben tiltott vezérlőkarakter → U+FFFD, 32 767 karakteres cellakorlát – mindkettő megszámolva és a „Forrás” lapon jelezve). A munkalap folyamként íródik a ZIP-be.
- Táblák: `message_table` (üzenetsor + forrás: forrás és SHA-256, fájl a forrásban, rekord-azonosító, eredeti időbélyeg, fájl SHA-256; mellékletek neve és SHA-256-ja, reakciók, megjelölt), `call_table`, `entity_table` (előfordulásonként egy sor), `image_table`. Legfeljebb 1 000 000 sor.
- API: `POST /exports` (`ExportIn`: `kind` = timeline | search | marks | keyword | calls | entities | images, `format`, és a nézet szűrői – a keresés ugyanazzal a `_search_clauses`-szal, az idővonal a `_timeline_filters`-szel, a kulcsszó a `run_list`-tel szűr, mint a nézet), `GET /exports` (az audit-naplóból), `GET /exports/{name}`, `GET /exports/{name}/verify`. A fájl `<ügy>/exports/<idő>-<cím>.<csv|xlsx>`; `export.create` audit-bejegyzés: fájl, SHA-256, méret, formátum, fajta, cím, sorok, szűrők, módosított cellák, készítő, ügyszám.

## 12w. Kronológia

- Séma `0015_chronology.sql`: `chronology_event` (kezdet UTC ms, opcionális vég, pontosság: `time` | `day` | `month` | `approx`, megnevezés, leírás, kategória, létrehozás/módosítás, `deleted_at`), `chronology_link` (esemény ↔ üzenet), `chronology_person` (kézzel megadott érintettek), `chronology_revision` (minden mentett változat JSON-pillanatképként: `create` | `edit` | `delete`).
- `core/chronology.py`: ellenőrzés (megnevezés kötelező, vég nem lehet a kezdet előtt, létező üzenetek és személyek – összevont személy a megmaradóra fordítva, legfeljebb 200 üzenet), létrehozás / módosítás (változatlan mentés nem új változat) / törlés (rejtés) tranzakcióban; audit: `chronology.create` / `.edit` / `.delete` az időponttal, megnevezéssel, kategóriával, üzenet- és személyazonosítókkal és a pillanatkép SHA-256-jával. `list_events`: időrendben, az üzenetek kontextusával (`resolve_links`), az érintettek = kézzel megadottak + az üzenetek személyei (összevonás követve), szűrés személyre és kategóriára.
- `core/chronology_report.py`: HTML-jelentés a többivel azonos módon (`reports/`, `report.create`, a Jelentések listájában, ellenőrizhető, átadási csomagba tehető): összefoglaló, áttekintő táblázat, eseményenként a vizsgálói megállapítás (jelölve) és az alátámasztó üzenetek teljes szövege forrásadatokkal. Export: `kind=chronology` (eseményenként egy sor).
- API: `GET /chronology?person_id=&category=`, `POST /chronology`, `POST /chronology/{id}/edit`, `POST /chronology/{id}/delete`, `GET /chronology/{id}/history`, `GET /chronology/by-message/{message_id}`, `POST /chronology/report`. Felület: „Kronológia” menüpont; az üzenet részleteinél „＋ Kronológiába” és az üzenet eseményei.

## 12x. Jelentés PDF-ben

- `core/pdf.py`: a gépen lévő Chromium-alapú böngésző (Windowson Edge; máshol Edge, Chrome, Chromium; `THREADLINE_PDF_BROWSER` felülírja) nyomtatja: fejléc nélküli mód, eldobható profil, a jelentés privát másolata ASCII útvonalon, hálózat tiltva (a jelentés CSP-je is tilt minden kérést). Az Edge indítója azonnal visszatér, a nyomtatást gyerekfolyamat végzi, ezért a program a teljes PDF-re vár (`%PDF-` eleje, `%%EOF` vége, nem nő tovább), majd a profilmappát addig próbálja törölni, amíg sikerül.
- Csak a készítéskori hash-sel egyező jelentésből; `<ügy>/reports/<ugyanaz a név>.pdf`; audit: `report.pdf` (fájl, SHA-256, méret, a forrásjelentés és hash-e, a nyomtató böngésző neve). A jelentéslista `pdf` mezője az audit-naplóból. API: `GET /pdf/available`, `POST /reports/{név}/pdf`, `GET /reports/{név}/pdf`, `GET /reports/{név}/pdf/verify`.

## 12y. A források újraellenőrzése

- `core/sources.py`: egyfájlos forrás (ZIP, postafiók, adatbázis): a fájl(ok) hash-e újra, az importtal azonos módon (több fájlnál a rendezett hash-ek hash-e), összevetve a `source.sha256`-tal. Mappa (nincs egyetlen hash): az üzenetek forrásfájljai (`provenance.file_path`) egyenként, a `provenance.sha256`-tal összevetve. Állapot: `ok` | `changed` | `missing` | `partial`. Csak olvas; audit: `source.verify` az eredménnyel (rögzített és mostani hash, ellenőrzött / eltérő / hiányzó fájlok, időtartam).
- API: `POST /sources/{id}/verify`; a `GET /sources` minden forrásnál az utolsó ellenőrzést is adja (`last_check`, az audit-naplóból).

## 12z. Hasonló képek

- `core/similar.py`: 64 bites különbség-hash (dHash: 9×8 szürke kép, szomszédos pixelpárok) + átlagszín. A képet a program ablaka (böngészőmotor) bontja ki és kicsinyíti (`createImageBitmap`, `resizeQuality: high`) – Pillow nélkül; a szerver a `<ügy>/cache/kephash.json`-ba menti (`sha256 → "hash:rrggbb"`, `flat`, `error`; származtatott adat, törölhető). Részletszegény kép (a 9×8 pixel tartománya < 10): `flat`, kimarad.
- Csoportosítás: két kép párt kap, ha a hash-ek legfeljebb `max_distance` bitben (alap 8, max 12) térnek el, és – alapból – az átlagszín árnyalata (kromatikusság: r, g, b / összeg) legfeljebb 0,05-tel; a csoport a párok összefüggő komponense. Gyors keresés a skatulya-elvvel: d bit eltérésnél a 64 bit d+1 darabjából legalább egy pontosan egyezik, így csak a közös darabú képek hasonlítódnak össze (véletlen adaton a teljes összevetéssel egyezik – teszt). Mérés: Windows-háttérképek átméretezett / újratömörített / 4%-kal levágott változatai 1–8 bit, más képek 22–35 bit; azonos elrendezésű, más színű háttérképeket a színfeltétel választja szét.
- API: `GET /images/to-hash`, `POST /images/hashes`, `GET /images/similar?max_distance=&same_colour=&hide_small=&person_id=`. Felület: „Hasonló képek” (elemzés 4 párhuzamos szállal, megszakítható, folytatható).

## 12aa. Aktivitási térkép

- `core/activity.py`: üzenetek (hívás és rendszerüzenet nélkül) a hét napja × óra szerint Europe/Budapest időben (az időeltolás óránként egyszer számolva; a téli/nyári váltás napjai tesztelve), plusz csúcsnap, csúcsóra, csúcscella, éjszakai (0–6) és hétvégi arány.
- API: `GET /activity?person_ids=&direction=&from_ts=&to_ts=` (az egész ügy + legfeljebb 6 személy, a személy szűrése az idővonaléval azonos). Felület: egyszínű, 6 fokozatú skála térképenként a saját maximumhoz mérve, jelmagyarázat, rámutatásra érték, táblázatos nézet.

## 12ab. Kapcsolati háló időszakra

- `contact_network(…, from_ts=, to_ts=)`: mindhárom lekérdezés (személyek forgalma, csoporttagság, csoportok üzenetszáma) csak az időszak üzeneteit számolja; a válasz az ügy első/utolsó üzenetét is adja (évenkénti gombokhoz).

## 12ac. Szöveg a képeken (OCR)

- `core/ocr.py`, két motor, egyik sincs a csomagban: **Windows** (`Windows.Media.Ocr`, a `core/ocr_windows.ps1` hajtja Windows PowerShell 5.1-ből; csak ASCII, mert BOM nélkül az ANSI kódlapon olvassa; egy indítással 40 kép; a kis képeket 1600 px-re nagyítja, a túl nagyokat a motor maximumára kicsinyíti) és **Tesseract** (a PATH-on vagy a szokásos telepítési mappában; `tesseract <fájl> stdout -l hun+eng`). A nyelvek a gépen telepítettek (`AvailableRecognizerLanguages`, `--list-langs`); az a motor kerül előre, amelyik tud magyarul.
- Tárolás: `image_text` (v16) képfájlonként (SHA-256) egy olvasat: szöveg, hiba, motor, motorverzió, nyelv, méret, időpont; `image_text_fts` (unicode61, ékezet nélkül). Új olvasat a régi helyére kerül; minden futás `ocr.run` audit-bejegyzés (motor, verzió, nyelv, darabszámok, állapot). Hibás olvasat (hiányzó fájl, nem bontható kép) újrapróbálható.
- Futtatás háttérszálon, saját írókapcsolattal, kötegenként mentve (megszakítás legfeljebb egy köteget veszít); egyszerre egy futás.
- Mérés (szintetikus képek): Windows en-US ~0,1 s/kép, az ő/ű/á/í egy részét elrontja (ö, ü, å, f), a valós számlaszámot, IBAN-t, telefonszámot, bitcoin-címet jól olvassa, de az „1111”-hez hasonló sort egészében kihagyhatja; Tesseract eng ~0,3 s/kép, a számokat hibátlanul, az ékezeteket rosszabbul olvassa. Magyar nyelvi adattal mindkettő javul.
- API: `GET /ocr` (motorok, állapot, futás), `POST /ocr/run {engine, language, include_small, redo}`, `POST /ocr/stop`, `GET /ocr/search?q=&person_id=&only_text=`, `GET /ocr/text/{sha256}`; `GET /search?in_images=true` (és a keresés exportja): az üzenet akkor is találat, ha egy képének szövege illik (ekkor idő szerinti sorrend, mert a két FTS-index pontszáma nem vethető össze).

## 12ad. Hangüzenetek átirata (beszédfelismerés)

- `core/speech.py`: Whisper a **faster-whisper** csomaggal (CTranslate2, processzoron, `int8`, a szálak száma a logikai magok fele). A csomag a program része (`requirements.txt`, PyInstaller-spec: a CTranslate2 és az ONNX Runtime natív könyvtárai, a faster-whisper Silero-VAD modellje); a beszédmodell nem: `<felhasználói mappa>/models/<név>/` (`config.json`, `model.bin`, `tokenizer.json`, `vocabulary.*`). Letöltés a felületről (`huggingface_hub.snapshot_download`, `<név>.part` mappába, csak hiánytalanul nevezi át – félbemaradt letöltés nem látszik modellnek, és újraindítva folytatódik); kézzel bemásolt mappát is felismer. A modell betöltése mindig `local_files_only`.
- Dekódolás saját kóddal (PyAV → 16 kHz mono float32), mert a faster-whisper 1.2.1 saját dekódolója a PyAV 19-ben már nem létező `metadata_errors` kapcsolót adja át. Átírás: `beam_size=5`, `vad_filter=True` (a csend kimarad: kevesebb kitalált szöveg), `condition_on_previous_text=False` (egy félrehallott mondat nem húzza magával a következőket).
- Tárolás: `audio_text` (v17) hangfájlonként (SHA-256) egy átirat: szöveg, szakaszok (`[{start, end, text}]`, ms), modell, kért és észlelt nyelv, hossz, hiba; `audio_text_fts` (unicode61, ékezet nélkül). Az üzenetlisták mellékletei hozzák az átirat szövegét (`transcript`), így az idővonal külön kérés nélkül mutatja. Minden futás `speech.run` audit-bejegyzés.
- Futtatás háttérszálon, saját írókapcsolattal, felvételenként mentve; a megállítás a folyamatban lévő felvételen belül hat (az a következő futásra marad). Videók csak kérésre (`include_video`); 1 KB alatti fájlok kimaradnak.
- Mérés (i7-8700, 6 mag, videókártya nélkül, large-v3-turbo): betöltés ~5 s; felvételenként ~9–15 s, a hossztól alig függően (a kódoló mindig 30 s-os ablakot dolgoz fel), 1–2 s-os felvételnél is; a nyalábszélesség (1 vagy 5) és a 12 szál nem gyorsított.
- API: `GET /speech` (motor, letöltött modellek, letölthető modellek, modellmappa, állapot, futás, letöltés), `POST /speech/run {model, language, include_video, redo}`, `POST /speech/stop`, `POST /speech/download {model}`, `GET /speech/search?q=&person_id=&only_text=`, `GET /speech/text/{sha256}`; `GET /search?in_audio=true` (és a keresés exportja) az `in_images` mintájára.

## 12ae. A kiolvasott szövegek ellenőrzése (OCR, átirat)

- `core/textreview.py`, séma `0018_text_review.sql` (v18): az `image_text` és az `audio_text` új oszlopai `machine_text` (a felismerő szövege, érintetlen), `review_status` (`''` gépi · `checked` · `corrected`), `reviewed_by` (az ügyadatok vizsgálója: „név (szerep)”), `reviewed_at`. A `text` marad az, amit a program mindenhol olvas (FTS-triggerek, keresés, kulcsszólisták, kinyert adatok, jelentés, az idővonal `transcript`-je), javítás után a javított szöveg – így egyik olvasót sem kellett átírni.
- `review(kind, sha, action)`: `check` (gépi szöveg helyes; javított szövegre nem adható), `correct` (a szöveg a vizsgálóé; ha a gépivel egyezik, az `checked`), `revert` (vissza a gépire, nem ellenőrzött). Minden lépés a `text_review` táblába (előtte / utána / gépi szöveg, ki, mikor; nem változik, nem törlődik) és `text.review` audit-bejegyzésbe kerül.
- Új gépi olvasás (`ocr.store`, `speech.store`, közös `REVIEW_KEEP`): a `machine_text` cserélődik; javításnál a `text` marad; a `checked` jelzés csak változatlan gépi szövegnél marad (az UPDATE minden kifejezése a régi sort látja).
- Jelentés (`report._read_text_html`): a hangüzenet átirata mindig, a kép szövege találatnál vagy ellenőrzés után, az állapottal („gépi …, nem ellenőrzött – a fájl a mérvadó” / „a fájllal összevetve, helyes (név, idő)” / „a vizsgáló javította (név, idő)” + a gépi szöveg). Export: „Hol található” = forrás + állapot. „Hol tart a vizsgálat”: az Értékelésnél a megjelölt üzenetek ellenőrizetlen gépi szöveggel (`unchecked_in_marked`).
- Munkalista (`textreview.worklist`, `GET /read-text/worklist?scope=marked|keyword|all&keyword_list_id=&term=`, felület: `features/Worklist.tsx`, menü „☑ Szövegek ellenőrzése”): a kör üzeneteinek kiolvasott szövegei (hiba nélküli, nem üres gépi szöveg), fájlonként egyszer, az első előfordulás üzenetével, időrendben; állapottal és darabszámokkal. A kulcsszavas kör a találati üzenetek minden mellékletét hozza (a kulcsszó a szövegben vagy a mellékletben lehet). A felület egyenként mutatja (üzenet a `GET /messages/{id}`-ból, szöveg a `/speech/text` / `/ocr/text`-ből), billentyűkkel: Enter helyes, E javítás, → kihagyás, ← vissza, szóköz lejátszás; a döntött elem kikerül a sorból.
- API: `POST /read-text/{image|audio}/{sha256}/review {action, text}`, `GET /read-text/{kind}/{sha256}/history`; `/ocr/search` és `/speech/search` `review=unchecked|checked|corrected|reviewed` szűrővel és `review_status` mezővel; `GET /ocr`, `GET /speech` `review` darabszámai; `GET /ocr/text`, `GET /speech/text` a gépi szöveggel és az ellenőrzés adataival. Felület: `features/TextReview.tsx` (`ReviewPanel`, `ReviewBadge`, `ReviewFilter`).

## 12e. Csatolmányok megtekintése és a „Média” nézet

- **Fajta** (`core/media.py`): kép / videó / hang / dokumentum / hiányzó. Az eltárolt MIME-típus bizonyíték, nem változik; a megjelenítéshez egy tisztított típus készül (pl. `audio/vnd.dlna.adts` → `audio/aac`, üres típusnál a fájlnévből). Képnek csak az számít, amit a böngésző meg tud jeleníteni (HEIC, TIFF, SVG: dokumentum, letölthető).
- **Buborék és részletpanel:** képből bélyegkép, videóból állókép az első képkockából ▶ jellel, hang beépített lejátszóval (`preload="none"`: lejátszásig nem töltődik).
- **Nagy nézet:** kép (kattintásra nagyítás), videó, hang, PDF; több fájl között ← → billentyűvel vagy a nyilakkal lehet lapozni; mindig van „Letöltés”. Ha a böngésző nem tudja lejátszani (sérült vagy ismeretlen kódolás), ezt kiírja.
- **„Média” nézet** a személy szűrősávjában: a személy összes fájlja ugyanazokkal a csatorna- és irányszűrőkkel, mint az idővonal. Fülek darabszámmal (Képek és videók, Képek, Videók, Hangok, Dokumentumok, Hiányzó fájlok). Képek/videók havonta csoportosított rácsban (a küldött fájl alján kiemelő csík, a sarokban a csatorna), a többi listában (név, méret, küldő, irány, idő, csatorna). A videó-állókép csak akkor töltődik, ha a csempe a képernyő közelébe ér. A nagy nézetben „Ugrás az üzenethez”: az idővonal az üzenetnél nyílik meg, és a részletpanel mutatja.
- **API:** `GET /media?person_id&platform&direction&kind&before&limit` → `{items, next_before, counts}`; a csatolmányok `kind` mezőt kapnak.
- A böngésző a fájlokat nem gyorsítótárazza (`no-store`): a bizonyíték másolata nem marad a WebView2 gyorsítótárában.

## 12f. Importálás a felületről

- **Kiválasztás:** az asztali ablakban a Windows saját fájl- és mappaválasztója (`POST /pick`, `app.WindowPicker`, pywebview `create_file_dialog`); böngészőből a beépített, csak olvasó tallózó (`GET /browse`). Az útvonal be is írható.
- **Előnézet** (`POST /imports/inspect`, semmit nem ír, nem hash-el): melyik importáló ismeri fel, hány fájl, mekkora; titkosított mentésnél jelszómező; ha ugyanez az útvonal már forrás, figyelmeztet (a tényleges döntés a SHA-256-on múlik). Az indítás gomb csak felismert mentésnél aktív.
- **Biztonsági mentés importálás előtt** (alapból bekapcsolva, `core/backup.py`): az adatbázis konzisztens másolata (SQLite backup API, `integrity_check`) és az `audit.log` az ügy mappája mellé, `<ügy>.mentes-<idő>-import-elott` néven; mindkettő SHA-256-ja `backup.create` bejegyzésként az audit-naplóba kerül. A blobokat nem másolja (tartalom-címzettek, import csak hozzáad). Már betöltött forrásnál (azonos hash) nem készül mentés, mert nem íródik semmi; a forrás hash-e egyszer számolódik.
- **Előrehaladás:** az `ingest()` `progress` visszahívása szakaszt (ujjlenyomat / mentés / beolvasás / tárolás / befejezés) és beszélgetésenkénti számlálókat ad; a felület másodpercenként frissít (sáv, „83 / 287 beszélgetés · 2554 új üzenet · most: …”).- **Eredmény:** számok (új / már meglévő üzenet, fájlok, hiányzók, reakciók, névjegyek), a mentés helye, és az import személyei üzenetszám szerint, kattintásra az idővonaluk nyílik.

## 12ao. Forrás új helye

`sources.relocate_source`, `POST /sources/{id}/relocate` (felület: Források → *Új hely…*, a rendszer fájlválasztójával vagy a beépített tallózóval). Egyetlen fájlnál a teljes SHA-256-nak kell egyeznie a rögzítettel; mappánál minden fájlnak, amelyből üzenet jött, a provenance-ben rögzített ujjlenyomattal. Több fájlból importált forrásnál (`"; "`-vel összefűzött útvonal) nem adható meg egyben. Csak a `source.path` változik; audit: `source.relocate` a régi és az új hellyel.

A forrás útvonala abszolút (`Evidence.label`: `Path.absolute()`); a korábbi, relatív útvonallal rögzített források indításkor egyszer abszolúttá válnak (`sources.absolutize_paths`, a munkakönyvtárhoz – ahonnan a program most is olvassa őket –, csak ha minden fájl megvan; audit: `source.paths` a régi és az új útvonalakkal).

A csoporttagok pótlása (`POST /groups/members/backfill`) a több fájlból importált forrást (`roots_of`) is kezeli; korábban az összefűzött útvonalat egyetlen fájlként kereste, és tévesen „hiányzó”-nak jelezte.

## 12an. Forrás eltávolítása az ügyből

`core/source_removal.py`, `GET /sources/{id}/removal` (előnézet), `POST /sources/{id}/remove` (`reason` legalább 5 karakter, `confirm` = a forrás száma; előtte `backup_case`), felület: Források → *Eltávolítás…*.

- Egy tranzakcióban: a forrás üzenetei (a kaszkádok és triggerek viszik a mellékleteket, reakciókat, levélfejléceket, jelöléseket, az üzenetekhez írt jegyzeteket és hivatkozásokat, a keresési indexet), a kronológia- és jelentésterv-hivatkozások ezekre az üzenetekre, a hívásai, a provenance-sorai, a beszélgetései (ha más forrás üzenetét is tartalmazza, a beszélgetés marad és átkerül ahhoz a forráshoz), a fiókjai (amelyet más forrás üzenete vagy reakciója is használ, marad és átkerül), a névjegyzéke és a tulajdonos-jelzései, a csak e fájlokhoz tartozó gépi szövegek és ellenőrzési előzményeik, végül a csak belőle ismert személyek (akiknek nincs üzenetük, fiókjuk, azonosítójuk, jegyzetük, kronológia- vagy jelentéstervi szerepük, és nem céljuk összevonásnak).
- A fájltár (blobs) érintetlen: a mentés az adatbázist és az audit-naplót tartalmazza, nem a fájlokat, így a mentésből teljes a visszaállítás; hivatkozás nélküli fájl sehol nem jelenik meg.
- Audit: `source.remove` az okkal és a darabszámokkal, az eltávolított személyek nevével.

## 12am. Gyorsítótárak és előmelegítés

- A lassabb, csak olvasó számítások eredményét a szerver megtartja, amíg a bemenetük nem változik: kinyert adatok (`_entities`), szógyakoriság (`_terms_total`), terjedő kifejezések, visszavonások (`_unsent`), képmetaadatok (`_images`), a változások beállításonként (`changes_cache`, legfeljebb 20 beállítás), és az Áttekintés (`overview_cache`: kulcsa az audit-napló mérete és módosítási ideje – az ügy minden változása auditbejegyzés –, valamint az üzenetek és a gépi szövegek száma, mert egy futó OCR/átírás eredményei a záró bejegyzés előtt érkeznek).
- **Előmelegítés:** a program indulásakor (`create_app(..., warm=True)`, csak a valódi indításnál, a teszteknél nem) egy háttérszál egy olvasó kapcsolattal sorban kiszámolja ezeket (és az OCR / átírás áttekintését); hiba esetén csak az első megnyitás lassabb.

## 13. Forenzikus tároló-formátumok (Oxygen, Cellebrite)

Egy forenzikus mentés két rétegből áll: a **tároló** (hogyan csomagolja a fájlrendszert) és az **alkalmazás-adatok** (a benne lévő WhatsApp/Viber/Telegram… adatbázisok). A tároló-réteg az `Evidence` mögött él (`importers/containers.py`): kifelé ugyanúgy fájllistát ad, mint egy mappa vagy ZIP, így az importálók nem tudnak a tárolóról.

**Oxygen Forensic Detective („BITAF”, célzott PC-mentés)**:

- Egy halmaz: `<név>.z01` (a 4 bájtos `PK\x07\x08` jelzővel kezdődő adatszegmens), `<név>.odb` (**az utolsó szegmens**: a központi könyvtár és a záró rekord, 1. lemezszámmal), `<név>.odr` (CSV: a mentett fájlok listája útvonallal, mérettel, időbélyegekkel, törölt-jelzővel), `<név>.odblist` (SQLite-index), `<név>.ocpk` (csomag-leíró).
- A `.z01` + `.odb` egy **felosztott ZIP**, a tagjai **AES-256-tal titkosítottak** (ZIP 99-es módszer): a mentéskor megadott jelszó kell. Az olvasó a szegmenseket egymás után illesztve nyitja meg, és a fejléc-eltolásokat lemezenként újraszámolja (Python `zipfile` egyetlen lemezt feltételez).
- Tartalom: a fájlrendszer-részlet (`fs/C:/Users/…/AppData/Roaming/ViberPC/<szám>/viber.db` + `-wal` + `-shm`, `data.db`, `config.db`, bélyegképek, letöltések), valamint az Oxygen saját feldolgozott adatai (`data/*/main.db3`, `info.json`, `task.yaml`).
- Jelszó: `--password`, a `THREADLINE_PASSWORD` környezeti változó (ez ajánlott: az argumentum a shell-előzményekbe kerül), vagy interaktív kérés. Hibás jelszó külön hibaüzenetet ad.
- Egynél több adatszegmens (`.z02`…) egyelőre **szándékosan elutasított**, mert csak a kétszegmenses elrendezés ellenőrzött.

**Cellebrite (UFDR, UFED)** – *még nincs*: valódi minta nélkül a formátumot nem találgatom. Mintával (akár egy saját, kitalált adatokkal készült mentés) ugyanez a tároló-réteg bővül, az alkalmazás-adatbázisok importálói pedig ugyanazok maradnak.

**Alkalmazás-adatok a tárolókban** – következő lépés: a Viber Desktop `viber.db` (jelszó kell), majd az Android `msgstore.db` (WhatsApp), iOS `ChatStorage.sqlite`, Telegram, Signal. Fontos: a `-wal` fájlt a csatolt adatbázis mellett kell nyitni (a friss üzenetek jelentős része ott lehet); az olvasás egy ideiglenes másolaton történik, az eredeti érintetlen marad.

## 14. Következő lépések

1. Viber Desktop `viber.db` importáló (titkosított adatbázis); Cellebrite UFDR/UFED tároló (minta kell); (Reakciók, az e-mail „eredeti formázás” nézete, a levél-szálnézet és a statisztika: kész.)
2. Viber-névjegyek (valódi minta kell), Outlook CSV névjegyek.
3. (Csatolmány-előnézet, „Média” nézet, importálás a felületről, hasonló nevek a javaslatokban, statisztika a jelentésben, jegyzetkeresés és -címkék, webcímek a jegyzetekben, megjelölt üzenetek és válogatás-jelentés, közös idővonal, kulcsszólisták, azonos fájlok, hívások: kész.)
4. (Asztali ablak, betűkészletek: kész.)
5. Viber, MSG, `viber.db`: valódi mintafájl kell.
