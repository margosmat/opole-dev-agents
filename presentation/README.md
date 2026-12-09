# Prezentacja meetupowa

14 slajdów w formacie 16:9. Polska treść, subtelne tło inspirowane kolorystyką GTA VI, diagramy SVG i rozwijane logotypy frameworków. Bez zależności frontendowych i bez CDN. Wszystkie potrzebne zasoby znajdują się w repo.

Z katalogu głównego repo:

```sh
python3 -m http.server 8080 --bind 127.0.0.1
```

Otwórz [prezentację](http://127.0.0.1:8080/presentation/). Można też otworzyć `presentation/index.html` bez serwera. W tym wariancie treść credentiali edytuj bezpośrednio w HTML, ponieważ przeglądarki blokują odczyt JSON przez `file://`.

Sterowanie:

- Strzałki, spacja i Page Up / Page Down zmieniają slajdy.
- Home / End prowadzą do pierwszego / ostatniego slajdu.
- F włącza pełny ekran.
- N pokazuje notatki prelegenta i źródła. Escape je zamyka.
- Menu na dole pozwala przejść do dowolnego slajdu. Pasek znika po chwili bezczynności i wraca po ruchu kursora.
- Na slajdzie 7 przycisk rozwija 10 dodatkowych frameworków.
- Adres `#9` otwiera bezpośrednio slajd 9. Działa też przesuwanie palcem.

Plik `presenter.json` zawiera dane Mateusza Margosa, trzy role, event oraz linki do LinkedIna i strony margosmat.dev. Te same dane są zapisane bezpośrednio w HTML, aby ostatni slajd działał również bez serwera. Dla wersji `file://` można również ustawić `window.PRESENTER` w skrypcie przed `presenter.js`.

Diagramy są edytowalnymi elementami SVG, tworzonymi w `presenter.js`. Treść slajdów i notatki są w `index.html`, styl w `style.css`. Zapis do PDF jest dostępny przez drukowanie w przeglądarce z włączonym drukiem tła. W druku rozwijana sekcja frameworków jest zawsze widoczna.

Slajd 3 przedstawia diagram cyklu ReAct. Slajd 8 pokazuje pętlę w Pythonie z funkcjami `reason()`, `act()` i `observe()`. Model wybiera kolejny krok na podstawie historii i zwraca jego krótki opis w polu `reason`. Kod wykonuje narzędzie i przekazuje wynik lub błąd do kolejnej decyzji modelu. Pełny agent z adapterem Ollama, walidacją i obsługą błędów znajduje się w `react_demo/core.py`. Domyślna komenda `python -m react_demo` odtwarza oznaczony fixture bez inferencji i wypisuje etapy Reason, Act i Observe. `python -m react_demo --mode local` wywołuje Bielika przez Ollama. Katalog jest pakietem namespace bez `agent.py` i `__init__.py`, aby ADK nie wykrywał go jako dodatkowej aplikacji w `adk web .`.

Slajd 6 przedstawia dostawców API: OpenAI, Anthropic (Claude), Google (Gemini), Mistral AI, DeepSeek i xAI (Grok). Każdy kafelek otwiera panel kluczy API. Osobny kafelek prowadzi do OpenRouter. Slajd 13 „Co dalej” zawiera linki do LangChain Academy, podstawowego codelaba Google ADK i polskiego wydania książki Chip Huyen „Inżynieria AI” (O’Reilly / Helion). Logotypy i okładka są zapisane lokalnie.

Źródła merytoryczne są w notatkach odpowiednich slajdów. Pochodzenie grafik i linki projektów: `assets/SOURCES.json`. Stan informacji o modelach: 4 grudnia 2026.
