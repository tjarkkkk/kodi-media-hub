# Media Hub für Kodi (20/21 Nexus & Omega)

**Media Hub** (`script.media.hub`) ist ein moderner, dunkler 1080p-Streaming-Hub für Kodi 20/21 — optimiert für **Xbox Series S/X Controller-Navigation** — inklusive selbst-hostendem GitHub-Pages-Repository (`repository.media.hub`).

## Funktionsumfang

- **Dimension 1 – Öffentlich-Rechtliche Mediatheken (komplett autark):**
  Direkte Anbindung der freien MediathekViewWeb-API für über 20 Sender (`Das Erste/ARD`, `ZDF`, `ZDFneo`, `ZDFinfo`, `ONE`, `tagesschau24`, `ARD-alpha`, `ARTE`, `3sat`, `Phoenix`, `funk`, `KiKA`, `DW`, `NDR`, `WDR`, `BR`, `SWR`, `MDR`, `HR`, `RBB`, `SR`, `ORF`, `SRF`) inkl. automatischer Serien-/Reihen-Gruppierung und Episoden-Overlay.
- **Dimension 2 – Kostenlose Private & FAST-Channels:**
  Fehlertolerante JSON-RPC-Bridge für optional installierte Kodi-Add-ons (`Joyn`, `RTL+`, `Pluto TV`, `Rakuten TV`, `Netzkino`) plus direkte kostenlose API-Fallbacks (Netzkino Free-Cinema & Pluto TV FAST-Streams).
- **Dimension 3 – Live-TV & Sport:**
  Sofort abspielbare, kuratierte legale deutsche Free-TV HLS-Livestreams (ARD, ZDF, ARTE, 3sat, Phoenix, tagesschau24, Regionale, Sportschau/Sportstudio) inkl. M3U-Parser — ganz ohne externe IPTV-Konfiguration.
- **Controller-UI & Performance:**
  1080i-`WindowXML` im Apple-TV+/Netflix-Stil mit dynamischem Hero-Banner, globaler Suche, Schnellfiltern, **Weiterschauen** inkl. Resume-Tracking (`history.json`), 30-Minuten-JSON-Cache und Multi-Threading via `ThreadPoolExecutor`.

---

## GitHub Pages aktivieren & Repository bauen (Zero-Friction-Setup)

### 1. Repository auf GitHub pushen & URL setzen
Ersetze `<user>` und `<repo>` durch deinen GitHub-Benutzernamen und Repository-Namen und führe einmalig aus:

```bash
python3 build_repo.py --repo-url https://<user>.github.io/<repo>/
```

Das Skript:
1. trägt deine GitHub-Pages-URL automatisch in `repository.media.hub/addon.xml` ein,
2. packt `script.media.hub` und `repository.media.hub` als saubere `.zip`-Dateien in `/docs`,
3. generiert `docs/addons.xml`, `docs/addons.xml.md5` und `docs/index.html` (im Apache/Nginx-Directory-Listing-Format für Kodis Dateimanager).

Anschließend alles committen und pushen:

```bash
git add .
git commit -m "Build Media Hub Kodi repository"
git push origin main
```

### 2. GitHub Pages im Browser aktivieren
1. Öffne dein GitHub-Repository -> **Settings** -> **Pages**.
2. Wähle unter **Build and deployment** -> **Source**: `Deploy from a branch`.
3. Wähle **Branch**: `main` und **Folder**: `/docs` -> **Save**.
4. Nach ca. 1–2 Minuten ist dein Repository unter `https://<user>.github.io/<repo>/` erreichbar.

---

## Installation in Kodi (z. B. Xbox Series S/X)

1. In Kodi unter **Einstellungen -> System -> Add-ons** die Option **Unbekannte Quellen** aktivieren.
2. **Einstellungen -> Dateimanager -> Quelle hinzufügen** öffnen:
   - URL: `https://<user>.github.io/<repo>/`
   - Name: `Media Hub`
3. **Add-ons -> Aus ZIP-Datei installieren -> Media Hub** wählen und `repository.media.hub-1.0.0.zip` installieren.
4. **Add-ons -> Aus Repository installieren -> Media Hub Repository -> Video-Add-ons (oder Programm-Add-ons) -> Media Hub** installieren.
   *(Alle Python-Abhängigkeiten wie `script.module.requests`, `urllib3`, `certifi`, `idna`, `chardet` und `inputstream.adaptive` zieht Kodi automatisch aus dem offiziellen Kodi-Repository nach.)*
5. **Media Hub** starten — fertig!

## Projektstruktur

```text
.
├── build_repo.py
├── README.md
├── docs/                                # Generiertes GitHub-Pages-Repository
├── repository.media.hub/
│   ├── addon.xml
│   └── resources/{icon.png, fanart.png}
└── script.media.hub/
    ├── addon.xml
    ├── default.py
    └── resources/
        ├── icon.png
        ├── fanart.png
        ├── lib/
        │   ├── __init__.py
        │   ├── models.py
        │   ├── storage.py
        │   ├── player.py
        │   ├── controller.py
        │   └── adapters/
        │       ├── __init__.py
        │       ├── base.py
        │       ├── mediathekview.py
        │       ├── jsonrpc_bridge.py
        │       └── livetv.py
        └── skins/Default/
            ├── 1080i/{main.xml, detail.xml}
            └── media/*.png
```
