FROM python:3.11-slim

# Hugging Face Spaces runs containers as uid 1000; give it the app directory so
# the live evaluation can write output/.
RUN useradd -m -u 1000 user
WORKDIR /app
RUN chown user /app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user . .
USER user

ENV PORT=7860
EXPOSE 7860
CMD ["sh", "-c", "uvicorn src.api.main:app --host 0.0.0.0 --port ${PORT}"]
