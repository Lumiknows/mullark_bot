FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml .
COPY bot/ bot/
COPY prompts/ prompts/
COPY config/ config/
COPY templates/ templates/

RUN pip install --no-cache-dir .

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "bot.main"]
