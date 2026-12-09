import re

from demo_support import ask_basal

MIN_COVERAGE = 80
ALIASES = {"c sharp": "c#", "rest api": "rest", "apache kafka": "kafka", "postgres": "postgresql"}
RELATED = {"java": ("c#", 60), "kafka": ("rabbitmq", 70)}
FAMILIES = {
    "mariadb": "database", "mysql": "database", "sql server": "database",
    "pulsar": "messaging", "activemq": "messaging", "podman": "deployment",
}


def normalize_skill(skill: str) -> str:
    key = " ".join(skill.strip().casefold().split())
    return ALIASES.get(key, key)


def location_matches(location: str) -> bool:
    if not location.strip():
        return True
    allowed = {"anywhere", "worldwide", "global", "poland", "polska", "europe", "eu", "european union", "emea"}
    restricted = re.search(r"[()]|\b(?:except|excluding|outside|poza|z wyłączeniem)\b", location, re.IGNORECASE)
    return not restricted and bool(
        allowed.intersection(part.strip().casefold() for part in re.split(r"[,;/]", location))
    )


def validate_requirements(records: list[dict], *, description: str | None = None) -> list[dict]:
    if not isinstance(records, list) or not records:
        raise ValueError("Expected at least one requirement")
    requirements = []
    seen = set()
    normalized_description = " ".join(description.casefold().split()) if description is not None else None
    for record in records:
        name = record["skill"].strip()
        key = normalize_skill(name)
        weight, years, mandatory = record["weight"], record.get("commercial_years", 0), record.get("mandatory", False)
        if (
            not name or key in seen
            or type(weight) is not int or not 1 <= weight <= 100
            or type(years) is not int or years < 0
            or type(mandatory) is not bool
        ):
            raise ValueError("Invalid or repeated job requirement")
        quote = None
        if normalized_description is not None:
            quote = record["quote"].strip()
            if not quote or " ".join(quote.casefold().split()) not in normalized_description:
                raise ValueError("Requirement is missing a quote from the offer")
        requirements.append({
            "skill": name, "key": key, "weight": weight, "years": years,
            "mandatory": mandatory or years > 0, "quote": quote,
        })
        seen.add(key)
    return requirements


def uncertain_pairs(requirements: list[dict], skills: dict) -> dict:
    pairs = {}
    for requirement in requirements:
        key = requirement["key"]
        family = FAMILIES.get(key)
        if not family or key in skills or key in RELATED or requirement["mandatory"]:
            continue
        for candidate, facts in skills.items():
            if facts["family"] == family and facts["level"] == "commercial":
                pairs[f"para_{len(pairs)}"] = (key, candidate)
    return pairs


async def uncertain_matches(requirements: list[dict], skills: dict, mode: str) -> dict:
    pairs = uncertain_pairs(requirements, skills)
    if not pairs:
        return {}

    if mode == "fixture":
        return {"mariadb": "postgresql"} if ("mariadb", "postgresql") in pairs.values() else {}

    result = await ask_basal(
        {"kompetencje": skills},
        {
            name: {
                "type": "noul",
                "instructions": (
                    f"Czy komercyjne doświadczenie z {candidate} daje częściowo przydatne umiejętności "
                    f"do pracy z {required}? Oceń pokrewieństwo techniczne."
                ),
            }
            for name, (required, candidate) in pairs.items()
        },
    )
    matches = {}
    for name, (required, candidate) in pairs.items():
        answer = result["answers"][name]
        if answer["type"] != "noul" or not 0 <= answer["noul"] <= 1:
            raise ValueError("Invalid Basal pairing answer")
        if answer["noul"] >= 0.75:
            matches.setdefault(required, candidate)
    return matches


def match_requirement(requirement: dict, skills: dict, inferred: dict) -> tuple[int, list[str], str]:
    key = requirement["key"]
    direct = skills.get(key)
    if direct and direct["level"] == "commercial":
        return 100, direct["evidence"], "doświadczenie komercyjne"

    related = RELATED.get(key)
    if related and related[0] in skills and skills[related[0]]["level"] == "commercial":
        supporting_skill, coverage = related
        if key != "java" or direct:
            evidence = [*(direct["evidence"] if direct else []), *skills[supporting_skill]["evidence"]]
            return coverage, evidence, f"doświadczenie pokrewne ({supporting_skill})"
    if direct:
        return 40, direct["evidence"], "doświadczenie podstawowe"
    if key in inferred:
        supporting_skill = inferred[key]
        return 40, skills[supporting_skill]["evidence"], f"częściowa zbieżność ({supporting_skill})"
    return 0, [], "brak dopasowania"


def hard_gate_reasons(offer: dict, requirements: list[dict], skills: dict) -> list[str]:
    reasons = []
    if not location_matches(offer["location"]):
        reasons.append(f"Lokalizacja oferty: {offer['location']}")
    for requirement in requirements:
        skill = skills.get(requirement["key"], {})
        if requirement["mandatory"] and (not skill or skill["years"] < requirement["years"]):
            reasons.append(f"Wymaganie twarde: {requirement['skill']}")
    return reasons


async def rank_offer(offer: dict, requirements: list[dict], skills: dict, mode: str, *, inferred_matches: dict | None = None) -> dict:
    reasons = hard_gate_reasons(offer, requirements, skills)
    inferred = (
        inferred_matches if inferred_matches is not None
        else await uncertain_matches(requirements, skills, mode)
    ) if not reasons else {}
    breakdown = []
    for requirement in requirements:
        coverage, evidence, explanation = match_requirement(requirement, skills, inferred)
        breakdown.append({**requirement, "coverage": coverage, "evidence": evidence, "explanation": explanation})
    weight_sum = sum(row["weight"] for row in breakdown)
    weighted_total = sum(row["weight"] * row["coverage"] for row in breakdown)
    if weighted_total < MIN_COVERAGE * weight_sum:
        reasons.append(f"Dopasowanie poniżej {MIN_COVERAGE}%")
    metadata = {key: offer[key] for key in ("id", "title", "company", "published_at", "source", "url")}
    return {
        **metadata, "coverage": round(weighted_total / weight_sum, 2), "accepted": not reasons,
        "reasons": reasons, "requirements": breakdown,
    }
