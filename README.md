# Transport Control Center · Toyota

Pe Windows instalează Git, Python 3.12 și Node.js 24. În PowerShell, din folderul în care dorești să păstrezi proiectul, rulează o singură dată:

```powershell
git clone -b main https://github.com/Andramed/logistDashboard-.git TransportControlCenter
cd TransportControlCenter
.\PORNESTE.bat
```

La prima pornire este necesar internet pentru instalarea bibliotecilor. Ulterior, dublu clic pe PORNESTE.bat. Păstrează consola deschisă. Dacă browserul nu pornește automat, deschide http://127.0.0.1:5173/toyota/import și alege „Folosește PDF-ul de test”, apoi „Începe recunoașterea”. Rezultatul este simulat. Oprește cu Ctrl+C.

Pentru actualizare, oprește aplicația și rulează `git pull --ff-only` din folderul TransportControlCenter. Repornește PORNESTE.bat.

## Verificarea fișelor (T03)

După simulare, apasă „Verifică fișele”. Compară documentul cu datele, schimbă „Nr. de bord” în 007 și alege „Include”. Apasă „Salvează ciorna”. După reîncărcare, redeschide verificarea. Numărul corectat și citirea originală trebuie să rămână distincte. Ciorna salvată poate fi redeschisă după repornire.

„Am verificat fișa” marchează decizia doar în ecranul deschis. Verificarea nu închide o sarcină Check. Reorganizarea fișelor resetează marcajele. La separarea unei pagini comune, corectează datele copiate pe ambele fișe. Salvează pentru actualizarea interpretării Toyota. La conflict poți păstra ciorna locală integral sau încărca versiunea de pe server. Compară diferențele înainte de a salva.

## Rezumat și confirmare Demo (T04)

1. În „Verifică fișele”, alege „Include” pe prima fișă și apasă „Am verificat fișa”. Selectează a doua fișă, alege „Exclude” și verifică și această decizie.
2. Apasă „Salvează ciorna”, apoi „Rezumat”. Dacă ai modificări nesalvate, revino la verificare pentru a le salva. O corecție anulează verificarea fișei respective.
3. Apasă pe un mesaj de eroare pentru a reveni la fișa și câmpul afectat. După corectare, verifică din nou decizia și salvează ciorna. Consultă PDF-ul înainte de a accepta explicit avertismentele în rezumat.
4. Apasă „Confirmă importul · 1 fișă”. Numai după confirmarea serverului apare „Simulare finalizată” cu un singur ID Demo. Fișa exclusă nu primește ID. La pierderea conexiunii reîncarcă pagina pentru a verifica starea.

## Stocare locală (T05)

PORNESTE.bat pornește serviciul FastAPI. Documentul fictiv, citirea originală, ciorna salvată și fișele confirmate sunt păstrate în `Toyota-OCR/data/imports.sqlite3`. Același PDF redeschide același import, inclusiv după repornirea calculatorului. Confirmarea creează câte o înregistrare pentru fiecare fișă inclusă. Întreruperea unei tranzacții anulează toate scrierile din acea confirmare.

**Probă locală:** modifică numărul de bord, apasă „Salvează ciorna”, oprește aplicația cu Ctrl+C și repornește-o. Într-o filă nouă, alege același PDF și verifică numărul salvat. Bifele de verificare a deciziilor se refac în noua sesiune.

La actualizarea de la T04, oprește vechea consolă înainte de prima pornire. Persistența începe cu importurile făcute în T05.

## Configurare OpenAI opțională

Prima pornire creează Toyota-OCR/.env din .env.example dacă lipsește. Editează local cu Notepad. Completează OPENAI_API_KEY și OPENAI_PROJECT_ID cu valorile proiectului de test. Nu folosi prefixul VITE_, nu trimite fișierul și nu îl adăuga în Git. Variabilele deja definite în sistem au prioritate.

Verifică doar prezența valorilor, fără conexiune sau cost:

```powershell
.\Toyota-OCR\.venv\Scripts\python.exe -B .\Toyota-OCR\pilot.py api-status
```

Interfața T04 rămâne exclusiv Demo. Configurarea cheii nu activează recunoașterea reală. Vezi [documentația modulului](Toyota-OCR/README.md) pentru teste și pornire manuală.
