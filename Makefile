PY ?= python3

.PHONY: test mutants verify selftest

test:
	$(PY) -m unittest discover -s tests -p "test_*.py"

mutants:
	$(PY) -I mutants.py

verify:
	$(PY) -I verify.py

selftest: mutants
