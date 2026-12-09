import math
from dataclasses import dataclass

from demo_support import ask_basal

QUESTIONS = {
    "frustration": {
        "type": "score",
        "instructions": "Oceń wyłącznie stopień irytacji w wypowiedzi klienta.",
        "criteria": [
            "spokojna wypowiedź",
            "lekka irytacja",
            "wyraźne niezadowolenie bez oburzenia",
            "silna irytacja, oburzenie lub ostry protest",
        ],
    },
    "urgency": {
        "type": "score",
        "instructions": "Oceń pilność z opisu skutków i terminu. Pilność dotyczy czasu reakcji. Sam ton wypowiedzi pomiń.",
        "criteria": [
            "brak pilności",
            "zwykły tryb, wada kosmetyczna lub brak bliskiego terminu przy działającym produkcie",
            "produkt uszkodzony na tyle, że nie da się go normalnie używać",
            "pilny termin dziś lub jutro albo poważny, natychmiastowy problem",
        ],
    },
}


@dataclass(frozen=True)
class Score:
    level: int
    confidence: float | None
    probabilities: tuple[float, ...]

    @classmethod
    def from_probabilities(cls, probabilities: tuple[float, ...]) -> "Score":
        if len(probabilities) != 4 or not all(
            math.isfinite(p) and 0 <= p <= 1 for p in probabilities
        ) or not math.isclose(sum(probabilities), 1, abs_tol=0.01):
            raise ValueError("Expected four level probabilities summing to one")
        level = max(range(4), key=probabilities.__getitem__)
        return cls(level, probabilities[level], probabilities)


@dataclass(frozen=True)
class Assessment:
    source: str
    frustration: Score
    urgency: Score
    needs_review: bool = False


async def assess_with_basal(url: str, message: str, order_status: str) -> Assessment:
    result = await ask_basal(
        {"wiadomość_klienta": message, "status_zamówienia": order_status}, QUESTIONS, url=url
    )
    scores = {}
    for name in QUESTIONS:
        answer = result["answers"][name]
        if answer["type"] != "score":
            raise ValueError(f"Expected a score for {name}")
        scores[name] = Score.from_probabilities(
            tuple(answer["probabilities"][str(level)] for level in range(4))
        )
    return Assessment(source=result["model"], **scores)
