.PHONY: help install dev test lint format clean docker-up docker-down

help:
	@echo "BIXOHEROAI Makefile"
	@echo ""
	@echo "Available commands:"
	@echo "  make install    - Install dependencies"
	@echo "  make dev       - Run development server"
	@echo "  make test      - Run tests"
	@echo "  make lint      - Run linters"
	@echo "  make format    - Format code"
	@echo "  make clean     - Clean cache files"
	@echo "  make docker-up - Start Docker services"
	@echo "  make docker-down - Stop Docker services"

install:
	pip install -e .

dev:
	uvicorn main:app --reload

test:
	pytest tests/

lint:
	ruff check .
	mypy .

format:
	black .
	ruff format .

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	find . -type f -name "*.pyo" -delete
	rm -rf .pytest_cache
	rm -rf .mypy_cache

docker-up:
	docker-compose up -d

docker-down:
	docker-compose down