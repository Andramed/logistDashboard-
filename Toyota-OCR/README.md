# Transport Control Center · Ordere Toyota (T02–T07)

Pentru utilizare pe Windows, urmează [primul order cu OpenAI](../README.md). Pentru cod și teste, vezi [stadiul proiectului](START-CODEX.md) și [specificațiile Toyota](Toyota-OCR-Specificatii.md).

## Recunoaștere OpenAI în aplicație (T07)

- `PORNESTE-OPENAI.bat` pornește `start_openai.py`. Acesta servește interfața compilată și API-ul numai la `127.0.0.1:8765`. Deschide ruta `/toyota/import` din linkul nou la fiecare pornire. Sesiunea aleatorie ajunge în `sessionStorage`, apoi cererile locale folosesc antetul `X-Toyota-Session`. Cheia OpenAI rămâne pe server. Nu distribui linkul. Acesta este un serviciu pentru un singur operator pe un calculator privat.
- Aplicația citește `OPENAI_API_KEY` și opțional `OPENAI_PROJECT_ID` din mediu sau din `Toyota-OCR/.env`. O pereche separată `OPENAI_PRIVATE_API_KEY` și `OPENAI_PRIVATE_PROJECT_ID` are prioritate. Nu combina proiectul privat cu proiectul de test care permite partajare. Dacă ai setat doar ID-ul privat, completează cheia privată. Variabilele OpenAI sunt eliminate înainte de lansarea proceselor auxiliare.
- `GET /settings` anunță modul privat, modelul implicit, lista verificată în sesiune, limita de pagini și existența configurării. `POST /openai/check` solicită explicit `GET /v1/models` fără document sau generare. `routing.PRIVATE_MODELS` filtrează lista folosind identificatorii generali din [SDK-ul OpenAI](https://github.com/openai/openai-python/blob/main/src/openai/types/shared/chat_model.py). Accesul la generare cu formatul necesar se poate verifica numai la o cerere reală. Niciun apel OpenAI nu este inițiat la pornire, încărcarea PDF-ului, selectarea paginilor sau reîncărcarea filei.
- `POST /imports?mode=private` salvează un PDF autorizat local. `GET /imports/{id}/plan` întoarce paginile disponibile și acceptă opțional parametrul `model` în privat. `GET /imports/{id}/preview/{page}` returnează un JPEG creat de `pdf_worker.py` într-un proces izolat. Pentru fiecare cerere, utilizatorul alege 1–3 pagini în ordinea fizică, verifică imaginile și aprobă explicit costul posibil. Sunt transmise imaginile integrale, fără atașamente, metadate PDF sau text ascuns.
- `POST /imports/{id}/recognize` cere revizia curentă, `approve_external=true`, `pages` și modelul ales în privat. Clienții fără câmpul `model` solicită versiunea fixată GPT-5.4. `openai_orders.py` folosește GPT-5.4 sau o variantă GPT-6 verificată, cu detaliu ridicat, instrucțiunile Toyota și schema strictă a modelului `Extraction`. Verifică bugetul, numără tokenii prin `POST /v1/responses/input_tokens`, rezervă local, apoi generează prin `POST /v1/responses` cu `store=false`. Ambele cereri conțin imagini. Nu se face o a doua generare automată. Verifică [politica de date](https://developers.openai.com/api/docs/guides/your-data/) și setările propriului proiect.
- `Job.openai_batches` înregistrează paginile, modelul, amprenta instrucțiunilor, consumul disponibil și codul de eroare pentru fiecare încercare. Paginile indicate de model sunt validate și convertite în pozițiile din PDF. Orderele noi se adaugă după cele existente. Salvarea modifică numai `draft`. Paginile deja analizate cu succes și cele atribuite manual sunt excluse din plan. O întrerupere nu duce la retrimitere. Păstrează corecțiile și verifică [Usage](https://platform.openai.com/usage) înainte de o nouă aprobare.
- GPT-5.4 și GPT-6 împart plafonul local Avansat. Tarifele depind de model. Fiecare rezervare folosește identificatorul ales. Când modelele diferă, `Job.usage.model` este nul și identificatorii se citesc per lot.
- Bugetul lansatorului și importurile se află în `Toyota-OCR/data`. La o migrare, oprește aplicația înainte să copiezi întregul director într-o destinație goală. O copie nouă fără acest director nu cunoaște consumul sau importurile anterioare. Nu expune serviciul în rețea.

### Liniile DKV5 și DKV1

În modul OpenAI, paginile alese ajung integral la model, fără OCR local preliminar. Pentru fiecare order, modelul identifică linia completă, apoi statutul scris de mână în antet. `toyota_rules.py` stabilește sarcina și sursa orei. La Zagruzka se folosește prima încărcare în ordinea traseului, cu ora scrisă cu pixul lângă ea. La Dostavka destinația de livrare este TMMF și ora se citește din antet, de regulă sus în stânga. Schimbul de șofer poate apărea în remarci.

Rezultatul se citește din `operations`. O propunere fără oră se verifică pe pagina originală. Recalcularea unei ciorne vechi la redeschidere folosește datele locale deja extrase. Orderele confirmate rămân neschimbate. Vezi [pașii de verificare](../README.md#cum-verifici-liniile-dkv5-și-dkv1) și `test_dkv.py` pentru exemple fictive.

## Dezvoltare și pornire manuală

La o instalare din surse poți folosi Git, Python 3.12 și Node.js 24. Pentru o copie publicată, clonează ramura care include această versiune. Într-o copie curată, actualizările deja publicate se preiau cu `git pull --ff-only`. Modificările dintr-o altă copie locală sau Cloud trebuie transferate separat.

Din `Toyota-OCR`, pregătește mediul așa cum este arătat mai jos. Pentru OpenAI, în loc să pornești `local_server.py` și Vite, rulează `.\.venv\Scripts\python.exe -B start_openai.py` sau folosește lansatorul privat. Prima compilare din surse folosește Node.js. Arhiva cu interfața precompilată nu necesită Node.js pentru pornirea privată.

### Server fără OpenAI și Vite

În PowerShell, din Toyota-OCR, folosește comenzile următoare.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix web ci
.\.venv\Scripts\python.exe -B check_start.py
$env:TOYOTA_OCR_DATA = "$PWD\data"
.\.venv\Scripts\python.exe -B local_server.py
```

În Linux folosește `python -m venv .venv`, înlocuiește executabilul Python cu `.venv/bin/python` și setează `export TOYOTA_OCR_DATA="$PWD/data"` înainte de pornire.

În al doilea terminal, pornește clientul web din același director.

```sh
cd web
npm run dev
```

Deschide http://127.0.0.1:5173/toyota/import și apasă „Folosește PDF-ul de test” sau trage examples/Toyota-DEMO.pdf în pagină. Verifică planul și apasă „Începe recunoașterea”. Rezultatul simulat conține două ordere pe o pagină. Nu se apelează servicii AI. Panoul de buget se deschide din săgeata de lângă „Buget zilnic”.

Serviciul local salvează în SQLite. După repornire, selectează din nou PDF-ul de test pentru a redeschide importul. Reîncărcarea în aceeași filă reia citirea prin GET. Apasă „Verifică orderele” pentru editare. După salvare și verificarea tuturor deciziilor, deschide „Rezumat” pentru confirmarea Demo. Vezi [pașii de test](../README.md).

În web, rulează `npm run typecheck`, `npm run build` și `npm test`. Dacă lipsește Chromium din /usr/bin/chromium, instalează-l pentru Playwright cu `npx playwright install chromium`. Testele pornesc instanțe separate pe 5174, 8766 și 8767. Probele OpenAI folosesc interfața compilată, documente fictive și un transport de test local. Pentru dezvoltare folosește Vite cu proxy, deoarece fișierele statice din dist nu includ serverul Python.

---

## Instrumente de dezvoltare

Citește mai întâi **Toyota-OCR-Specificatii.md**. Secțiunea 2 descrie interfața. Secțiunea 4 descrie serviciul și contractul HTTP. Niciun pas offline nu necesită cheie OpenAI.

### Proba Toyota cu date de referință

După instalarea bibliotecilor, rulează `python pilot.py toyota` pentru cele patru cazuri sintetice. Deschide `examples/toyota-review.json` pentru rezultatul complet sau `examples/toyota-actions.json` pentru datele de intrare. Nu este necesară nicio conexiune externă. Cazurile sunt independente de PDF-ul fictiv folosit de server.

- LTM 112 · DKV509 · GEF 0071 · Dostavka → încărcat, livrare la TMMF.
- LTM 113 · DDV104 · Zagruzka → gol, urmează încărcarea.
- LTM 014 · CAP007 · Check → etapa camionului trebuie stabilită. Nota de jos „Zagruzka 06:00” este anulată.
- LTM 115 · DKV103 · Zagruzka + Dostavka → două etape în același order. GEF 1 este remorca actuală, GEF 2 este următoarea.

Modifică datele în ciornă. Serverul recalculează `operations` după salvare. Testele acoperă ghidajul pentru operator, fără localizare GPS ori confirmarea activității reale în trafic.

## Cum se reproduce demonstrația

Folosește Python 3.12 într-un mediu virtual. Din folderul dezarhivat, pe Windows, cu Python disponibil ca `py`, rulează următoarele comenzi. Instalarea bibliotecilor poate necesita internet.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe pilot.py demo
.\.venv\Scripts\python.exe mock_server.py
```

Dacă există deja un mediu Python cu pydantic și pypdf din requirements.txt, se poate rula direct `python -m unittest -v`, urmat de `python mock_server.py`. Pentru verificarea locală a formatului și a numărului de pagini folosește `python pilot.py inspect document.pdf`. Închide serverul cu Ctrl+C. Inginerul FE poate configura un proxy local de pe portul 5173 pentru /api către http://127.0.0.1:8765, cu changeOrigin activat. Serverul ascultă exclusiv pe loopback. Nu îl publica.

### Test HTTP

1. Citește `GET http://127.0.0.1:8765/api/v1/toyota/settings`.
2. Trimite octeții din `examples/Toyota-DEMO.pdf` ca application/pdf prin POST /api/v1/toyota/imports. Păstrează id din răspuns.
3. La calea /api/v1/toyota/imports/{id} adaugă /recognize și trimite prin POST conținutul din `examples/start.json` ca application/json.
4. După aproximativ o secundă citește prin GET importul fără sufix. Exemplul `examples/review.json` are un ID fix, iar serverul generează un ID nou.
5. Folosește PUT /draft cu `examples/update.json`, apoi POST /confirm cu `examples/confirm.json`. Rezultatul simulat are două ID-uri. Toate căile sunt relative la importul creat.
6. Repetă exact confirmarea și verifică ID-urile. Repornește serverul pentru o sesiune nouă. Fișierul de test nu trebuie redenumit în interiorul pachetului sau modificat.

`export.py` regenerează contractul și exemplele simulate din modelele Python. `examples/handwriting-test.json` este un caz separat, fictiv, pentru coduri mixte și un ETA fără dată. `examples/index-local.json` conține pentru documentul analizat doar numerele de pagină, tipurile propuse, numărul liniilor și starea. Nu conține copii ale scanărilor sau textul OCR.

## OCR Windows în formular (T06)

Pornește serviciul FastAPI și Vite ca mai sus. Alege **OCR local** și urmează [proba cu scanare fictivă](../README.md). Pe Windows 10/11 ai nevoie de Windows PowerShell și cel puțin o limbă OCR instalată, engleză sau rusă. Pentru documente mixte instalează ambele componente OCR din setările de limbă Windows. Nu este necesară compilarea programului C#.

- `GET /settings` păstrează modul implicit Demo. Când `local_ocr` este activ, `POST /imports?mode=local_review` acceptă alte PDF-uri. Deduplicarea după SHA-256 este separată pentru fiecare mod. Limitele sunt 10 MiB și 1–100 de pagini.
- `pdf_worker.py` verifică documentul într-un proces separat. La pornirea explicită a recunoașterii, extrage stratul text și apelează `windows_ocr.py` prin WinRT. PDF-ul este transmis în memorie. Procesul are limite de durată și memorie, iar randarea este limitată la 1600 × 2400 pixeli. Planul local are zero tokeni și niciun model extern.
- `local_recognition.py` folosește ancore de formular, identificatori și pozițiile liniilor. Indexul `ocr_pages` include paginile fără ordere, rotația, limbile și textul pentru verificare. Vizualizarea textului este limitată la 32.000 de caractere pe pagină. PDF-ul rămâne sursa completă. Separarea automată urmărește antete dispuse vertical. Pentru alte aranjamente, corectează manual asocierile. Stratul text fără poziții nu stabilește prioritatea colțurilor.
- La repornire se reiau lucrările întrerupte în `processing`. La o eroare de motor verifică limbile instalate și folosește **Reîncearcă OCR**. Un eșec de pagină rămâne vizibil în verificare. Niciun order nu se confirmă automat.
- Probele `web/test/local.spec.ts` folosesc OCR real pe PDF-uri fictive generate la rulare, cu o bază temporară separată. Pentru rezultate comparabile instalează OCR în engleză. Poți selecta browserul local cu `$env:TOYOTA_TEST_BROWSER = "C:\Program Files\Google\Chrome\Application\chrome.exe"` înainte de `npm test`.

## Instrumentul C# separat pentru Windows

Sursa C# folosește API-urile OCR incluse în Windows 10/11 pe 64 de biți și compilatorul .NET Framework. Este necesar ca limba OCR utilizată să fie instalată. Din folderul pachetului, în PowerShell, execută o singură dată comanda de compilare, apoi cele două teste.

```powershell
.\build-local.cmd
.\ToyotaLocal.exe .\examples\Toyota-DEMO.pdf .\citire-en.json en-US
.\ToyotaLocal.exe .\examples\Toyota-DEMO.pdf .\citire-ru.json ru
.\.venv\Scripts\python.exe classify.py .\citire-en.json
```

Pentru documente proprii se înlocuiesc calea PDF și numele fișierului rezultat. Instrumentul nu suprascrie rezultate existente. Alege un director privat pentru JSON-ul OCR. Acesta poate conține toate datele vizibile, inclusiv contacte. Nu îl publica, nu îl include în git și nu îl trimite către proiectul cu partajare. Coordonatele x și y sunt normalizate și indică începutul liniei. Rezultatul furnizează text brut pentru verificare. Clasificatorul caută ancore de formular, așa că exemplul fictiv generic va returna UNKNOWN. Pentru comparația cu cele 26 de pagini folosește index-local.json.

## Verificarea setului 2 pe calculator

`examples/index-second.json` conține rezultatul clasificării pentru 8 pagini. Pentru a testa și interpretarea notelor reale, păstrează separat copia privată a PDF-ului și fișierul de verificare JSON. Pentru fișiere aflate în directorul părinte, rulează din directorul pilotului comanda de mai jos. În PowerShell înlocuiește calea PDF cu numele scanării.

```powershell
.\.venv\Scripts\python.exe pilot.py review ..\document.pdf ..\Toyota-OCR-Setul-2.json
```

Fișierul JSON este o ciornă Job în modul local_review. Poate fi folosit și direct ca răspuns în testele FE private. Include antete, note și puncte selectate pentru verificare. Originalul rămâne sursa completă. Comanda verifică PDF-ul, acoperirea paginilor și schema, apoi recalculează `operations` din ciornă. Nu compară pixelii sau identitatea PDF-ului cu transcrierea. Folosește numai perechea corectă de fișiere. Acceptă și o extragere brută conform contractului. Nu apelează API-ul, nu modifică PDF-ul, nu salvează în baza de date și nu pornește alerte. Rezultatul afișat conține date operaționale.

## Buget și planificare · offline

Rulează `python mock_server.py` și deschide [panoul de buget](http://127.0.0.1:8765/). Acesta se actualizează la 30 de secunde. Pentru verificări în terminal folosește comenzile de mai jos în mediul virtual.

```powershell
python pilot.py budget
python pilot.py plan examples/ocr.json
python pilot.py plan ../Toyota-OCR-Setul-2.json
```

Ultima comandă presupune că ai pus ciorna reală separat, în directorul părinte. Comanda plan citește o extragere structurată sau un Job local. Evaluează citirea inițială și nu transmite date. Categoriile sunt local, mini, full și review. Proba pentru PDF-ul sintetic cu două ordere pe o pagină alege GPT-5.4.

- În `budget.json` profilul `build` are 250.000 de tokeni pentru grupa advanced și 2.500.000 pentru standard. Pilotul alocă 80% și oprește generarea peste 200.000, respectiv 2.000.000. Poți reduce `toyota_percent`, seta `profile` la `off` sau micșora `max_request_tokens` față de 24.000.
- `python pilot.py external-usage advanced 12000` este un exemplu de actualizare locală. Folosește cifra reală de azi din afara pilotului. Pentru mini alege `standard`. Valoarea este un total pe zi UTC și se păstrează cea mai mare raportare. Nu include încă o dată consumul înregistrat deja de pilot.
- Registrul SQLite al instrumentului din terminal se află implicit în `~/.toyota-ocr/tokens.sqlite3`. Pentru a folosi registrul aplicației, indică directorul permanent Toyota-OCR/data prin `TOYOTA_OCR_DATA` pentru toate procesele, înainte de prima utilizare. Nu șterge registrul și nu schimba directorul în timpul zilei. Altfel, consumul cunoscut local poate deveni incomplet.
- `DAILY_LIMIT`, `REQUEST_LIMIT` sau `UTC_RESET_NEAR` opresc cererea. Pentru `USAGE_UNKNOWN`, `CHECK_USAGE_BEFORE_RETRY` sau erori de transport verifică panoul și [Usage](https://platform.openai.com/usage). Nu repeta automat cererea. Când registrul nu poate fi deschis, apelurile rămân blocate.
- Acest registru nu este sincronizat cu OpenAI. Cele două limite locale nu garantează cost zero. Pentru consum API zero folosește numai funcțiile offline.

## Test API opțional, cu posibil cost

Verifică local cu `python pilot.py api-status`. Câmpurile has_key și has_project arată doar prezența variabilelor de mediu. Dacă dorești să introduci datele exclusiv pentru o singură probă, folosește într-un terminal interactiv `python pilot.py openai-test --prompt --accept-possible-cost`. Introdu întâi ID-ul proiectului și apoi cheia, ambele cu afișarea oprită. Evită trimiterea cheii în chat sau direct în linia de comandă.

Această comandă rulează separat de serverul simulat. Pentru exemplul fictiv face o cerere de numărare și cel mult o cerere de generare. Ambele trimit PDF-ul de test către OpenAI. Calculul bugetului este local și nu verifică automat cota disponibilă a contului. Folosește numai după verificările din secțiunea 5. În lipsa opțiunii `--prompt`, cheia și ID-ul proiectului de test se livrează procesului prin variabilele de mediu `OPENAI_API_KEY` și `OPENAI_PROJECT_ID`, printr-un manager de secrete sau prin mediul de rulare de pe backend. Nu le scrie în cod. Comanda explicită este `python pilot.py openai-test --accept-possible-cost`. Nu se execută în testele automate. Pentru cost zero rămâi la comenzile locale.

## Fișiere importante

- `contract/openapi.json` descrie cele 11 rute API, inclusiv verificarea modelului și previzualizarea locală.
- `contract/recognition.schema.json` este schema de recunoaștere trimisă prin text.format.
- `prompt.txt` definește cum vor fi citite paginile, notele și câmpurile.
- `domain.py` definește modelele și regulile verificabile local.
- `toyota_rules.py` interpretează compania, numărul de bord, linia, numerele GEF și acțiunile din antet.
- `routing.py` alege modelul. `budget.py` verifică plafoanele și rezervările. `budget_panel.py` afișează contoarele.
- `test_pilot.py`, `test_toyota.py`, `test_priority.py` și `test_budget.py` verifică regulile, contractul și bugetul. test_openai_orders.py și web/test/openai.spec.ts verifică modul privat cu răspunsuri controlate.
- `ToyotaLocal.cs` rămâne disponibil separat. În modul OCR local, clasificarea nu apelează OpenAI.
