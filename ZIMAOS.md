# filament_to_bambuddy auf ZimaOS installieren

Ohne SSH, ohne `git` und ohne Bauen: ZimaOS lädt das fertige Image, die Einstellungen stehen im YAML. Alles Weitere zur App steht in der
[Anleitung](ANLEITUNG.md).

**Läuft die App schon per SSH?** Dann zuerst [umziehen](#von-der-ssh-installation-umziehen), sonst ist Port 8088 belegt.

## Installieren

1. In BamBuddy unter **Settings → API Keys** einen Schlüssel mit **Manage Inventory** und **Read Status** anlegen. Für die Nachricht, wenn
   Filament knapp wird, auch mit **Benachrichtigungen senden**.
2. In ZimaOS oben rechts auf **+** → **Install a customized app** → **Import** → **Docker Compose**.
3. Das YAML einfügen und die zwei Zeilen mit `ÄNDERN` anpassen.
4. **Submit**, dann **Install**.

Die Namen der Knöpfe können je nach ZimaOS-Version etwas anders sein.

```yaml
name: filament-to-bambuddy
services:
  filament-to-bambuddy:
    image: ghcr.io/areyouthereandi2/filament_to_bambuddy:latest
    container_name: filament-to-bambuddy
    restart: unless-stopped
    ports:
      - target: 8088
        published: "8088"
        protocol: tcp
    environment:
      BAMBUDDY_URL: "http://192.168.1.50:8000"   # ÄNDERN: IP-Adresse von BamBuddy
      BAMBUDDY_API_KEY: "bb_xxxxxxxx"            # ÄNDERN: Schlüssel aus BamBuddy
      SPOOLMAN_URL: ""
      INVENTORY_MODE: "auto"
      AUTH_MODE: "off"
      PRINT_BRIDGE_URL: ""
      PRINT_BRIDGE_KEY: ""
      DEFAULT_LABEL_WEIGHT: "1000"
    volumes:
      - type: bind
        source: /DATA/AppData/filament-to-bambuddy/data
        target: /data
        bind:
          create_host_path: true
x-casaos:
  id: io.github.areyouthereandi2.filament-to-bambuddy
  main: filament-to-bambuddy
  index: /
  port_map: "8088"
  scheme: http
  icon: https://raw.githubusercontent.com/AreYouThereAndi2/filament_to_bambuddy/main/static/icons/icon-512.png
  title:
    en_us: Filament to BamBuddy
  tagline:
    en_us: Spulen per Barcode in BamBuddy anlegen
  category: Utilities
  architectures:
    - amd64
    - arm64
```

Danach öffnet die Kachel `http://<IP von ZimaOS>:8088`. Unter **Mehr → Verbindung** steht 🟢, wenn Adresse und Schlüssel stimmen. Beim
ersten Start lädt die App ihre Filament-Datenbanken, das dauert etwas.

## Einstellungen

Zum Ändern die Einstellungen der App in ZimaOS öffnen, den Wert ändern und speichern.

| Feld | Bedeutung |
|---|---|
| `BAMBUDDY_URL` | Adresse von BamBuddy mit Port. **Nicht `localhost`**, auch wenn BamBuddy auf demselben Gerät läuft: Im Container ist das die App selbst. |
| `BAMBUDDY_API_KEY` | Schlüssel aus BamBuddy. Er steht im Klartext in ZimaOS, also keine Screenshots davon weitergeben. |
| `SPOOLMAN_URL` | nur mit Spoolman, zum Beispiel `http://192.168.1.50:7912` |
| `INVENTORY_MODE` | `auto` fragt BamBuddy, sonst `spoolman` oder `local` |
| `AUTH_MODE` | `off` ohne Anmeldung, `bambuddy` mit deinen BamBuddy-Benutzern, siehe [Anmeldung über BamBuddy](ANLEITUNG.md#anmeldung-über-bambuddy) |
| `PRINT_BRIDGE_URL` | Druckbrücke, am besten mit IP-Adresse. Namen mit `.local` findet ein Container oft nicht. |
| `PRINT_BRIDGE_KEY` | Schlüssel der Druckbrücke, falls gesetzt |
| `DEFAULT_LABEL_WEIGHT` | Nettogewicht in Gramm, wenn keins bekannt ist |

- **Weitere Felder** stehen in der [README](README.md#configuration-environment-variables). Sie lassen sich genauso ergänzen.
- **Anführungszeichen stehen lassen.** Ohne sie macht YAML aus `off` ein „falsch“.
- **Kein `$` in Werten, keine `${…}` und keine `.env`:** ZimaOS macht daraus ohne Meldung einen leeren Wert.
- **Port 8088 belegt?** Die Zahl bei `published` und bei `port_map` ändern, `target` bleibt 8088. 22, 80, 443 und 7681 gehören ZimaOS. Dann auch die Adresse in der Waage und
  im Reverse Proxy anpassen.

## Aktualisieren

Einen Knopf „Update“ gibt es nur für Apps aus einem Store. Hier geht es so:

1. Den Datenordner sichern, siehe unten.
2. In ZimaOS die **Einstellungen der App** öffnen und ohne Änderung auf **Save** tippen. ZimaOS holt das neue Image und startet die App neu.
3. In der App ganz unten unter **Mehr** steht die Version.

Steht dort noch die alte Version, das Image einmal per SSH holen und dann noch einmal **Save**:

```bash
sudo docker pull ghcr.io/areyouthereandi2/filament_to_bambuddy:latest
```

**Zurück auf eine ältere Version:** In den Einstellungen beim Image `latest` durch die Nummer ersetzen, **ohne `v`**, zum Beispiel `1.5.0`,
und speichern. So bleibt die App auch bei dieser Version. Alle Nummern stehen unter
[Releases](https://github.com/AreYouThereAndi2/filament_to_bambuddy/releases).

## Daten sichern

Alles, was die App sich merkt, liegt in `/DATA/AppData/filament-to-bambuddy/data`: gelernte Barcodes, Rechnungen, Layouts und Einstellungen.
Zum Sichern diesen Ordner mit der Dateien-App von ZimaOS an einen anderen Ort kopieren.

**Beim Deinstallieren kann ZimaOS den ganzen Ordner löschen.** Deshalb vorher sichern, und die Sicherung nicht unter
`/DATA/AppData/filament-to-bambuddy` ablegen.

## Von der SSH-Installation umziehen

Einmal per SSH oder im Terminal von ZimaOS, **vor** dem Installieren. Die Befehle halten die alte App an, kopieren ihre Daten und geben den
Namen und den Port frei:

```bash
sudo docker stop filament_to_bambuddy
sudo mkdir -p /DATA/AppData/filament-to-bambuddy/data
sudo docker cp filament_to_bambuddy:/data/. /DATA/AppData/filament-to-bambuddy/data/
sudo ls /DATA/AppData/filament-to-bambuddy/data
```

Zeigt der letzte Befehl Dateien wie `barcode_cache.json`, die alten Einstellungen ansehen und ins YAML übernehmen. Die Datei liegt im Ordner
der alten Installation:

```bash
sudo cat /DATA/AppData/filament_to_bambuddy/.env
```

Dann wie oben installieren. Läuft die neue App und sind die Daten da, den alten Container entfernen:

```bash
sudo docker rm filament_to_bambuddy
```

Sein Daten-Volume bleibt dabei als Sicherung liegen. Waage, Reverse Proxy und Handy brauchen keine Änderung, solange der Port 8088 bleibt.

## Wenn etwas nicht geht

| Problem | Lösung |
|---|---|
| Installation bricht ab, „port is already allocated“ | Die alte App läuft noch, siehe [umziehen](#von-der-ssh-installation-umziehen), oder einen anderen Port nehmen. |
| 🔴 bei **Verbindung** | `BAMBUDDY_URL` mit IP-Adresse statt `localhost`, Schlüssel prüfen. |
| Kamera oder NFC geht am Handy nicht | Dafür braucht die Seite HTTPS, siehe [Anleitung](ANLEITUNG.md#https-für-kamera-nfc-und-app-installation). |
| Die App startet nicht, und es kommt keine Meldung | Per SSH `sudo docker pull ghcr.io/areyouthereandi2/filament_to_bambuddy:latest`, das zeigt Fehler beim Laden. Danach `sudo docker logs filament-to-bambuddy`. |
| Eine Einstellung kommt nicht an | Die Datei unter `/var/lib/casaos/apps/filament-to-bambuddy/docker-compose.yml` ansehen: Ein leerer Wert deutet auf ein `$` hin. |
| Bild oder Name der Kachel fehlt | Der Block `x-casaos` wurde nicht mit eingefügt. |

## Was geprüft ist

- **Mit Docker geprüft:** Das YAML startet die App, die Einstellungen kommen an, Daten überleben Neustart und Aktualisieren, und der Umzug
  von der SSH-Installation nimmt die Daten mit.
- **Nur nachgelesen:** wie ZimaOS die Datei einliest, was **Save** macht und wo die Datei danach liegt.
- **Auf einem echten ZimaOS** noch nicht gelaufen. Weicht dein Gerät ab, gilt das Gerät.
