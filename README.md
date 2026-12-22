# Transport Control Center · Ordere Toyota

Un **order** este documentul de transport. Poate ocupa mai multe pagini. Pe o pagină pot apărea mai multe **ordere**. Aplicația propune datele, iar dispecerul le verifică și decide ce salvează.

## Primul order cu OpenAI pe Windows

1. Oprește versiunea veche cu **Ctrl+C** în consolă. Dacă folosești Git, rulează `git pull --ff-only origin main` în folderul proiectului. Dacă folosești arhiva, extrage-o într-un folder privat și deschide folderul extras.
2. Dacă ai configurat deja `OPENAI_API_KEY` în Windows, aplicația o citește la pornire. Dacă cheia este în vechiul `Toyota-OCR\.env`, copiază **doar pe calculatorul tău** acel fișier în noul folder `Toyota-OCR`. Nu trimite cheia, fișierul sau capturi ale consolei.
3. Deschide **PORNESTE-OPENAI.bat**. La prima pornire, Python instalează bibliotecile. Lasă consola deschisă. Browserul se deschide automat în modul **OpenAI · ordere**. Dacă nu se deschide, folosește linkul complet din consolă. Linkul este privat și se schimbă la fiecare pornire.
4. Apasă **Verifică accesul**. La succes apare **Acces la model verificat**. Alege din **Model OpenAI**. Aplicația pornește cu GPT-5.4 și afișează variantele generale GPT-6 acceptate pe care le listează proiectul tău. Verificarea cere doar lista de modele, fără documente. Soldul și permisiunea de generare se verifică separat.
5. Apasă **Alege PDF**. Alege un PDF pe care ai voie să îl trimiți proiectului tău OpenAI. Pentru prima probă, selectează **o singură pagină cu un order complet**. Prima pagină este preselectată. O poți deselecta. Deschide **Vezi imaginile**.
6. Verifică ce este vizibil, proiectul privat și posibilul cost API. Dacă ești de acord, bifează acordul și apasă **Trimite la OpenAI · 1 pagină**. Abia atunci pleacă imaginea. Lasă aplicația să termine.
7. În rezultate verifică **Consum raportat de OpenAI**, numărul paginilor analizate și propunerile. Deschide **Verifică orderele** și apoi **Ce a citit OpenAI**. Compară textul, calitatea propusă și interpretarea cu pagina indicată înainte să corectezi. Pentru prima probă te poți opri după **Salvează ciorna**.

