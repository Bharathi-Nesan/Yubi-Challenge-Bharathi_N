FROM python:3.11.9-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
EXPOSE 8501

COPY requirements.lock requirements-ui.lock pyproject.toml ./
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.lock
ARG INSTALL_UI=false
RUN if [ "$INSTALL_UI" = "true" ]; then \
      python -m pip install --no-cache-dir --require-hashes -r requirements-ui.lock; \
    fi

COPY src ./src
COPY data ./data
COPY tests ./tests
COPY benchmarks ./benchmarks
COPY output/.gitkeep ./output/.gitkeep
RUN python -m pip install --no-cache-dir --no-deps --no-build-isolation .

CMD ["python", "-m", "bondengine.runner"]
