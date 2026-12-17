# The submitted agent

The agent as it was released for the competition (v3.4). **Kept as a record, with its known defects. Do not use it.** A full run needs the challenge data, the media catalog and paid model calls, and none of these is included. See [the original submission](../docs/ORIGINAL_SUBMISSION.md).

Copied from commit `7e6914cb8a2701e71ccb2ce779d7b9fe5e9c6fed` of the private working repository. Files are byte-identical unless marked.

**Changed:** `agent/test_core.py`. Example sentences from challenge requests were paraphrased, and four tests that need the organizer’s data were removed.

**Left out:**

- `agent/test_evidence.py`: runs on the challenge data
- `agent/test_review.py`: quotes released answers
- `agent/test_recovery.py`: runs on the challenge data
- `evaluation/test_evaluator.py`: runs on the sample answers of the organizer
- `evaluation/test_production.py`: runs on the challenge data
- `agent/media_catalog.json`: describes the organizer’s images and videos
- `research/booking_rules.py`: reads the challenge data and quotes it, so the baseline reader `agent/phrase_reader.py` does not run here
- `evaluation/evaluation.md`: one verdict per challenge request
- `evaluation/usage_report.md`: generated with the run
- `README.md`: contains account details, replaced

| File | SHA-256 of the original |
|---|---|
| `.env.example` | `17cb2e43c36ca26b137bd9de46a8e2f63df5b730f5b1ea523a45e367acc9212d` |
| `agent/__init__.py` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `agent/comparisons.py` | `8a7ade2d6977239d8b6a739d5019bd85ed5b9d4578dd3c4a53100c7b46de0946` |
| `agent/dossier.py` | `8932b041b1a2a0e0a5714d33055ff99c80a275672a6efa679905a11783648c7b` |
| `agent/evidence.py` | `43e01a41425c0e4231d3859b90f37972aca9d5470353e5b02f151079224d4669` |
| `agent/gemini_reader.py` | `88b17cb601d6ab40c6a4eb3a8911d42b3804e5c88eb2896ea55227c494416b60` |
| `agent/media.py` | `bcc38291c3d7363fcb6d4e42ec44fb51b0e7658d35df8e200f4e4d0223f5d6a6` |
| `agent/models.py` | `349356a9c3c4e652f3a95a476f3dee97db896825c4ec9b171ae73f48242c1f3a` |
| `agent/output.py` | `ba0cfe8c3c171ec0d5027b1c9e154f9f11099375527b562de23ed9cdacc0ad77` |
| `agent/phrase_reader.py` | `d01bfaa1c8b651dd6d8e6320359811e62e570a35e5fabe0c946a1969491632ba` |
| `agent/plan.py` | `4ab6531986a2e65948752ae21ebadced9b3f5df211b15ccaa33d52e3ce30fec2` |
| `agent/readers.py` | `eea3559459ae037ff5a4e501712acd087a2780ac3da8a754689efc3ebe984ce2` |
| `agent/reading_guide.md` | `4c3d51ea278e90e013492da8f26a71f9d06aaf123927af6d0a699cd6b2265ab2` |
| `agent/review.py` | `c8ca319930d4035b44eb07de7daf69f8fb902667f08e82fe3036a13adc89f0e6` |
| `agent/rules.py` | `223d13490840c41b2dc44f54463817c35af1d65c67dc5480889560c60afca2b2` |
| `agent/slots.py` | `f84662eeb92720d502cedca76c6dfb53cd7e392a8984b3338939e0650b68d526` |
| `agent/test_core.py` (changed) | `ff81e14e6598736968b15c940753548e7f5633d027d45b4d895662e488d16a30` |
| `agent/textparts.py` | `ffbb15a2df273d027a74228e35a979a6a8b6da014a75a08fec2efb14ee7f1e06` |
| `agent/writer.py` | `2255c268e637007acd62d6e90fb4cdbd656d162af60021d38c533c8232ab3c31` |
| `agent/writing_guide.md` | `69c362ad786eaa28f47fdb96b18388552a924f6464d848ced26cc6df9b442e5a` |
| `evaluation/checks.py` | `5a2ff05c43395b8a38f6030c16b845a27ded6ba0c8bf2b74961b1686a578b11e` |
| `evaluation/contract.py` | `f94b24f7921baf4aee4ad529ee0ad90fb8e8d25256aa5240da2491aed4e1d213` |
| `evaluation/main.py` | `8bae350170c95dbe794c844650d2ea335f66d5860eb7f22ee5a761c59dfdc29a` |
| `evaluation/usage.py` | `16984e055b86b971048c02badb3508c36320cdbe89afe101b62999fedda1947e` |
| `main.py` | `df6ca8f24046a085ec00466ab6230238323f37ee3640e05db8caa9cb8087a815` |
| `recover.py` | `ebd5b3726619c900353fdefb3078244bd92b1caf27bd0b450c77f7bd4dd24dd4` |
| `requirements.txt` | `a6332963735140856f517bd8de860573484b232e7fcabd941925cac7feb3519f` |
