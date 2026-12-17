# The rebuilt agent and its evaluator

| Folder | Content |
|---|---|
| `agent/` | The agent, with the new inference client and an optional exact path |
| `optimizer/` | Exact solver, verifier and independent references |
| `evaluation/` | The submitted evaluator, unchanged |
| `evaluator/` | The new evaluator, frozen before the final validation |
| `calibration/` | Session harness, metrics, criteria, freeze files and results |

The old solver is still the default. The exact path has never run with a live model. `validate.py` keeps the private paths of the original machine because its hash is part of the freeze.

Copied from commit `f106b7d94a6eeed2e94bd446693736d49c1f60e1` of the private working repository. Files are byte-identical unless marked.

**Changed:** `agent/test_core.py`, `calibration/test_calibration.py`. Example sentences from challenge requests were paraphrased, and four tests that need the organizer’s data were removed.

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
| `agent/allocate.py` | `fb21cc093a520ea86c0f06eb278151af6c69b77b94bf769e7a1da7589dd6b165` |
| `agent/comparisons.py` | `8a7ade2d6977239d8b6a739d5019bd85ed5b9d4578dd3c4a53100c7b46de0946` |
| `agent/dossier.py` | `8932b041b1a2a0e0a5714d33055ff99c80a275672a6efa679905a11783648c7b` |
| `agent/evidence.py` | `43e01a41425c0e4231d3859b90f37972aca9d5470353e5b02f151079224d4669` |
| `agent/gemini_reader.py` | `88b17cb601d6ab40c6a4eb3a8911d42b3804e5c88eb2896ea55227c494416b60` |
| `agent/media.py` | `bcc38291c3d7363fcb6d4e42ec44fb51b0e7658d35df8e200f4e4d0223f5d6a6` |
| `agent/models.py` | `938cff0432a9d2d511f8d4acfc7ffda59ab49d78389ec134092fc3cb77453979` |
| `agent/output.py` | `208fb96944c313850e9fa1ef288c4b563d7d1590f94b490f4ce91bf13682435b` |
| `agent/phrase_reader.py` | `d01bfaa1c8b651dd6d8e6320359811e62e570a35e5fabe0c946a1969491632ba` |
| `agent/plan.py` | `4ab6531986a2e65948752ae21ebadced9b3f5df211b15ccaa33d52e3ce30fec2` |
| `agent/readers.py` | `eea3559459ae037ff5a4e501712acd087a2780ac3da8a754689efc3ebe984ce2` |
| `agent/reading_guide.md` | `4c3d51ea278e90e013492da8f26a71f9d06aaf123927af6d0a699cd6b2265ab2` |
| `agent/reliability.py` | `243c3c6c57998b2c8ebd906bfe40d72fe08c83d5688bb9b84b233f751db9197a` |
| `agent/review.py` | `38fc6be1d1e30ac9bb005015ef70f67f82326643a65e636f8443ed11c5129c4d` |
| `agent/rules.py` | `223d13490840c41b2dc44f54463817c35af1d65c67dc5480889560c60afca2b2` |
| `agent/slots.py` | `f84662eeb92720d502cedca76c6dfb53cd7e392a8984b3338939e0650b68d526` |
| `agent/test_allocate.py` | `af052a5e033df8fcbcbc6f57661e58ee502042abd0115be337124d0b4145376f` |
| `agent/test_core.py` (changed) | `ff81e14e6598736968b15c940753548e7f5633d027d45b4d895662e488d16a30` |
| `agent/test_reliability.py` | `7b9f1bd170ac070c88407d7726749932111563dd5bcd95b2cec24a64a178c1d5` |
| `agent/textparts.py` | `ffbb15a2df273d027a74228e35a979a6a8b6da014a75a08fec2efb14ee7f1e06` |
| `agent/writer.py` | `3ba7ca85fe2278db6abfd96a89d4eefa682ae2c7d27ffdaa3405c084eded2ae2` |
| `agent/writing_guide.md` | `69c362ad786eaa28f47fdb96b18388552a924f6464d848ced26cc6df9b442e5a` |
| `calibration/__init__.py` | `481a5e4e7936a6b385f415f19186e350d71dcb802519e5344400389bde7c51f0` |
| `calibration/baseline.json` | `cf97763bd679ab40e254c6a0a3795086119f557aaaf865bf771d624c1a3d71cc` |
| `calibration/cases.py` | `27f36b713941c9e1d04c354a057f246a9b4d13b8e37263cb8ede7ce7ed4105cc` |
| `calibration/development.py` | `803a9a8e06fb8c8cffeda9db24b4c6c0d6c78cc395ff00bccfd3557210c8fea7` |
| `calibration/final_freeze.json` | `b67600c996bcd9e7f8fa2c0a9efb84effe91f3cf1a46c3bf259f6924db993071` |
| `calibration/final_result.json` | `47b284dcac648368feeee9b3034408ee0d4282b890f09b170f913d0aa0f25330` |
| `calibration/instructions.py` | `bf0223de6aeb0a5a0d7fd5773d08d5f205a080dae42090b4f6b60efc96257af4` |
| `calibration/metrics.py` | `e6747f2b80acbc3f4c483e9e7aec38c6e3d83edefc6b6581e6e4db35f9ac8621` |
| `calibration/mock.py` | `986c88d53b99a384cf736c99c2e2141afdd4c5f3d9c61dcc85df19414d347f14` |
| `calibration/origins.py` | `0eb97a3f5b30e80c126df2b00203dccd14183c58103acfecc29987d9b723a88e` |
| `calibration/pilot_baseline.json` | `546416bea1a24d25e3eea5df419d1adb87151dee8e82ffe750ca36359249cee1` |
| `calibration/pilot_review.json` | `7d382b1082b534c456fe43bb8599d48edf191e088bbe851e63c7af7adc4c8dc8` |
| `calibration/run.py` | `d3e13033c3ee1e78b63e753aa7afc0a425ef2b05ff4b58cc80cc61e3eb65018f` |
| `calibration/sensitivity.py` | `9d20c743ebd585decb192f64a2aa454a743f7df8c22f8ef947a3124ba72006d5` |
| `calibration/sessions.py` | `0f5566d5b6982c8fa6b71e69276e79efe34718dbb8896acf4f19f614f14bf53a` |
| `calibration/test_calibration.py` (changed) | `d05cc3e6ae3580f6d17569992a0a61d6f25a37839b7d4ed31bc138f2603d8e2f` |
| `calibration/test_sessions.py` | `e2c9bff81b367db2dbc168139730c09ea31d7f63f768e9f20c9857bb049f377a` |
| `calibration/trial_result.json` | `88d89f3b0041ec1ebe28082f7a1a78400ddd2693e5ef8bd5bff11c900e32ac1f` |
| `calibration/typed.py` | `bf04c9fbe506b9b6f763919670fe9e67aebe8ae5d2084b7582b73de1138af388` |
| `calibration/validation_artifacts.json` | `93b1f078db381416a929b5194263970ef5ffa3d9c9cefa0b166e5e1b8f8aa2ad` |
| `evaluation/checks.py` | `5a2ff05c43395b8a38f6030c16b845a27ded6ba0c8bf2b74961b1686a578b11e` |
| `evaluation/contract.py` | `f94b24f7921baf4aee4ad529ee0ad90fb8e8d25256aa5240da2491aed4e1d213` |
| `evaluation/main.py` | `8bae350170c95dbe794c844650d2ea335f66d5860eb7f22ee5a761c59dfdc29a` |
| `evaluation/usage.py` | `16984e055b86b971048c02badb3508c36320cdbe89afe101b62999fedda1947e` |
| `evaluator/__init__.py` | `9efc929482207b9cf4772f517872582c6654d1ef1f75c8a638db7d53211f2f87` |
| `evaluator/__main__.py` | `ada7c4574b4e42b57d26892d1c70b888edb8dc9af867c343ac5912dc8c48546f` |
| `evaluator/checks.py` | `03eb0623892b8c48cf85fb7bc99e7b475403cd8c8d62473014322ffd317a349d` |
| `evaluator/claims.py` | `97c384b377c44edb78128f33cec1c23901635672eb10a28b3c2df100704cea29` |
| `evaluator/compare.py` | `d7ce1186415383c219d7466866cd01fcd6a00c654586f77c21d3cd1f3ad05b61` |
| `evaluator/evaluate.py` | `258013fee89a5c28bd4f939706bbcecd98e399177227b3ac090339e08cef8989` |
| `evaluator/fixtures.py` | `ef07febf7f129c71f3802723413e82ada93d567a9d4d10fc29c919ef65fac0db` |
| `evaluator/formulate.py` | `3e3e7fe3bf5d0d935be6123f378cc4bcb0981b638292077e9af420d24dd61b6d` |
| `evaluator/judge.py` | `a722df4225bb9ad448968f6de0ec62d697c24133df9bbaaa406f406459e8266d` |
| `evaluator/publish.py` | `0a5c13db0d868c32a6a2e82f17975a02a82aea62c384532d73cc875e9aa4b1fe` |
| `evaluator/reading.py` | `f6aac6a9ea78914f2bbdfc3aeeda917e5002aa60714d3ba7d4249452c1f795f2` |
| `evaluator/recorded/demo.json` | `755b358eb8599f829c59801a20ab98bbc3ca124a21f8037a2e1c51419652408a` |
| `evaluator/records.py` | `4490886973004f5c7c983d4b84ddc2e3765736cbb760a8578f7e8bbaaf64798c` |
| `evaluator/requirements.py` | `017008dce6462b34150e993311cde13b946a67e136eeb11187a3725923d74cb0` |
| `evaluator/schema.py` | `abf05f9b657045a843ba8cde42d26bbdfb99e9f3e2de7a11e01bb66620eca45f` |
| `evaluator/semantic.py` | `ec7774d01230413301176a067a0dcf81a170477079fe39bc3f53093bef809a69` |
| `evaluator/test_corrections.py` | `3a4837e0fdd7cc6a5fc2bf97b717638244d78e73446b0c796b521c2c4d953e5d` |
| `evaluator/test_evaluator.py` | `107444708fe74db8e5534759ee3db54a6594e6e37480032f075d3ab7097ca7ea` |
| `evaluator/unseen.py` | `c75d29aeed09b8e91fd6d1b7f1596fd455b0211b9f60b7ea31759591d31b9275` |
| `experiment/__init__.py` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `experiment/outage_replay.py` | `b8b72c2a6e737eed11a55fb94a5d335fc8740ec34beca60a7d8ac56aefb309a0` |
| `experiment/planted_faults.py` | `4b07fd3eb864b502d07c00eb75ff7f081f10e660c865828701a27a815aa719dd` |
| `flash_pilot.py` | `62dca46555ee13b77f20b03ced20488fbf6857066961869487c6a7e421b30c1e` |
| `main.py` | `b1bb8ac7682ef43af21b081ff3e7f7ab614d4d79b4440c1234d20f5c8df81701` |
| `optimizer/__init__.py` | `5dba18681fd014fa0c15a62408950f4722869f16e47958a9762ad7874d1cb21f` |
| `optimizer/adapter.py` | `babb43ddb03d7efe92084129588cb1efc4a47df92a13fe4d5ad33f2ebccfd78b` |
| `optimizer/at_scale.py` | `20464a4382e4305bfdb826fad2c72e9aafee23f42559e5274c19d3f8abaeaf7b` |
| `optimizer/benchmark.py` | `8574a9d880bec33be3ba72fbbd72cbe3782bd66835b9d0ebd908c689a60ac359` |
| `optimizer/fixtures.py` | `e085bcf145cceb87140442c39179498b0a5a5faf88162fb39e88a3f545346b4b` |
| `optimizer/model.py` | `d714da6b4316d9cc6722dc864ce9faa6649bedf8d9da7fb9f87a33f305b606fb` |
| `optimizer/oracle.py` | `42933f4fa1c7b5bf719f929db11c9fc9bb0c63be505d09417290797f80f043f7` |
| `optimizer/program.py` | `115be4c1193ad105a2d9b9c34830d94116d778b0640538b7f70e168118fbee24` |
| `optimizer/referee.py` | `ecec7033ce7135abd1f847a25383c85541f21f25c41862995615721868dae928` |
| `optimizer/search.py` | `938345528e3cda79e1d31295e6710bc9d44de1cc6bc3939dff84255641b4be32` |
| `optimizer/solve.py` | `68b611a71a38218376dcccdf4d7a00df66faaed026d8cc38de485d813d0fb33e` |
| `optimizer/test_adversarial.py` | `1991d8b8ce339559d1eb23da69ef60b5b4e5dea7bd9f6f555eeea0cdd71c2c9b` |
| `optimizer/test_optimizer.py` | `c3827f69cc58e054a2cecb719fb38ee5ede2948c310dc2212f0bf30b57303408` |
| `optimizer/verify.py` | `2ee642246fe01e85ff04c5d3d5ac185978586c15cdf5eb77d2831e9741b6bf40` |
| `optimizer/walkthrough.py` | `3b7183ca6bc0c5bf4c1c852353cfa6e943baa98fced7332f040b375630ed0e87` |
| `pilot_review.py` | `e03446d00a3c2a7c5768be916497d5db570cc264c3557041194f1029a3e2f5c4` |
| `recover.py` | `7f3e5b8b35edbbd46acc0e3ad0535e1407dfb215abfb15a9a2d270e8b022fd14` |
| `requirements.txt` | `a6332963735140856f517bd8de860573484b232e7fcabd941925cac7feb3519f` |
| `test_flash_pilot.py` | `672c79fafdbb57f290c53de406ed7ca7906ca7385d11b2edc06ab45a73778c90` |
| `test_validate.py` | `7c332fe10901cfbf5d6eac8f1ab7c8d3a5381848b3c38deed3e7377897068c1a` |
| `validate.py` | `8931aa653893791762b3d748ebf1fe8671e4468db64e572507ce40a807e0691e` |
