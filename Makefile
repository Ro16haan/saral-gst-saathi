.PHONY: run test
run:
	uvicorn app.api:app --reload --port 8000
test:
	python -m pytest -q
