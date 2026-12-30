# Telepítők építése

**Állapot: a Windows-csomag és a Windows-telepítő megépült és ki van próbálva; a macOS / Linux csomag még nincs.** A program addig is a `Threadline.cmd`-vel, forrásból fut, ezt a csomagolás nem érinti.

## Kipróbálva (Windows 11, 2026. 11. 29.)

PyInstaller 6.22.3 (pyinstaller-hooks-contrib 2026.10), Python 3.13, a `packaging\dist\Threadline\Threadline.exe`, elkülönített
felhasználói mappával (`LOCALAPPDATA`) és próbaügyön (kitalált Messenger-export, Windows-felolvasóval készült hangüzenet, szöveges kép):

| Mi | Eredmény |
|---|---|
| Méret | 269 MB a mappa; ebből a beszédfelismerő ~180 MB (CTranslate2 66, PyAV 65, ONNX Runtime 45 MB) |
| Indítás saját ablakban (pywebview, WebView2) és böngészős módban | működik, a felület betölt |
| Importálás (Messenger zip, kép és hangfájl) | működik |
| Szöveg a képeken: Windows beépített felismerő és Tesseract | mindkettő elérhető; a Windows-felismerő olvasott (a „000”-t „OOO”-nak – valódi felismerési hiba, ezért van az ellenőrzés) |
| Hangüzenetek átirata (faster-whisper, large-v3-turbo, a felhasználói `models` mappából) | működik, hibátlan átirat, ~14 s |
| Ellenőrzés, munkalista, kinyert adatok, kulcsszólisták (a hangban és a képen is) | működik |
| Jelentés beágyazott médiával, PDF (a gépen lévő Edge-dzsel), Excel-export | működik |
| „Hol tart a vizsgálat”, audit-lánc | működik |

A telepítő (Inno Setup 6.7.3, `Threadline-0.1.0-telepito.exe`, 74 MB) csendes telepítéssel ideiglenes mappába:

| Mi | Eredmény |
|---|---|
| Telepítés rendszergazdai jog nélkül (`/CURRENTUSER`) | a program, a Start menü mappa (indító + eltávolító) és az eltávolítási bejegyzés (HKCU) létrejön |
| A telepített program indítása | saját ablakban indul, üres ügyet nyit |
| Eltávolítás (`unins000.exe`) | a program mappája, a Start menü mappa és az eltávolítási bejegyzés eltűnik; az ügy és a beállítások megmaradnak (szándékosan) |

A csomagban talált és javított hiba: a „folyamatban” állapotú kártyák feliratait egy általános `.partial` stílus vastagította
(a forrásból futó programban is így volt) – az állapotosztályok azóta `st-…` / `it-…` előtaggal mennek.

Az építés figyelmeztetései (`pycparser.lextab` / `yacctab`, a `numpy._core` „hiányzó” nevei) ismert, ártalmatlan téves riasztások.

## 0.2.0 (2026. 11. 29. este)

Újraépítve a nap funkcióival (jelentésszerkesztő ábrákkal, környezettel, alcímekkel és előnézettel; két személy összevetése;
jellemző kifejezések és kifejezések időben; szokatlan éjszakai aktivitás, csatornaváltás; forrás eltávolítása, új helye, abszolút
útvonalak; előmelegítés). Csomag: 269 MB, telepítő: `Threadline-0.2.0-telepito.exe`, 75 MB. Kipróbálva elkülönített felhasználói
mappával és kitalált próbaügyön:

| Mi | Eredmény |
|---|---|
| A csomag tartalma | a v20 séma (`0020_report_draft.sql`), az OCR-segéd és az új felület benne |
| Becsomagolt program | indul; hőtérkép a jelentésbe, előnézet, összefoglaló jelentés elkészítése, kifejezések, összevetés működik |
| Telepítés (`/CURRENTUSER`, csendes) | a program, az eltávolító és a „Threadline 0.2.0” bejegyzés létrejön; a telepített program indul, a felület betölt |
| Eltávolítás | a program mappája, a Start menü és a bejegyzés eltűnik; az ügy megmarad (szándékosan) |

## Ami elkészült

