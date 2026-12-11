# Relate by Neo4j Hackathon — Submission Checklist

Summarized from https://relate.devpost.com/ and https://relate.devpost.com/rules (read Dec 2, 2026). The official pages win if anything here disagrees.

## Key dates (PST)

| Date | What happens |
| --- | --- |
| Nov 11, 2026, 6:00 PM | Submission period opened; project work must start on or after this |
| **Dec 11, 2026, 6:00 PM** | **Deadline** — submission can be edited until then |
| Dec 12–16 | Judging |
| Dec 17 | Winners announced |

## Theme

"Context, connected": show how connected data helps agents, apps or people find and use the relationships that matter.

## Scoring (100 points)

| Criterion | Points | How Doubletake earns it |
| --- | --- | --- |
| Relate and connected context | 30 | 12 provider files in one `graph.rl`; duplicates are found as two paths to one service; agent uses it over MCP |
| Functionality and completeness | 25 | All nine core questions work end to end (`make demo`, one test each) |
| Usefulness | 20 | Dollar amounts found per year; with/without-graph comparison in the video |
| Documentation and reproducibility | 15 | README + `make graph` from a clean clone; every perk has `source_url` + `as_of` |
| Creativity | 10 | Cancel ripple, "Am I covered?", paste-a-benefits-guide moment |

## Devpost submission

- [ ] Project title
- [ ] Description: what it does, why it's useful, the use case, and what connects to what
- [ ] Link to the public GitHub repo
- [ ] Demo video, 2 minutes max (1–2 minutes recommended)
- [ ] Optional screenshots
- [ ] Statement of the Relate capabilities, third-party tools and AI tools used (describe significant AI use)

## GitHub repo

- [ ] Public, and stays public through the winner announcement
- [ ] Topic `relate` added (required); `relate-neo4j-hackathon` too (recommended)
- [ ] Open-source license chosen (MIT or Apache-2.0 encouraged)
- [ ] Persistent Relate store committed (`graph.rl`) so judges can inspect it
- [ ] Working code with Relate actually running (prompt-only entries are not considered)
- [ ] No real API keys or tokens committed

## README must include

- [ ] How the project uses Relate, and why
- [ ] Storage mode (in memory / directory / single file) and the reason for it
- [ ] What the graph models
- [ ] Setup and run steps a judge can follow
- [ ] Where the data lives in the repo
- [ ] For any paid service (LLM, embeddings API): provider, model, and where the judge enters their own key
- [ ] Disclosure of any earlier code or open-source libraries reused

## Video

- [ ] Made by you (filming, editing, graphics)
- [ ] Permission for any third-party music or images
- [ ] Viewable without logging in or paying (e.g. public YouTube or unlisted link)
- [ ] Shows key-dependent features working, since judges may not set up keys

## Things that get an entry disqualified

- Late, incomplete or non-compliant submission
- Missing `relate` repo tag (if not fixed after notice)
- Collecting personal data without consent — Doubletake stores only which products a (synthetic) person holds; no account numbers, balances or identifiers
- Using the Relate logo in a way that implies Neo4j endorses the project
