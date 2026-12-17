"""Independent evaluator. It reads the request and the raw records itself and treats the agent's answer and trace as things to check.

Nothing here imports the agent. The only shared code is the row contract in evaluation/contract.py and the optimizer package.
docs/rehabilitation/EVALUATOR.md describes the design and its limits."""