| Fájl | Mire való |
|---|---|
| `threadline/paths.py` | A program saját fájljai és a felhasználó adatai rendszerenként; forrásból és becsomagolva is. |
| `packaging/entry.py` | A becsomagolt program belépési pontja. |
| `packaging/threadline.spec` | PyInstaller-leíró: önálló program mappa (Windows, Linux), illetve `.app` (macOS); tesztek nélkül. |
| `packaging/windows/threadline.iss` | Inno Setup: Windows-telepítő, felhasználói telepítés rendszergazdai jog nélkül, Start menü / asztal ikon, eltávolító. |
| `packaging/macos/make-icns.sh` | A macOS-ikon (`.icns`) a meglévő PNG-kből. |
| `packaging/linux/threadline.desktop` | Linux-asztali bejegyzés az AppImage-hez. |
| `requirements-build.txt` | Csak az építéshez: PyInstaller (Linuxon PyGObject). |
| `.github/workflows/build.yml` | GitHub Actions: Windows, macOS (Apple Silicon és Intel), Linux. Csak kézzel indítható. |

## Mi változik a becsomagolt programban

- Saját ablakban indul (a `--window` alapértelmezett).
- Az első indításkor üres ügyet hoz létre a `Dokumentumok/Threadline/ugy.threadline` helyen (a programmappa írásvédett lehet); utána mindig a legutóbbi ügyet nyitja.
- A felhasználói beállítások: Windows `%LOCALAPPDATA%\Threadline`, macOS `~/Library/Application Support/Threadline`, Linux `~/.local/share/Threadline`.
- Az eltávolító az ügyeket és a beállításokat nem törli.
- A hangüzenetek átírásához a beszédfelismerő (faster-whisper, CTranslate2, ONNX Runtime) a csomag része (kb. +170 MB); a modell nem: azt a felhasználó tölti le a programból (vagy másolja a `models` mappába), és ugyanitt, a felhasználói mappában marad.

## Építés kézzel (Windows)

```powershell
cd ui; npm ci; npm run build; cd ..
.venv\Scripts\pip install -r requirements-build.txt
.venv\Scripts\pyinstaller packaging\threadline.spec --noconfirm --distpath packaging\dist --workpath packaging\build
iscc /DAppVersion=0.2.0 packaging\windows\threadline.iss     # Inno Setup 6 (winget install JRSoftware.InnoSetup)
```

Eredmény: `packaging\dist\Threadline\Threadline.exe` (telepítés nélkül is futtatható) és `packaging\dist\Threadline-0.2.0-telepito.exe`.

## Építés a GitHubon (mindhárom rendszer)

Actions → **Telepítők építése** → Run workflow → verziószám. A kész telepítők a futás „Artifacts” részében:
`.exe` (Windows), `.dmg` (macOS, Apple Silicon és Intel), `.AppImage` (Linux).

## Nyitott kérdések, teendők a végleges telepítő előtt

1. **Kipróbálás:** a Windows-csomag és -telepítő helyben megvolt (fent); a macOS- és a Linux-csomag valódi gépen még hátra van, és a telepítő egy másik (tiszta) Windows-gépen is.
2. **Linux:** a pywebview GTK-ablaka a rendszer WebKit2GTK-ját használja (a legtöbb asztali disztribúción megvan). Ha nincs, a Qt-változat (`pywebview[qt]`) önállóbb, de jóval nagyobb.
3. **Kódaláírás:** aláírás nélkül a Windows SmartScreen „ismeretlen kiadó” figyelmeztetést ad, a macOS Gatekeeper pedig csak jobb gomb → Megnyitás után indítja. Aláíráshoz Windows-tanúsítvány, illetve Apple Developer fiók és hitelesítés (notarization) kell.
4. **Licenc:** a program licence Apache-2.0 (`LICENSE`); a telepítő tartalmazza, a harmadik féltől származó licencekkel együtt (`THIRD-PARTY-NOTICES.md`; GPL-es összetevők miatt a forrásukat a kiadáshoz mellékelni kell).
5. **Verziószám:** most mindenhol 0.2.0 (`ui/package.json`, `threadline.iss`, `threadline.spec`, a GitHub-munkafolyamat alapértéke).
6. **Beszédfelismerő a csomagban:** a spec begyűjti a CTranslate2 és az ONNX Runtime natív könyvtárait és a faster-whisper VAD-modelljét; Windowson kipróbálva működik, macOS-en és Linuxon még ki kell próbálni.
