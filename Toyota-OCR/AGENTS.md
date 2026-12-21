# Toyota OCR · instrucțiuni pentru lucru în proiect

Acesta este modulul Toyota al aplicației personale de dispecerat pentru tura de noapte. Lucrează în română pentru instrucțiuni și interfață. Păstrează cuvintele originale de pe documente, inclusiv cele în rusă.

## Punctul de plecare

- Citește `START-CODEX.md` pentru taskul cerut, `Toyota-OCR-Specificatii.md` pentru regulile operaționale și `contract/openapi.json` pentru interfața HTTP.
- Pilotul Python 0.4 și clientul TypeScript există. Păstrează fișierele din `web/src/api`. Completează aplicația în `web` folosind React și TypeScript. Nu genera un proiect nou peste fișierele existente.
- Backendul Demo rulează pe `127.0.0.1:8765`. Pentru interfață folosește portul 5173 și proxy pentru `/api` cu `changeOrigin: true`. Exemplul PDF acceptat se află în `examples/Toyota-DEMO.pdf`.
- T02–T04 folosesc numai fluxul simulat. Nu este necesară o cheie API. Nu porni `openai-test` sau integrări externe ca parte a verificărilor. Păstrează PDF-urile reale, cheile, rezultatele OCR și registrele SQLite în afara codului și a pachetelor de distribuție.

## Reguli de lucru

- În acest proiect numim documentul de transport „order”, la plural „ordere”. Păstrează separat fiecare order, chiar dacă se repetă camionul sau linia. O pagină poate avea mai multe ordere. Un order poate acoperi mai multe pagini.
- Afișează interpretarea furnizată de `operations`. GEF 1 este actuală, GEF 2 este următoarea. GEF simplu și CEV identifică remorca turei. Păstrează zerourile de la început.
- Instrucțiunile din colț au prioritate. Check fără oră rămâne fără oră. „До” indică un termen-limită. Nu transforma o oră anulată într-o plecare sau într-un reminder.
- Editează numai `draft` și folosește revizia întoarsă de server. `extraction` rămâne dovada inițială. Nu confirma ordere în locul operatorului.
- Folosește `python check_start.py` pentru testele inițiale. Când modifici contractul, actualizează modelele și `export.py`, apoi rulează `python export.py` și `python generate_types.py`. Verifică diferențele. Fișierul `web/src/api/contract.ts` este generat.
- La sfârșitul taskului raportează fișierele modificate, ce ai verificat, ce a rămas netestat și pașii de pornire. Pentru o interfață testează și în browser, inclusiv comportamentul la erori.
