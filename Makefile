# Shortcuts for common commands
PY ?= .venv/bin/python
DATE ?= $(shell python3 -c "from datetime import date,timedelta;d=date.today()-timedelta(1);d-=timedelta(max(0,d.weekday()-4));print(d)")

.PHONY: help setup test lint fmt run-local report peek download backfill clean

help:            ## list the shortcuts
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-12s %s\n", $$1, $$2}'

setup:           ## create .venv and install the dev tools (pytest, ruff)
	python3 -m venv .venv
	.venv/bin/pip install -r requirements-dev.txt

test:            ## run the unit tests (no internet or AWS needed)
	$(PY) -m pytest -q

lint:            ## the same checks CI runs on every pull request
	.venv/bin/ruff check . && .venv/bin/ruff format --check .

fmt:             ## auto-fix formatting and import order
	.venv/bin/ruff format . && .venv/bin/ruff check --fix .

run-local:       ## fetch one day from the SEC into ./data   (make run-local DATE=2026-11-20)
	$(PY) scripts/run_local.py --date $(DATE)

report:          ## build reports/trades.csv and reports/report.md from ./data
	$(PY) scripts/build_report.py data

peek:            ## print the trades for one day             (make peek DATE=2026-11-20)
	$(PY) scripts/peek_form4.py data/raw/source=sec_form4/filing_date=$(DATE)/ticker=*/*.xml

download:        ## copy what the Lambda collected from S3 into ./data
	scripts/download_from_s3.sh

backfill:        ## invoke the deployed Lambda for the last 30 weekdays
	scripts/backfill.sh 30

clean:           ## delete downloaded data and reports
	rm -rf data reports

