PYTHON ?= python
DOCKER ?= docker
IMAGE ?= yubi-bondengine:1.0.0

.PHONY: install run test bench ui docker-run clean

install:
	$(PYTHON) -m pip install --require-hashes -r requirements.lock
	$(PYTHON) -m pip install --no-deps --no-build-isolation -e .

run: install
	$(PYTHON) -m bondengine.runner

test:
	$(PYTHON) -m pytest --cov=bondengine --cov-report=term-missing

bench:
	$(PYTHON) -m benchmarks.run_benchmarks

ui:
	$(PYTHON) -m pip install --require-hashes -r requirements-ui.lock
	$(PYTHON) -m pip install --no-deps --no-build-isolation -e .
	$(PYTHON) -m streamlit run src/bondengine/ui/app.py --server.address=127.0.0.1

docker-run:
	$(DOCKER) build -t $(IMAGE) .
	$(DOCKER) run --rm -v "$(CURDIR)/output:/app/output" $(IMAGE)

clean:
	$(PYTHON) -c "from pathlib import Path; p=Path('output'); [f.unlink() for f in p.iterdir() if f.is_file() and f.name != '.gitkeep']"
