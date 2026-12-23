FROM python:3.12-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY services/rag/requirements.txt services/rag/requirements.txt
# CPU build: the default one adds several GB of GPU libraries
RUN pip install --no-cache-dir torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r services/rag/requirements.txt

# Pre-download the embedding model so containers start fast
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

COPY services/__init__.py services/__init__.py
COPY services/shared/ services/shared/
COPY services/rag/ services/rag/
COPY pyproject.toml .

EXPOSE 8002

CMD ["uvicorn", "services.rag.app:app", "--host", "0.0.0.0", "--port", "8002"]
