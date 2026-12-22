"""Measure how well candidate matching ranks the true found item for each lost report.

It reproduces campus.rank_candidates without a database: the same approval text
(backend.services.embeddings.embedding_text), the same embedding call and checks
(embed + openai_provider, text-embedding-3-small, 1536 dimensions), and the same
score, cosine similarity = 1 - (a <=> b), ordered by score then found item. All
found items belong to one officer, so every found item is a possible candidate.

Run from the repository root:

    .\\.venv\\Scripts\\python.exe -m matching_eval.run                  # real OpenAI model
    .\\.venv\\Scripts\\python.exe -m matching_eval.run --provider words # demo word overlap, offline

It writes matching_eval/report.md. Vectors are cached in matching_eval/.cache so a
rerun costs nothing unless a case changes. Uses only the synthetic cases in cases.json.
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

from backend.schemas import ItemAttributes
from backend.services.embeddings import (
    EmbeddingError,
    EmbeddingSettings,
    embed,
    embedding_text,
)

HERE = Path(__file__).resolve().parent
PRODUCTION_THRESHOLD = 0.70
LIMIT = 20
SWEEP = [round(0.30 + 0.05 * i, 2) for i in range(11)]  # 0.30 .. 0.80
FIELDS = ("category", "color", "brand", "distinctive_features")


def approval_text(report: dict) -> str | None:
    attributes = ItemAttributes(**{name: report[name] for name in FIELDS})
    return embedding_text(report["description"], attributes)


def dropped_words(report: dict, text: str | None) -> list[str]:
    """Words the privacy filter removed, so a weak match can be explained."""
    raw = " ".join(str(report[k]) for k in ("description", *FIELDS) if report[k])
    kept = set(re.findall(r"\w+", (text or "").casefold()))
    seen, dropped = set(), []
    for word in re.findall(r"\w+", raw):
        key = word.casefold()
        if key not in kept and key not in seen:
            seen.add(key)
            dropped.append(word)
    return dropped


def provider_for(name: str):
    if name == "words":
        from deployment.demo.worker import word_vector

        return word_vector, "demo word overlap"
    import openai

    from backend.services.embeddings import openai_provider

    if not os.getenv("OPENAI_API_KEY"):
        sys.exit("Set OPENAI_API_KEY in this terminal first (see matching_eval/README.md).")
    client = openai.OpenAI(timeout=EmbeddingSettings().timeout)
    return openai_provider(client), None


def vectors_for(texts: list[str], provider_name: str) -> dict[str, list[float]]:
    defaults = EmbeddingSettings()
    settings = EmbeddingSettings(model=os.getenv("EMBEDDING_MODEL", defaults.model))
    provider, label = provider_for(provider_name)
    label = label or settings.model
    cache_path = HERE / ".cache" / f"{provider_name}-{settings.model}.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    out, new = {}, 0
    for text in texts:
        key = hashlib.sha256(text.encode()).hexdigest()
        if key not in cache:
            try:
                cache[key] = embed(text, provider, settings)
            except EmbeddingError as error:
                sys.exit(f"Embedding failed: {error.args[0] if error.args else error}")
            new += 1
        out[text] = cache[key]
    cache_path.parent.mkdir(exist_ok=True)
    cache_path.write_text(json.dumps(cache))
    print(f"{label}: {len(texts)} texts, {new} new embedding calls")
    return out, label


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def shown(ranking: list[tuple[str, float]], threshold: float) -> list[tuple[str, float]]:
    return [pair for pair in ranking if pair[1] >= threshold][:LIMIT]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--provider", choices=("openai", "words"), default="openai")
    parser.add_argument("--threshold", type=float, default=PRODUCTION_THRESHOLD)
    args = parser.parse_args()

    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    lost, found = cases["lost"], cases["found"]
    texts = {r["id"]: approval_text(r) for r in lost + found}
    unusable = [rid for rid, text in texts.items() if not text]
    if unusable:
        print(f"No safe approval text (cannot be approved): {', '.join(unusable)}")
    vectors, label = vectors_for(sorted({t for t in texts.values() if t}), args.provider)

    rows = []
    for report in lost:
        if not texts[report["id"]]:
            continue
        mine = vectors[texts[report["id"]]]
        ranking = sorted(
            ((f["id"], cosine(mine, vectors[texts[f["id"]]])) for f in found if texts[f["id"]]),
            key=lambda pair: (-pair[1], pair[0]),
        )
        rows.append({"report": report, "ranking": ranking})

    matched = [r for r in rows if r["report"]["match"]]
    unmatched = [r for r in rows if not r["report"]["match"]]
    for row in matched:
        ids = [fid for fid, _ in row["ranking"]]
        row["rank"] = ids.index(row["report"]["match"]) + 1
        row["score"] = row["ranking"][row["rank"] - 1][1]
        row["best_wrong"] = next(p for p in row["ranking"] if p[0] != row["report"]["match"])

    def stats(threshold: float) -> dict:
        found_rate = sum(
            r["report"]["match"] in [fid for fid, _ in shown(r["ranking"], threshold)]
            for r in matched
        )
        first = sum(
            bool(s := shown(r["ranking"], threshold)) and s[0][0] == r["report"]["match"]
            for r in matched
        )
        wrong = [
            sum(fid != r["report"]["match"] for fid, _ in shown(r["ranking"], threshold))
            for r in rows
        ]
        noisy = sum(bool(shown(r["ranking"], threshold)) for r in unmatched)
        return {
            "found": found_rate, "first": first,
            "wrong": sum(wrong) / len(wrong), "noisy": noisy,
        }

    n = len(matched)
    top1 = sum(r["rank"] == 1 for r in matched)
    top3 = sum(r["rank"] <= 3 for r in matched)
    mrr = sum(1 / r["rank"] for r in matched) / n
    true_scores = sorted(r["score"] for r in matched)
    wrong_best = sorted(r["best_wrong"][1] for r in matched)
    at = stats(args.threshold)

    def pct(k: int, total: int = n) -> str:
        return f"{k}/{total} ({100 * k / total:.0f}%)"

    lines = [
        f"# Matching accuracy: {label}",
        "",
        f"{len(lost)} synthetic lost reports ({n} whose item was handed in, "
        f"{len(unmatched)} whose item never was) against {len(found)} found items, "
        "including look-alike decoys. Scores are cosine similarity on the approval "
        "text, exactly as `campus.rank_candidates` computes them.",
        "",
        "## Ranking quality (ignoring the cut-off)",
        "",
        f"- True item ranked 1st: **{pct(top1)}**",
        f"- True item in the top 3: **{pct(top3)}**",
        f"- Mean reciprocal rank: **{mrr:.2f}** (1.00 = always first)",
        f"- True-match scores: lowest {true_scores[0]:.2f}, median "
        f"{true_scores[n // 2]:.2f}, highest {true_scores[-1]:.2f}",
        f"- Best wrong item per report: median {wrong_best[n // 2]:.2f}, "
        f"highest {wrong_best[-1]:.2f}",
        "",
        f"## What an officer sees at the cut-off of {args.threshold:.2f}",
        "",
        f"- True item appears in Match review: **{pct(at['found'])}**",
        f"- True item is the first candidate: **{pct(at['first'])}**",
        f"- Wrong candidates per lost report: **{at['wrong']:.1f}** on average",
        f"- Never-handed-in reports that still get candidates: "
        f"**{pct(at['noisy'], len(unmatched))}**",
        "",
        "## Other cut-offs",
        "",
        "| Cut-off | True item shown | Shown first | Wrong per report | No-match reports with candidates |",
        "|---|---|---|---|---|",
    ]
    for threshold in SWEEP:
        s = stats(threshold)
        mark = " (production)" if abs(threshold - PRODUCTION_THRESHOLD) < 1e-9 else ""
        lines.append(
            f"| {threshold:.2f}{mark} | {pct(s['found'])} | {pct(s['first'])} | "
            f"{s['wrong']:.1f} | {pct(s['noisy'], len(unmatched))} |"
        )
    lines += [
        "",
        "## Each lost report",
        "",
        "| Lost | True item | Rank | Score | Best wrong item | Words the privacy filter removed |",
        "|---|---|---|---|---|---|",
    ]
    for row in matched:
        r = row["report"]
        fid, fscore = row["best_wrong"]
        flag = "" if row["score"] >= args.threshold else " ✗"
        lines.append(
            f"| {r['id']} | {r['match']} | {row['rank']} | {row['score']:.2f}{flag} | "
            f"{fid} {fscore:.2f} | {', '.join(dropped_words(r, texts[r['id']])) or '–'} |"
        )
    for row in unmatched:
        r = row["report"]
        fid, fscore = row["ranking"][0]
        lines.append(
            f"| {r['id']} | none | – | – | {fid} {fscore:.2f} | "
            f"{', '.join(dropped_words(r, texts[r['id']])) or '–'} |"
        )
    lines += [
        "",
        f"✗ = score below {args.threshold:.2f}, so the officer never sees the true item. "
        "Removed words are compared with the description and attributes the owner "
        "entered; the filter drops runs of capitalised words as likely names.",
    ]
    report = "\n".join(lines) + "\n"
    out = HERE / ("report.md" if args.provider == "openai" else f"report-{args.provider}.md")
    out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()
