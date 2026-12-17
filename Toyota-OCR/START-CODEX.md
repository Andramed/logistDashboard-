# Toyota OCR · primul proiect în Codex

**T02–T06 sunt implementate.** Vezi [proba OCR Windows](../README.md) pentru verificarea fluxului local. Următoarea etapă din plan este T07, recunoașterea AI controlată pe documente sintetice.

## Cum începi pe Windows

1. Dacă folosești arhiva, extrage-o într-un director de lucru separat. În aplicația desktop deschide folderul `Toyota-OCR` care conține `AGENTS.md`, `START-CODEX.md` și `mock_server.py`. Dacă lucrezi deja în acel folder, continuă direct.
2. Deschide o conversație locală pentru acest proiect și trimite mesajul de mai jos. Poți continua în aceeași conversație pentru ajustările la primul ecran.
3. Verifică în browser fluxul de la T02. Apoi cere T03 și, după ce poți salva o corecție, T04. Pentru oricare dintre acestea este suficient să indici codul taskului din acest fișier.

## Mesaj de pornire pentru Codex

> Citește AGENTS.md, START-CODEX.md și secțiunea 2 din Toyota-OCR-Specificatii.md. Implementează acum T02, ecranul Toyota / Import OCR, în React și TypeScript. Folosește clientul existent din web/src/api și serverul mock_server.py. Configurează mediul local dacă este necesar. Folosește numai PDF-ul fictiv inclus. Pornește aplicația, verifică în browser că obții două fișe dintr-o singură pagină și rulează testele. La final dă-mi adresa locală și explică-mi în română cum repet proba. Fără apeluri OpenAI și fără documente reale.

## Ce funcționează deja

| Task | Stare | Ce poți verifica |
|---|---|---|
| T00 · Pilotul Python | Verificat | 66 de teste pentru recunoaștere simulată, validări, reguli Toyota, model și buget. |
| T01 · Clientul TypeScript | Verificat prin HTTP | Toate cele 9 rute, respingerea unui alt PDF înainte de trimitere, citirea originalului, o corecție, conflict de revizie și confirmare repetată fără dublare. |

Tipurile provin din contractul OpenAPI. Testul T01 rulează clientul în Node.js. Verificarea statică prin compilatorul TypeScript și proba vizuală intră în T02. Cele două fișe din demonstrația HTTP sunt fictive. Scenariile cu GEF 1, GEF 2, Check și Dostavka se află separat în `examples/toyota-review.json`.

### Comenzi de verificare

Mediul de referință este Python 3.12 și Node.js 24. Folosește executabilele echivalente disponibile pe calculator. Pentru o instalare Windows obișnuită, din folderul proiectului, comenzile PowerShell sunt următoarele.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B check_start.py
.\.venv\Scripts\python.exe -B mock_server.py
```

Primele două comenzi pregătesc mediul o singură dată. Instalarea bibliotecilor poate necesita internet. Dacă mediul are dependențele instalate deja, rulează direct `python -B check_start.py` și apoi `python -B mock_server.py`. Verificarea pornește și închide singură un server de test pe un port liber. Serverul pornit separat rămâne deschis până la Ctrl+C.

[Panoul de buget](http://127.0.0.1:8765/) aparține serverului Python și este deja disponibil cât rulează acesta. Ecranul de import de la `http://127.0.0.1:5173/toyota/import` trebuie construit în T02. Datele Demo se pierd la repornirea serverului.

## T02 · Ecranul de import

**Scop** — o primă probă vizuală a fluxului local, de la alegerea PDF-ului până la lista fișelor extrase.

