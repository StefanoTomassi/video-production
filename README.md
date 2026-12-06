# video-production

Pipeline di post-produzione per il video dimostrativo di HIVE
(Holistic Injury Visualization Environment). Monta uno screencast diviso in
scene con cartelli di apertura e chiusura, sovrimpressioni testuali in inglese,
transizioni, traccia musicale e doppia esportazione (1080p e web 720p).

## Requisiti

- Python 3.10 o successivo
- Pillow: `pip install -r requirements.txt`
- ffmpeg (include ffprobe). Su Windows:

  ```
  winget install --id=Gyan.FFmpeg -e
  ```

  Chiudere e riaprire il terminale, quindi verificare con `ffmpeg -version`.

## Flusso di lavoro

1. Registrare gli screencast con OBS Studio (1080p, 30 fps, senza audio) e
   salvarli in `raw/` con i nomi definiti in `config.json`
   (`scene2_crash_replay.mp4`, `scene3_data_extraction.mp4`,
   `scene4_restraint_systems.mp4`, `scene5_doe_exploration.mp4`).
2. Scaricare la traccia musicale scelta e salvarla come `assets/music.mp3`
   (facoltativa: senza il video resta muto, con avviso).
3. Generare cartelli e miniatura:

   ```
   python make_assets.py
   ```

4. Montare:

   ```
   python postprod.py
   ```

5. Ritrovare in `output/`:
   - `HIVE_demo_1080p.mp4`: video principale;
   - `HIVE_demo_720p_web.mp4`: versione web a bitrate contenuto, per il
     caricamento nell'editor del README di GitHub.

## Configurazione (config.json)

Tutti i testi, i tempi e i parametri risiedono in `config.json`; nessuna
modifica al codice e' necessaria.

- `scenes[].file`: percorso della clip grezza in `raw/`.
- `scenes[].take`: ritaglio della clip (`start`, `end` secondi; `null` per usare
  la clip intera). I tempi delle sovrimpressioni sono relativi all'inizio
  della scena dopo il ritaglio.
- `scenes[].overlays[]`: testo in inglese, `start` e `end` della sovrimpressione.
- `cards.title` / `cards.outro`: testi e durata dei cartelli.
- `transition.duration`: durata delle transizioni; `0` produce tagli netti.
- `music`: `enabled`, `file`, `volume`, `fade_in`, `fade_out`.
- `web`: bitrate della versione 720p.

## Verifica senza ffmpeg

La logica della pipeline e' testabile senza file video reali tramite ffmpeg
simulato:

```
python tests/test_mock.py
```

Il test verifica comandi di elaborazione delle scene, valori di ritaglio,
offset delle transizioni, durata totale, gestione dell'audio assente e
fallback ai tagli netti.

## Utilita'

- `python postprod.py --dry-run`: stampa i comandi ffmpeg senza eseguirli.
- `python postprod.py --keep-work`: conserva in `work/` le clip intermedie.

## Pubblicazione (riepilogo)

- YouTube: caricare `HIVE_demo_1080p.mp4` con miniatura `assets/thumbnail.png`.
- README di GitHub: trascinare `HIVE_demo_720p_web.mp4` nell'editor web del
  README per ottenere l'URL `user-attachments` da lasciare su una riga
  dedicata (il video incorporato non funziona con un MP4 committato e
  referenziato come immagine); aggiungere una miniatura cliccabile che punti
  al video YouTube.
