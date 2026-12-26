PY ?= .venv/bin/python
MODEL ?= offline
K ?= 3
RUN_DIR ?= runs/work
setup:            ## create the environment
	python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
test:             ## tests, no key needed
	$(PY) -m pytest -q
week:             ## run the four simulated weeks: make week MODEL=gemini
	MODEL=$(MODEL) $(PY) -m operator_agent.week "$(RUN_DIR)"
evals:            ## every case K times, before and after the fixes: make evals MODEL=gemini
	MODEL=$(MODEL) $(PY) evals/run.py -k $(K)
split:            ## measure the lead agent: with and without the triage step
	MODEL=$(MODEL) $(PY) evals/run.py -k $(K) --versions before after single_agent
docs:             ## write OFFER, RULES, RESULTS, AUTONOMY and FAILURES from the registry and the last run
	$(PY) -m operator_agent.report "$(RUN_DIR)"
verify-evidence:  ## verify the archived submission without modifying it
	$(PY) -m evals.verify_evidence
stress:           ## 500 random hostile market weeks
	SEED_TO=500 $(PY) -m pytest -q tests/test_market_stress.py
check-gemini:     ## one call to Gemini: does the key work, and is there quota left?
	@$(PY) -m operator_agent.check_gemini
serve:            ## connect to Sim Hours by relay and answer the operator contract; leave it running
	$(PY) -m operator_agent.frontdoor
all: week split docs test
.PHONY: setup test week evals split docs verify-evidence stress check-gemini serve all
