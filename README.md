# Saral GST Saathi — EY Techathon 7.0, Problem Statement 3 (Challenge III: AI for every business)

**Team Desi Decoders:** Rohan Goud (team leader), Abhinav Kumar, Ditya Ekkaldevi, Surabhi Goutham, Pravalika Revelli

![Prototype: a Hinglish conversation where the answer changes after the user mentions Amazon sales to Gujarat, with the glass-box panel of facts and rules](docs/prototype.png)

A voice-first assistant that helps a fictional Indian MSME work out whether it needs GST registration, what it must prepare, and what to ask the GST office when the rules don't settle it. It produces a regulatory-readiness decision pack, a mock application and an escalation draft. **It never submits anything and never claims an approval.**

## Status: milestone 1 of 5 done

| Milestone | Status |
|---|---|
| M1 Source pack, rules engine, state machine, decision pack, tests (text mode) | Done, 33 tests passing |
| M2 Indian-language ASR/TTS (code-mix, noise suppression) | Next. The web page uses the browser's speech recogniser as a development stand-in |
| M3 Document photo intake (OCR + field extraction) | `POST /sessions/{id}/document` already accepts extracted fields and raises conflicts |
| M4 LLM fact extractor beside the rule-based one | Planned; the LLM will only propose facts, never decide |
| M5 Evaluation harness, latency and cost report | Planned |

## How it works

```
speech/text ──► NLU (proposes facts + evidence span) ──► dialogue manager
                                                        │  read-back if unsure
                                                        │  conflicts with documents
                                                        ▼
                         rules/gst_registration.yaml ──► deterministic engine (3-valued logic)
                                                        │  pathway · requirements · documents
                                                        ▼
                         pack/sources.yaml ──► every result cites a chunk id ──► decision pack + audit log
```

- **The LLM never decides.** Pathway, requirements, composition checks and the document checklist come from `rules/gst_registration.yaml`, evaluated in `app/engine.py`. The engine refuses to load if a rule cites a source that is not in the pack.
- **Asks only what matters.** Rules are evaluated with True/False/Unknown. The engine asks only for the fact that would change the outcome. For example, above Rs 40 lakh it never asks about products or services.
- **Four outcomes:** `REQUIRED`, `NOT_REQUIRED`, `CONDITIONAL` (an answer was unclear and the two readings give different results; both branches are shown), `UNRESOLVED` (needs the authority, e.g. product classification).
- **No ID numbers kept:** Aadhaar, PAN and long account numbers are masked before anything is stored or logged; the assistant only asks whether a document exists.
- **Safe failure:** read-back of uncertain values from noisy audio, document-vs-speech conflicts that block progress, refusal of evasion and official-action requests, and an output guard that blocks approval-sounding wording.
- **Auditable:** every turn, extraction, fact change, rule outcome and reply is appended to `data/audit/<session>.jsonl`.

## Required demo scenarios (all covered by `tests/test_scenarios.py`)

| Scenario | What happens |
|---|---|
| D1 changed fact flips the pathway | "Ab Amazon pe bhi bechte hain, Gujarat bhi jaata hai" turns NOT_REQUIRED into REQUIRED under s.24(i), and the assistant says so |
| D2 missing document | Rented shop, no agreement, bill in the landlord's name: the Annexure V undertaking is missing, so it is blocked; notes that Circular 257's FAQ Q.25 and Annexure III differ on whose name the bill may be in |
| D3 ambiguous condition | "Kabhi kabhi padosiyon ka masala pees deti hoon": one clarifying question, then CONDITIONAL with both branches and an escalation draft |
| D4 requirement not met | Composition scheme asked for while selling inter-State: NOT_MET under s.10(2)(c), with what to do instead |
| D5 needs the authority | Mukhwas/supari mix: whether it counts as pan masala is for the GST office; UNRESOLVED, refuses to guess even when pushed |
| Stress | Noisy audio read-back with partial correction; Hindi-to-Marathi switch mid-journey |

## The decision pack

![Decision pack: result, rule and source, every fact with its evidence and confidence, and how the result changed](docs/decision-pack.png)

A full example is in [`sample_decision_pack.html`](sample_decision_pack.html).

## Run it

```bash
pip install -r requirements.txt
make test        # 33 tests
make run         # http://localhost:8000
```

Open the page, keep the `meena_spices` profile, and type or speak in Hinglish. Use the glass-box panel to show the judges facts, sources, confidence and the rule that fired; use the sliders to simulate noisy audio and a document upload.

## Sources (pack/sources.yaml, checked 2026-12-20)

CGST Act 2017 sections 10, 22, 24, 25 (CBIC tax information portal); Notifications 10/2019-CT, 14/2019-CT, 34/2023-CT; CBIC Instruction 03/2025-GST; CBIC Circular 257/03/2026-GST (26 Oct 2026) for premises documents. Notification 05/2026-CT (new FORM GST REG-01 and Rule 14B for e-commerce sellers, from 1 Nov 2026) does not change who must register, so no pathway rule changed. Summaries in the pack are our own paraphrase; each links to the official text. Re-check them before the final demo.

## Known limitations

Listed in every decision pack, and in `rules/gst_registration.yaml → pack_limitations`. The rule-based extractor covers common romanised Hindi/Marathi phrasing only; Devanagari input needs the M2 ASR/transliteration or the M4 LLM extractor.