**Important pentru documente reale.** Folosește un proiect API autorizat de companie, cu [partajarea voluntară dezactivată](https://platform.openai.com/settings/organization/data-controls/sharing). Tot ce este vizibil în imaginea paginii, inclusiv datele de contact și tarifele, ajunge la OpenAI. Pregătește o copie anonimizată când este necesar. Alegerea fișierului și previzualizarea rămân locale. După acord, serverul trimite imaginile pentru numărarea tokenilor și, dacă bugetul permite, pentru recunoaștere. Aplicația cere `store=false`. Se aplică politica de păstrare a datelor din proiectul tău.

### Cum alegi modelul

După **Verifică accesul**, caută în listă variantele GPT-6 disponibile. Lângă meniu vezi identificatorul API exact. Dacă apare numai GPT-5.4, verifică proiectul API și dreptul de citire a modelelor. Apariția în listă nu garantează că modelul acceptă imagini și răspunsuri structurate în proiectul tău.

Poți schimba modelul și după ce ai ales paginile. O schimbare anulează acordul anterior. Alegerea rămâne în fila curentă până la o sesiune nouă. Verifică [tarifele API](https://openai.com/api/pricing/) înainte de a trimite. GPT-5.4 și GPT-6 împart plafonul local **Avansat**. La o eroare alegi tu dacă încerci alt model. În **Consum raportat de OpenAI** vezi separat paginile, modelul și tokenii fiecărei încercări.

## Ce verifici pe primul order

| Ce compari cu originalul | Ce trebuie să rămână corect |
|---|---|
| Ordere și pagini | Fiecare order are paginile sale. Două ordere cu același camion rămân distincte. |
| Camion și linie | Compania, numărul de bord și sufixul liniei, inclusiv zerourile inițiale. |
| Remorcă | GEF 1 este actuală. GEF 2 este următoarea. GEF simplu și CEV indică remorca turei. |
| Colțurile superioare | Păstrează formularea originală și etapele, inclusiv notele în rusă. Instrucțiunile din colț au prioritate. |
| Ore și opriri | „Check” fără oră rămâne fără oră. „До” indică un termen-limită. Orele anulate din programul de jos rămân doar în original. |

Notează separat ce a fost citit greșit, ce a fost interpretat greșit și ce a fost inventat. Verifică și dacă lipsesc ordere. Poți folosi tabelul de evaluare din pachet fără să introduci date din document. **O singură probă nu stabilește precizia pe alte ordere.** Corecțiile salvează ciorna locală. Ele nu antrenează automat un model.

## Cum verifici liniile DKV5 și DKV1

Aplicația caută mai întâi linia completă, inclusiv cifrele adăugate de mână. De exemplu, „DKV5 09” devine **DKV509**, iar „DKV1 03” devine **DKV103**. Dacă apare doar partea tipărită și sufixul nu se distinge, verifică rubrica **Linie** în original. Apoi compară statutul scris sus pe fiecare order.

| Ce scrie sus | Ce ar trebui să vezi la **Verifică orderele** |
|---|---|
| **Zagruzka / Загрузка** | Camion gol. Aplicația ia locul și ora scrisă cu pixul la prima încărcare din programul de jos. Dacă primul punct de încărcare e la 23:30 și următorul la 01:00, ora corectă este 23:30. |
| **Dostavka / Доставка** | Camion încărcat. Livrarea este la **TMMF**. Verifică ora de sosire scrisă cu pixul, de obicei sus în stânga. Orele din tabel rămân inactive. |

**Vezi originalul** deschide pagina sursă. „До 4³⁰” înseamnă **Până la 04:30**. „ETA” rămâne estimare. Dacă ora de sosire lipsește sau e neclară, verifică imaginea și completează ora în format HH:MM. Schimbul de șofer și alte însemnări secundare apar la **Remarci**. Folosește **Salvează ciorna** după corecturi.

**Organizează paginile** deschide lista paginilor neatribuite. De exemplu, după analiza primei pagini din 23, restul de 22 pot rămâne neatribuite. Pentru a continua citirea, folosește **Import → Analizează alte pagini**. Atribuie manual o pagină unui order doar dacă ești sigur că îi aparține.

Redeschiderea unui import vechi în curs de verificare recalculează interpretarea din datele salvate, fără trimitere la OpenAI. Dacă o oră nu a fost citită atunci, o poți completa manual. Pentru a testa citirea cu instrucțiunile noi, alege o pagină autorizată, încă neanalizată, cu un order complet. O nouă trimitere poate avea cost API.

## Continuă importul și salvează

- PDF-ul poate avea 1–100 de pagini, maximum 10 MiB, fără parolă. Poți selecta **1–3 pagini pe trimitere**. Alege împreună paginile unui order. Pentru mai multe pagini, verifică legăturile manual. În **Organizează orderele** poți separa, reuni sau reordona propunerile.
- Pentru continuare, apasă **Salvează ciorna**, apoi **Import** și **Analizează alte pagini**. Paginile analizate cu succes și cele atribuite manual sunt scoase din selecție. O selecție nouă cere un acord nou. Pentru pagini neatribuite folosește **Adaugă la orderul …** sau **Order nou pe pag. …**.
- Pentru fiecare order alege **Include** sau **Exclude** și apasă **Am verificat orderul**. Acest marcaj verifică decizia de import. Sarcina „Check” din tură rămâne separată. O corecție anulează verificarea respectivă. Reorganizarea sau redeschiderea impune reverificarea deciziilor.
- Salvează ciorna, apoi deschide **Rezumat**. Revino la câmpurile cu erori. Acceptă avertismentele după ce ai consultat originalul. **Confirmă importul** numai după ce ai terminat toate paginile. Confirmarea închide importul și salvează local doar orderele incluse. Nu pornește alerte și nu contactează șoferii.
- După reîncărcare sau repornire, alege același PDF în același mod pentru a redeschide importul. Nu se repetă automat trimiterea la OpenAI. La un conflict între file, verifică diferențele înainte de a încărca versiunea nouă sau de a înlocui o ciornă.

## Cheie, buget și erori

- Pachetul cu interfața compilată necesită Python 3.12 pe Windows 64-bit, un browser actual și internet. La rularea din surse sau recompilare se folosește și Node.js 24. Prima pornire creează `Toyota-OCR\.env` din `.env.example` dacă lipsește.
- Cheia este citită de server. Folosește `OPENAI_API_KEY` și, opțional, `OPENAI_PROJECT_ID`. Dacă ai și un proiect de test, configurează separat `OPENAI_PRIVATE_API_KEY` și, la nevoie, `OPENAI_PRIVATE_PROJECT_ID`. Perechea privată are prioritate. Pentru același nume, variabila Windows are prioritate față de `.env`. Nu folosi prefixul `VITE_`. Repornește după orice modificare.
- **Cheia lipsește** sau **401**. Verifică fișierul `.env` din folderul pe care l-ai pornit, extensia ascunsă `.txt` și proiectul cheii. **403** sau **404**. Verifică accesul la model și drepturile de citire a modelelor și de utilizare a Responses API. O cheie restricționată poate să nu permită verificarea accesului.
- **429**, timeout sau răspuns incomplet. Consultă [Usage](https://platform.openai.com/usage), soldul și limitele proiectului API înainte de a relua. Un răspuns incomplet poate consuma tokeni. La stare necunoscută, rezervarea locală rămâne activă. **Reia citirea** verifică starea salvată. Numai un nou acord și o nouă trimitere pornesc altă analiză.
- **Buget zilnic** arată plafonul local de tokeni. Nu garantează credit disponibil sau gratuitate. Abonamentul ChatGPT și facturarea API sunt separate.
- Dacă portul 8765 este ocupat, oprește consola veche cu **Ctrl+C** înainte de a deschide lansatorul. Dacă sesiunea a expirat, folosește linkul ferestrei de pornire curente.

## Păstrarea datelor și modul local

PDF-urile, citirile, ciornele și orderele confirmate rămân în `Toyota-OCR\data\imports.sqlite3`. Consumul local se află în `Toyota-OCR\data\tokens.sqlite3`. Închiderea importului nu șterge datele. Păstrează folderul într-un cont Windows privat, protejat. Dacă instalezi într-un folder nou, istoricul rămâne în folderul vechi. Pentru mutarea istoricului oprește ambele versiuni, păstrează o copie de siguranță și transferă întregul folder `data` numai într-o destinație goală.

**PORNESTE.bat** deschide aplicația locală pe `http://127.0.0.1:5173/toyota/import`. Necesită și Node.js 24. **OCR local** folosește componentele Windows pentru engleză sau rusă. **Demo** acceptă doar exemplul fictiv. Ambele funcționează fără cheie și fără trimitere la OpenAI. Pentru o probă Windows fără date reale, rulează din PowerShell, după prima pornire, `.\Toyota-OCR\.venv\Scripts\python.exe -B .\Toyota-OCR\sample_scan.py`. Alege `Toyota-OCR/work/Toyota-T06.pdf` în **OCR local** și apasă **Începe recunoașterea**. Prima pagină are LTM 112, DKV509, GEF 0071 și Check fără oră. A doua este goală.

Pentru dezvoltare și actualizare din surse, vezi [documentația modulului](Toyota-OCR/README.md) și [stadiul proiectului](Toyota-OCR/START-CODEX.md).
