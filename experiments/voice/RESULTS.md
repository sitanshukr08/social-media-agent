# Local voice quality results

Keep the current Studio voice default. Across eight unseen prompts for each of four CMU ARCTIC speakers, baseline retrieval was 27/32 and pooled enrollment was 25/32. The verifier identified every genuine recording correctly. It assigned five of eight synthesized baseline SLT clips and seven of eight pooled SLT clips to CLB. All other synthesized speakers scored 8/8 for both recipes. Both had 10 Whisper word errors in 300 words.

The development gate selected no eligible challenger. The frozen exploratory comparison was pooled enrollment, the highest-margin alternative. The test and replicate used the same speakers on different, previously unused utterances. The research corpus, installed models and evaluator identities are in the [reproduction guide](README.md). The [decision receipt](selection.json) records the development-score digest before held-out generation.

## Development diagnostics

- Using a different four-utterance enrollment, joining both enrollments, and matching a stock carrier's pitch all left development retrieval at 10/12. Both SLT (186 Hz) and CLB (182 Hz) matched the incumbent stock voice. The other two speakers matched a different carrier.
- Four genuine gallery utterances per speaker were combined six ways, including centroids and all leave-one-out centroids. The same two development SLT trials went to CLB on every construction. Every genuine trial retrieved correctly across all six.
- For SLT and CLB, a single qualifying recording (3.17 and 3.61 seconds respectively) was compared with four recordings (11.24 and 12.51 seconds). On each of three synthesis seeds, both reference lengths retrieved SLT on 1/3 prompts and CLB on 3/3. These repetitions share prompts.
- Increasing source-to-target embedding strength to 1.25 or 1.50 on identical carrier spectra left retrieval at 10/12 and SLT at 1/3. Both alternatives had 4/100 word errors versus 3/100 for their own seed-matched baseline. The preregistered confirmation gate failed.
- SpeechT5 retrieved all four speakers on all 12 prompts. Its 8/100 word errors exceeded the baseline's 2/100. Two renders yielded a Whisper transcript of “Eileen Stubble” for “Eileen's double.” Median real-time factor was 2.56 versus 1.84 for the primary development baseline. SpeechT5 did not qualify for an unseen trial under its prespecified gate. [Architecture and weights](SPEECHT5.md)

## Interpretation and review

Rank is a four-way closed-set proxy. Margin is the intended speaker's cosine score minus the highest of three impostor scores. Single-speaker stock audio is counted against each of four targets per prompt in the carrier-control table. Each prompt has one distinct stock recording for that carrier. F0 and pitch-span errors compare the candidate with the speaker's genuine reading of that sentence.

Primary comparisons pair speaker and sentence. The generator seeded once per split, and each recipe consumed a different portion of the random stream. Small score differences therefore combine enrollment and generation variability. Within a split, each real or stock control appears only once per target in the table. RTF divides generation wall time by generated audio duration. Concurrent CPU load varied across splits. These timings do not establish a speed advantage.

The primary development baseline's two word errors were plural-possessive transcription differences on “promoter's.” Held-out errors include “Pierre's” transcribed as “pier's” or “peers'.” ASR scoring alone cannot distinguish pronunciation defects from spelling effects.

Each held-out set includes eight anonymous listening panels, one fixed prompt and one hard baseline example for each speaker. Each panel contains a separate reference voice, genuine target, same-text genuine impostor, incumbent and challenger. A third private packet compares SpeechT5 and the baseline on development. All copies use the same mono PCM format and loudness target. No human listening ratings were supplied.

## Measured trials

| Set | Recipe | Retrieval | SLT | CLB | Word errors | Median margin | RTF |
|---|---|---:|---:|---:|---:|---:|---:|
| dev | baseline | 10/12 | 1/3 | 3/3 | 2/100 | +0.1609 | 1.84 |
| dev | enroll_b | 10/12 | 1/3 | 3/3 | 5/100 | +0.1433 | 1.70 |
| dev | matched | 10/12 | 1/3 | 3/3 | 4/100 | +0.1124 | 2.08 |
| dev | pooled | 10/12 | 1/3 | 3/3 | 4/100 | +0.1583 | 1.80 |
| test | baseline | 14/16 | 2/4 | 4/4 | 8/136 | +0.1378 | 2.21 |
| test | pooled | 12/16 | 0/4 | 4/4 | 8/136 | +0.1525 | 2.14 |
| replicate | baseline | 13/16 | 1/4 | 4/4 | 2/164 | +0.1362 | 0.99 |
| replicate | pooled | 13/16 | 1/4 | 4/4 | 2/164 | +0.1336 | 0.94 |

| Set | Control | Retrieval | Word errors | Median margin |
|---|---|---:|---:|---:|
| dev | real | 12/12 | 2/100 | +0.2381 |
| dev | carrier | 3/12 | 0/100 | -0.0479 |
| test | real | 16/16 | 1/136 | +0.2407 |
| test | carrier | 4/16 | 8/136 | -0.0640 |
| replicate | real | 16/16 | 2/164 | +0.2115 |
| replicate | carrier | 4/16 | 0/164 | -0.0529 |

| Set | Recipe | BDL margin | CLB margin | RMS margin | SLT margin |
|---|---|---:|---:|---:|---:|
| dev | baseline | +0.1461 | +0.1815 | +0.1636 | -0.0395 |
| dev | pooled | +0.1274 | +0.1862 | +0.1937 | -0.0474 |
| test | baseline | +0.1213 | +0.1470 | +0.2336 | +0.0004 |
| test | pooled | +0.1259 | +0.1722 | +0.2325 | -0.0182 |
| replicate | baseline | +0.1492 | +0.1187 | +0.2192 | -0.0163 |
| replicate | pooled | +0.1308 | +0.1399 | +0.2234 | -0.0137 |

| Set | Recipe | Absolute F0 error, Hz | Absolute pitch-span error, semitones | Absolute duration error, s |
|---|---|---:|---:|---:|
| dev | baseline | 5.6 | 2.41 | 0.205 |
| dev | enroll_b | 5.9 | 0.98 | 0.205 |
| dev | matched | 5.6 | 1.09 | 0.495 |
| dev | pooled | 5.5 | 1.55 | 0.205 |
| test | baseline | 4.0 | 1.51 | 0.247 |
| test | pooled | 5.0 | 2.17 | 0.247 |
| replicate | baseline | 4.0 | 1.33 | 0.324 |
| replicate | pooled | 3.3 | 1.49 | 0.324 |
