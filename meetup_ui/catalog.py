from copy import deepcopy
from pathlib import Path

from demo_support import load_json

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = load_json(ROOT / "complaints/data/scenarios.json")
CASES = load_json(ROOT / "office/office_cases.json")

WORKFLOWS = {
    "complaints": {
        "name": "Reklamacje",
        "title": "Od zgłoszenia do odpowiedzi",
        "description": "Ocena sytuacji klienta, reguły sklepu i odpowiedź dopasowana do sprawy.",
        "placeholder": "Opisz problem z zamówieniem…",
        "examples": [
            {"label": label, "text": f"/klient {scenario['customer_id']} {scenario['order_id']} {scenario['message']}"}
            for label, scenario in zip(
                ["Pilna przesyłka", "Porysowane etui", "Uszkodzony monitor"], SCENARIOS, strict=True,
            )
        ],
        "nodes": [
            {"id": "context", "label": "Zamówienie", "kind": "Dane", "detail": "Klient i produkt"},
            {"id": "decision", "label": "Ocena zgłoszenia", "kind": "Basal", "detail": "Irytacja i pilność"},
            {"id": "rules", "label": "Wybór reakcji", "kind": "Python", "detail": "Koszt i polityka sklepu"},
            {"id": "writer", "label": "Odpowiedź", "kind": "Bielik", "detail": "Ton i opis problemu"},
            {"id": "handoff", "label": "Przekazanie", "kind": "Tool", "detail": "System zewnętrzny · demo"},
            {"id": "result", "label": "Gotowa wiadomość", "kind": "Wynik", "detail": "Trzy zdania dla klienta"},
        ],
        "edges": [["context", "decision"], ["decision", "rules"], ["rules", "writer"], ["writer", "handoff"], ["handoff", "result"]],
    },
    "office": {
        "name": "Urząd",
        "title": "Sprawa opisana własnymi słowami",
        "description": "Rozpoznanie sprawy, uzupełnienie danych i dokument gotowy do pobrania.",
        "placeholder": "Napisz, jaką sprawę chcesz załatwić…",
        "examples": [
            example for case in CASES.values()
            for example in [
                {"label": case["title"].split(" ", 1)[1], "text": case["example"]},
                *case.get("additional_examples", []),
            ]
        ],
        "nodes": [
            {"id": "decision", "label": "Rodzaj sprawy", "kind": "Basal", "detail": "Wybór ścieżki"},
            {"id": "context", "label": "Dane do wniosku", "kind": "Rozmowa", "detail": "Pytania uzupełniające"},
            {"id": "writer", "label": "Opis sprawy", "kind": "Bielik", "detail": "Redakcja dokumentu"},
            {"id": "result", "label": "Dokument", "kind": "Wynik", "detail": "Wzór i szkic DOCX"},
        ],
        "edges": [["decision", "context"], ["context", "writer"], ["writer", "result"]],
    },
    "jobs": {
        "name": "Praca w IT",
        "title": "Oferty pasujące do doświadczenia",
        "description": "Profil Aleksandry Lis, ważone wymagania i CV dopasowane do wybranej oferty.",
        "placeholder": "Uruchom wyszukiwanie ofert…",
        "examples": [{"label": "Znajdź oferty i przygotuj CV", "text": "Szukaj nowych ofert IT i przygotuj CV."}],
        "nodes": [
            {"id": "context", "label": "Nowe oferty", "kind": "Dane", "detail": "Zestaw demonstracyjny"},
            {"id": "decision", "label": "Pokrewne technologie", "kind": "Basal", "detail": "Ocena zbieżności"},
            {"id": "rules", "label": "Ranking", "kind": "Python", "detail": "Próg 80% i wymogi twarde"},
            {"id": "writer", "label": "Równoległe agenty CV", "kind": "Bielik", "detail": "Osobny kontekst każdej oferty"},
            {"id": "result", "label": "Dopasowane CV", "kind": "Wynik", "detail": "DOCX dla każdej pasującej oferty"},
            {"id": "summary", "label": "Podsumowanie", "kind": "Bielik", "detail": "Wynik całego przebiegu"},
        ],
        "edges": [["context", "decision"], ["decision", "rules"], ["rules", "writer"], ["writer", "result"], ["result", "summary"]],
    },
}

for family in ("complaints", "office", "jobs"):
    WORKFLOWS[family]["family"] = family
    clone = deepcopy(WORKFLOWS[family])
    clone["name"] += " · LLM only"
    clone["description"] += " Bielik podejmuje decyzje przez natywny tool calling ADK."
    for step in clone["nodes"]:
        if step["kind"] == "Basal":
            step["kind"] = "Bielik + Tool"
        if family == "complaints" and step["id"] == "handoff":
            step["kind"] = "Bielik + Tool"
    WORKFLOWS[family + "_llm_only"] = clone
