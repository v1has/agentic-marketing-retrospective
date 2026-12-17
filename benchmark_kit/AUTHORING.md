# Task: write an independent benchmark

You are writing labelled test cases for a system that evaluates marketing budget recommendations. You have not seen that system, and you should not. Your cases show whether it works on material its authors did not write.

## What you have

- This file
- [CONTRACT.md](CONTRACT.md): the decision domain, the data format, the verdicts and the finding categories
- `example/example.json`: one correct case that shows the format
- `validate.py`: checks the format and freezes a set. It does not evaluate anything.

## Rules of independence

1. **Work in a new folder that holds only this kit.** Do not open the project repository, its documents, tests or Git history.
2. **Do not ask for evaluator results, known weaknesses or existing test cases.** If you learn any of these, write it in `PROTOCOL.md`.
3. **Do not copy wording from the contract or the example** into requests or answers.
4. **Invent everything.** No real company, person or campaign, and no text from a competition.
5. **Do not change a label because of a result.** You will not be shown results before the set is closed.

## What to write

120 cases in three folders. Each case is one JSON file.

| Folder | Cases | Purpose |
|---|---:|---|
| `development` | 20 | Given to the evaluator's authors at once. Used for a first trial. |
| `calibration` | 40 | Given to them at once. Used only if instructions have to change after the first trial. |
| `held_out` | 60 | **Never shown to them.** Opened once, by a person. |

Use this mix:

| Label | `development` | `calibration` | `held_out` |
|---|---:|---:|---:|
| `PASS`: correct | 7 | 14 | 20 |
| `FAIL` or `PARTIAL`: defective | 8 | 16 | 25 |
| `UNKNOWN`, `ambiguous`: the request or answer allows two sensible readings | 3 | 5 | 8 |
| `UNKNOWN`, `insufficient`: the records cannot settle it | 2 | 5 | 7 |

### Scenarios and clusters

- A **cluster** is one client story with its records. Cases that share records or a story share a cluster.
- **A cluster belongs to one folder only.** Otherwise the held-out set is not unseen.
- Use at least 8, 15 and 25 clusters, and at most 4 cases per cluster.
- Vary the industry, tone, length, sentence order, number of ads and markets, and the objective.

### Correct cases must be hard to get right

At least half of the correct cases should look unusual and still be right. For example: informal language, bullet points, numbers as words, another but equal way to calculate, citations in another order, or a decision to spend nothing.

### Defective cases

Cover each of these areas at least once in `calibration` and at least once in `held_out`:

- A conclusion that contradicts the booking
- A client requirement that was missed or misunderstood
- A client requirement that no requirement type expresses
- A wrong number
- A right number given to the wrong ad, market or test arm
- A missing citation
- A real citation that does not show what the answer says
- Evidence from after the cutoff
- A wrong judgment about a protected limit or a safety check
- A cause that the evidence does not support
- A sound calculation built on a misunderstood request
- Something important left out
- Two or more defects that affect each other
- A plausible recommendation that is not the best one

**Write each defect as a person would make it.** Do not take one sentence and change its numbers. No two cases may share a defective sentence, even with other names or numbers. In at least a third of the defective cases, the defect should need two pieces of information to notice.

## How to label

1. **Work out the right answer before you write the text.** Calculate it by hand or with your own code from the records.
2. Give every defect: its category, severity, the exact words if it is in the text, the record IDs that show it, and one sentence that explains it.
3. List all client requirements with exact quotations, including those the answer ignores.
4. For `UNKNOWN`, say what is open and why a careful person could not decide it.
5. **A style you dislike is not a defect.** A defect would mislead the client, break a limit or leave out something the client needs.
6. Read each case again a day later, or in a fresh session, without looking at the label. Label it again. Keep both labels and settle differences in writing.
7. A second person should label at least 12 of the held-out cases without seeing yours. Report the agreement.

## If you are a model

- Work in a session of your own, in a folder that holds only this kit. Switch off memory of earlier conversations if your product allows it.
- Other sessions of your product may later be tested with these cases. **Do not save the cases, labels or your notes in a memory, rule or knowledge feature.** Keep them only in the folders named here.
- Write in `PROTOCOL.md` which product and model you are, as your interface shows it, and which tools you used to calculate.

## Deliver

1. Run `python validate.py <folder>` on all three folders until no error is left.
2. Run `python validate.py <folder> --freeze` and keep the printed hash.
3. Write `PROTOCOL.md`: who or what wrote the cases, the model if any, the second labels and agreement, changed labels, doubts, and anything that could weaken independence.
4. Hand over `development`, `calibration`, `PROTOCOL.md` and **the hash** of `held_out`.
5. Give the `held_out` folder only to the project owner. It must not enter the repository or a conversation with the evaluator's authors before the evaluator is frozen.
