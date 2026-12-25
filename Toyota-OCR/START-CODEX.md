# Ordere Toyota · stadiul proiectului

**T07 include alegerea modelului, regulile DKV5 și DKV1 și verificarea rapidă în modul OpenAI.** Vezi [ghidul pentru Windows](../README.md).

## Ce deschizi

- Pentru un order real, oprește aplicația veche cu Ctrl+C și deschide **PORNESTE-OPENAI.bat** în folderul principal. Nu ai nevoie de un alt fir Codex sau de o nouă simulare.
- Pentru dezvoltare, continuă în proiectul care conține `PORNESTE-OPENAI.bat`, `Toyota-OCR/start_openai.py` și `Toyota-OCR/web/src/OpenAI.tsx`. Un director local și o copie Cloud se actualizează separat. Modificările nepublicate dintr-o copie nu apar prin simpla redeschidere a celeilalte.
- Pentru lucrul fără OpenAI, **PORNESTE.bat** păstrează opțiunile Demo și OCR local Windows. OCR local necesită cel puțin o limbă OCR acceptată pe Windows. Urcarea unei scanări în modul local nu autorizează nicio trimitere externă.

## Ce funcționează

| Etapă | Rezultat |
|---|---|
| T00–T01 | Modele Python, reguli Toyota, contract HTTP 0.8 și client TypeScript. |
| T02 | Import PDF și plan de recunoaștere. |
| T03 | Comparație cu originalul, ciornă, verificarea fiecărui order, control de revizie. |
| T04 | Rezumat și confirmare explicită. Repetarea aceleiași confirmări întoarce aceleași ID-uri. |
| T05 | Stocare SQLite locală a PDF-urilor, propunerilor, corecțiilor și orderelor incluse. |
| T06 | OCR Windows în aplicație, pagini neatribuite și adăugare manuală. |
| T07 | Citire vizuală prin OpenAI, alegere între GPT-5.4 și variantele GPT-6 afișate, selecție și previzualizare locală, buget și acord per trimitere, urmărirea consumului. Testele automate înlocuiesc conexiunea externă. |

## Cum verifici T07

1. Folosește **Verifică accesul** în aplicație și alege din **Model OpenAI**. Lista include variantele generale GPT-6 recunoscute de aplicație și raportate de proiect. Confirmarea modelului nu verifică factura, drepturile de generare sau politica de partajare. Nu pune chei în chat sau în interfața web.
2. Alege un PDF autorizat. Începe cu o pagină care conține un order complet. Verifică imaginea, aprobă costul posibil și apasă **Trimite la OpenAI · 1 pagină**. Primul order nou se deschide automat. Modelul și consumul rămân vizibile la **Import**.
3. Compară fiecare câmp cu originalul înainte de a edita ciorna. Urmărește mai ales scrisul din colțuri, minutele scrise mic, zerourile inițiale și GEF 1 / GEF 2. „Check” fără oră rămâne fără oră. O oră anulată nu declanșează acțiuni.
4. Dacă greșește, notează local tipul greșelii și numărul rubricilor evaluate. Pentru dezvoltare, descrie un exemplu fictiv cu aceeași structură. Păstrează separat alte ordere pentru a verifica dacă ajustările funcționează pe documente noi.
5. Pentru un order corect folosește **Acceptă orderul**. În **Ce a citit OpenAI**, apasă **Editează** pe rândul de corectat. **Închide** sau **Esc** abandonează modificarea. **Salvează** actualizează ciorna locală, păstrează citirea inițială și cere reverificarea orderului. Pentru alte modificări folosește **Corectează datele** și **Salvează ciorna**. Verifică interpretarea înainte de acceptare. **Necesită verificare** amână decizia, iar **Ignoră orderul** îl exclude. **Confirmă importul** numai la decizia dispecerului.
6. La redeschidere verifică persistența corecturilor și păstrarea citirii inițiale. Reîncărcarea cere reverificarea deciziilor, fără o nouă trimitere automată.

### Proba DKV5 și DKV1

Testează pe pagini încă neanalizate. La **Zagruzka**, compară locul și ora scrisă de mână la prima încărcare, în ordinea traseului. La **Dostavka**, verifică livrarea la TMMF și ora scrisă în antet, de obicei sus în stânga. Folosește **Vezi originalul** pentru pagina sursă. Un schimb de șofer poate apărea în **Remarci**. La redeschidere se refolosește citirea salvată.

## Verificări tehnice fără cost API

În PowerShell, din `Toyota-OCR`, cu Python 3.12 și Node.js 24 instalate, pregătește mediul dacă lipsește și rulează testele.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix web ci
.\.venv\Scripts\python.exe -B check_start.py
npm --prefix web test
```

Instalează Chromium pentru Playwright din `web` cu `npx playwright install chromium` dacă nu ai un browser compatibil. Probele private rulează din interfața compilată pe portul 8767, într-o bază temporară. Folosesc PDF-uri fictive și înlocuiesc transportul HTTP către OpenAI. Serviciile de test nu citesc cheia din `.env`. Probele de OCR Windows se execută numai pe Windows.

După o modificare a contractului, rulează `python -B export.py`, apoi `python -B generate_types.py` cu mediul virtual activ. Verifică diferențele și repetă testele. Când depanezi, păstrează fișierele reale, imaginile, bazele de date și rezultatele în afara Git și a distribuției.

## Etapa următoare

Înainte de T08, măsoară separat separarea orderelor și corectitudinea fiecărui câmp pe un lot independent. Ajustează promptul sau regulile pe baza erorilor observate și repetă proba. Modelul actual folosește instrucțiuni Toyota și validări locale. Nu există antrenare automată și nu se garantează precizie de 100%.

**T08** va folosi orderele confirmate pentru lista turei. Start și Check vor avea reguli distincte. LocTracker și accesul mai multor manageri rămân pentru o etapă ulterioară.
