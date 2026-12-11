# Koiné reference hub — grammar + compiled tokens + glass renderer.
FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY compile_tokens.py .
COPY spec/ ./spec/
COPY patois/ ./patois/
COPY vue/ ./vue/
COPY app/ ./app/
# Compile les tokens (couche 1 YAML -> CSS vars). Rebuild = re-skin sans toucher au reste.
RUN python compile_tokens.py
WORKDIR /srv/app
EXPOSE 5090
CMD ["gunicorn", "-b", "0.0.0.0:5090", "-w", "2", "--timeout", "30", "app:app"]
