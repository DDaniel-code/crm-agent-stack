.PHONY: install install-llm bootstrap demo api ui test test-all lint eval docker-up

install:
	python -m pip install -r requirements.txt

# Adds the optional local-LLM providers (Ollama).
install-llm:
	python -m pip install --pre -c constraints.txt -e ".[dev,ui,llm]"

bootstrap:
	python -m scripts.bootstrap

# One process: the console with the API built in.
demo:
	streamlit run app/ui/streamlit_app.py

api:
	uvicorn app.api.main:app --reload

ui:
	API_URL=http://localhost:8000 streamlit run app/ui/streamlit_app.py

# Fast: unit and smoke tests.
test:
	python -m scripts.bootstrap --rows 350 --max-iter 1000
	pytest -q

# Everything on the rule-based path: integration tests and the golden-case evaluation.
test-all:
	python -m scripts.bootstrap --rows 350 --max-iter 1000
	AGENT_PROVIDER=deterministic RETRIEVAL_BACKEND=lexical pytest -q -m ""
	AGENT_PROVIDER=deterministic RETRIEVAL_BACKEND=lexical python -m scripts.run_evaluation

lint:
	ruff check .

eval:
	python -m scripts.run_evaluation

docker-up:
	docker compose up --build
