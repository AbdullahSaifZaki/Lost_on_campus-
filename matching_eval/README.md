# Matching accuracy check

Measures how well candidate matching ranks the true found item for a lost report.
It uses the app's own approval text (`embedding_text`), the real embedding call
(`text-embedding-3-small`, 1536 dimensions) and the same score as
`campus.rank_candidates` (cosine similarity, cut-off 0.70, at most 20 candidates).
No database, Auth0 or server is needed, because ranking depends only on those.

`cases.json` holds 29 synthetic lost reports and 42 found items: true pairs, look-alike
decoys, Turkish reports, vague reports and lost items that were never handed in.
Add cases there to test more. Never put real people's data in it.

## Run with the real model

In PowerShell, from the repository root. Set the key only in your own terminal and
don't paste it anywhere else. It lasts until you close the window.

```powershell
$k = Read-Host -AsSecureString "OpenAI key"; $env:OPENAI_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($k))
```

```powershell
$env:PYTHONIOENCODING = "utf-8"; .\.venv\Scripts\python.exe -m matching_eval.run
```

About 70 short texts are embedded, which costs well under one cent. Results go to
`matching_eval/report.md`. Vectors are cached in `matching_eval/.cache`, so reruns
are free.

## Run offline

`--provider words` uses the demo build's word-overlap vectors instead (the ones
the `campus-demo` server uses), and writes `report-words.md`.

## Reading the report

- **Ranking quality**: would the true item be at the top if there were no cut-off?
- **At the cut-off**: what the officer actually sees. A true item scoring below 0.70
  never appears in Match review.
- **Other cut-offs**: the trade-off between finding true items and showing wrong ones.
- **Words removed**: the privacy filter drops runs of capitalised words as likely
  names, which can remove brands or models such as "Hydro Flask" or "MacBook Air".