1. Rulează `check_start.py`. Configurează React, TypeScript strict și Vite în `web`. Păstrează `src/api` și `test/demo.mjs`. Folosește un singur gestionar de pachete, salvează fișierul de blocare a versiunilor și adaugă comenzi pentru pornire, verificarea tipurilor, teste și build.
2. Servește ruta `/toyota/import` cu interfață în română, temă întunecată, titlu „Toyota / Import OCR” și indicator permanent „Demo · date temporare”. Configurează proxy-ul local ca în `AGENTS.md`. Implementează accesul la PDF-ul de test printr-o copie la compilare sau o rută locală limitată strict la acest fișier. Nu expune folderul părinte.
3. Citește `api.settings()` și `api.budget()`. Afișează o estimare pentru fiecare grupă și legătura spre panoul complet. Dacă bugetul lipsește, permite simularea. Dacă modul nu este Demo sau procesarea externă este activată, blochează trimiterea și explică starea.
4. Adaugă „Folosește PDF-ul de test”, „Alege PDF” și tragere în fereastră. Apelează `api.uploadDemo`. Arată fișierul, dimensiunea, numărul de pagini și planul dat de `api.plan`. Nu porni recunoașterea la selectare.
5. Leagă „Începe recunoașterea” de `api.recognizeDemo(id, revision)`. Previne dublul clic. Folosește `waitForReview` și anulează citirile la părăsirea paginii. Dacă serverul întoarce o fișă existentă, continuă de la starea sa. La eroare de rețea reia citirea aceluiași ID prin GET.
6. La `review` afișează lista de fișe și numărul paginilor separat. Citește datele din Job. Pentru fiecare fișă arată camionul, linia, remorca și paginile asociate. Folosește marcajul „Nespecificat” pentru date absente. Lasă editarea și confirmarea pentru T03 și T04.
7. Actualizează instrucțiunile de pornire. Testează interfața într-un browser și rulează verificarea statică TypeScript, build-ul, testele UI și `check_start.py`.

**Probă de acceptare**

| Acțiune | Rezultat |
|---|---|
| Aleg exemplul inclus | 1 pagină. Butonul de recunoaștere este disponibil. |
| Aleg un alt PDF, chiar redenumit | Mesaj clar. Fișierul nu ajunge la server. |
| Apăs rapid de două ori pe recunoaștere | Un singur POST. La final apar 2 fișe pe 1 pagină. |
| Întrerup conexiunea la citire | Pot relua prin GET fără o nouă recunoaștere. |
| Bugetul nu răspunde | Apare „Buget indisponibil”, iar demonstrația rămâne utilizabilă. |
| Deschid aplicația la 1440 px și 390 px | Pot accesa toate comenzile. Nu există derulare orizontală a întregii pagini. |

## T03 · Verificarea și corectarea fișelor

Implementează ecranul B din specificație. Arată originalul din `api.source` și alături ciorna editabilă. Adaugă câmpurile Toyota, filtrarea, deciziile Include / Exclude, evidențierea notelor anulate și verificarea fiecărei fișe. Apelează `api.save` cu revizia curentă. La 409 păstrează corecția nesalvată și afișează diferențele. Verifică separat exemplele Toyota prin teste UI cu date fictive.

**Gata când** pot schimba camionul, salva, redeschide fișa și vedea în continuare citirea inițială. Check fără oră rămâne fără oră. GEF 2 singură lasă remorca actuală goală.

## T04 · Confirmarea importului Demo

Implementează ecranul C. Arată erorile și avertismentele, solicită verificarea deciziilor și acceptarea explicită a avertismentelor. Apelează `api.confirm` numai după acțiunea utilizatorului. La succes arată „Simulare finalizată” și numărul fișelor incluse. Nu transforma simularea în date de tură reale.

**Gata când** pot include o fișă și exclude alta, reveni la corectare și obține un singur ID la confirmare. Repetarea aceleiași cereri întoarce același ID.

## După proba de import

| Task | Obiectiv | Criteriu minim |
|---|---|---|
| T05 | Backend local persistent și bază de date | O ciornă persistă după repornire. Confirmarea este atomică și repetabilă. |
| T06 | OCR Windows conectat la formular | Un PDF de test nou parcurge fluxul PDF → OCR → fișe → revizuire, inclusiv pagini neatribuite. |
| T07 | Recunoaștere AI controlată | Într-un test separat cu document sintetic, înregistrează modelul și consumul, verifică limitele și oprirea la epuizarea bugetului. |
| T08 | Lista turei și remindere | Lista provine din fișele confirmate din baza de date. Start și Check au reguli distincte. Nicio oră anulată nu generează alerte. |

LocTracker și accesul pentru mai mulți manageri intră ulterior, după validarea fluxului individual.
