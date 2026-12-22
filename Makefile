PYTHON ?= python3
VENV   := .venv
PY     := $(VENV)/bin/python

.PHONY: setup run extract explain samples test eval clean

$(PY):
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install -q --upgrade pip
	$(PY) -m pip install -q -e '.[dev]'

setup: $(PY) ## create .venv and install

## The one to use by hand: every step, live, plus a field table and a summary. JSON goes to outputs/.
## make run                          all samples, with the LLM from .env
## make run FILE=samples/CO-04.pdf   one document (a folder works too)
## make run ARGS=--no-llm            no model at all; JSON goes to outputs/no-llm/
run: $(PY)
	@$(PY) -m co_extract.run $(ARGS) "$(or $(FILE),samples)"

## Print the JSON for one document: make extract FILE=samples/CO-01.pdf [ARGS="--explain" or "--no-llm"]
extract: $(PY)
	@test -n "$(FILE)" || (echo "usage: make extract FILE=<path to .pdf or .txt> [ARGS=--explain]" >&2; exit 2)
	@$(PY) -m co_extract $(ARGS) "$(FILE)"

## How each field was decided, without calling an LLM: make explain FILE=samples/CO-04.pdf
explain: $(PY)
	@test -n "$(FILE)" || (echo "usage: make explain FILE=<path>" >&2; exit 2)
	@$(PY) -m co_extract --no-llm --explain "$(FILE)" > /dev/null

## Re-run every sample and write outputs/<name>.json (needs LLM_API_KEY)
samples: $(PY)
	@for f in samples/*.pdf; do \
		n=$$(basename $$f .pdf); echo "→ $$n" >&2; \
		$(PY) -m co_extract "$$f" > outputs/$$n.json || exit 1; \
	done

test: $(PY)
	$(PY) -m pytest -q

## Compare committed outputs with the hand-checked expected values
eval: $(PY)
	@$(PY) -m co_extract.evaluate

clean:
	rm -rf $(VENV) .pytest_cache src/*.egg-info
