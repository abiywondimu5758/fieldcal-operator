PY ?= .venv/bin/python
MODEL ?= offline
K ?= 3
setup:            ## create the environment
	python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
test:             ## tests, no key needed
	$(PY) -m pytest -q
week:             ## run the four simulated weeks: make week MODEL=gemini
	MODEL=$(MODEL) $(PY) -m operator_agent.week runs/latest
evals:            ## every case K times, before and after the fixes: make evals MODEL=gemini
	MODEL=$(MODEL) $(PY) evals/run.py -k $(K)
split:            ## measure the lead agent: with and without the triage step
	MODEL=$(MODEL) $(PY) evals/run.py -k $(K) --versions before after single_agent
docs:             ## write OFFER, RULES, RESULTS, AUTONOMY and FAILURES from the registry and the last run
	$(PY) -m operator_agent.report runs/latest
stress:           ## 500 random hostile market weeks
	SEED_TO=500 $(PY) -m pytest -q tests/test_market_stress.py
serve:            ## connect to Sim Hours by relay and answer the operator contract; leave it running
	$(PY) -m operator_agent.frontdoor
all: week split docs test
.PHONY: setup test week evals split docs stress serve all
