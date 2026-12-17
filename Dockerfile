# Serves the MCP server over Streamable HTTP. The image contains the built artifacts of the source projects, so run
# `make artifacts` first. No agent, no API key and no network access are needed at run time.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY pyproject.toml config.yaml LICENSE ./
COPY src ./src
COPY vendor ./vendor
RUN pip install --no-cache-dir --no-deps -e . && useradd --create-home app
USER app
ENV MPLCONFIGDIR=/tmp/matplotlib PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
CMD ["python", "-m", "risk_mcp.server", "--transport", "http", "--host", "0.0.0.0"]
