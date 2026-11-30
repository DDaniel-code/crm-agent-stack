.PHONY: install etl test lint

install:
	python -m pip install -r requirements.txt

etl:
	python -m scripts.run_etl

test:
	pytest -q

lint:
	ruff check .
