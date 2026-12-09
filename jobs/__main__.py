import argparse
import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import httpx
from google.adk.runners import InMemoryRunner
from google.genai import types

from .agent import build_agent


async def run(source: str, limit: int, out: Path, replay: bool, *, llm_only: bool = False) -> int:
    app_name = "jobs_llm_only" if llm_only else "jobs"
    out.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(out / "seen.sqlite3")) as db:
        db.execute("CREATE TABLE IF NOT EXISTS seen (source TEXT, id TEXT, PRIMARY KEY (source, id))")
        seen = [] if replay else [row[0] for row in db.execute("SELECT id FROM seen WHERE source = ?", (source,))]
        runner = InMemoryRunner(agent=build_agent(source, limit=limit, seen_ids=seen, llm_only=llm_only), app_name=app_name)
        try:
            session = await runner.session_service.create_session(app_name=app_name, user_id="meetup")
            async for _ in runner.run_async(
                user_id=session.user_id, session_id=session.id,
                new_message=types.Content(role="user", parts=[types.Part(text="Szukaj nowych ofert IT")]),
            ):
                pass
            current = await runner.session_service.get_session(
                app_name=app_name, user_id=session.user_id, session_id=session.id,
            )
            report = {key: current.state[key] for key in ("job_scan", "job_ranking", "job_errors", "job_cvs", "job_cv_errors", "job_summary")}
            for entry in report["job_cvs"]:
                artifact = await runner.artifact_service.load_artifact(
                    app_name=app_name, user_id=session.user_id, session_id=session.id, filename=entry["filename"],
                )
                (out / entry["filename"]).write_bytes(artifact.inline_data.data)
            (out / "summary.txt").write_text(report["job_summary"]["text"] + "\n", encoding="utf-8")
            (out / "ranking.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        finally:
            await runner.close()
        with db:
            db.executemany(
                "INSERT OR IGNORE INTO seen (source, id) VALUES (?, ?)",
                (
                    (source, entry["id"]) for entry in report["job_ranking"]
                    if entry["id"] not in {error["offer_id"] for error in report["job_cv_errors"]}
                ),
            )

    for offer in report["job_ranking"]:
        decision = "zakwalifikowana" if offer["accepted"] else ", ".join(offer["reasons"])
        print(f"{offer['coverage']:g}% · {offer['title']} · {decision}")
        if offer["url"]:
            print(f"  {offer['source']}: {offer['url']}")
    if errors := report["job_errors"]:
        print(f"Oferty do ponownej oceny: {len(errors)}. Szczegóły są w rankingu.")
    for entry in report["job_cvs"]:
        print(f"CV: {out / entry['filename']}")
    print("\n" + report["job_summary"]["text"])
    print(f"Nowe oferty: {report['job_scan']['new_count']}. Ranking: {out / 'ranking.json'}")
    return int(bool(report["job_cv_errors"] or (report["job_errors"] and not report["job_ranking"])))


def main(*, llm_only: bool = False) -> int:
    parser = argparse.ArgumentParser(description="Przeszukaj oferty IT i wygeneruj CV.")
    parser.add_argument("--source", choices=["fixture", "live"], default="fixture")
    parser.add_argument("--limit", type=int, default=10, help="Maksymalna liczba nowych ofert ocenianych w przebiegu.")
    parser.add_argument("--out", type=Path, default=Path(".adk/jobs_llm_only" if llm_only else ".adk/jobs"))
    parser.add_argument("--replay", action="store_true", help="Oceń ponownie wszystkie oferty.")
    options = parser.parse_args()
    if options.limit < 1:
        parser.error("--limit must be positive")
    try:
        return asyncio.run(run(options.source, options.limit, options.out, options.replay, llm_only=llm_only))
    except (httpx.HTTPError, OSError, ValueError) as error:
        print(f"Nie udało się uruchomić wyszukiwania: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
