PY ?= python3

.PHONY: test mutants verify selftest regen

test:
	$(PY) -m unittest discover -s tests -p "test_*.py"

mutants:
	$(PY) -I mutants.py

verify:
	$(PY) -I verify.py

selftest: mutants

regen:
	$(PY) -I make_fixtures.py
