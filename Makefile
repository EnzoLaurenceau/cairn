PY ?= python

.PHONY: test demo export

test:
	$(PY) -m pytest tests/ -x -q

# Regenerates the committed store in data/cairn-store/
demo:
	$(PY) -m cairn demo

export:
	$(PY) -m cairn export
