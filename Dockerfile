# Imagen endurecida para Google Cloud Run — Market Watch AI Voice (Power BI + Gemini)
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MPLBACKEND=Agg \
    PORT=8080

# Usuario no-root dedicado (principio de mínimo privilegio)
RUN groupadd --system appgroup && useradd --system --gid appgroup --create-home appuser

WORKDIR /app

# Dependencias de sistema mínimas para compilación/renderizado seguro
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Copiar código y artefactos no sensibles (secretos excluidos por .dockerignore)
COPY --chown=appuser:appgroup .streamlit /app/.streamlit
COPY --chown=appuser:appgroup 02_schema_extraido /app/02_schema_extraido
COPY --chown=appuser:appgroup 03_config/catalogo_ciiu_limpio.csv /app/03_config/catalogo_ciiu_limpio.csv
COPY --chown=appuser:appgroup 03_config/diccionario_semantico.json /app/03_config/diccionario_semantico.json
COPY --chown=appuser:appgroup 03_conector_powerbi.py 04_motor_voz_gemini.py 05_app_marketwatch.py 06_exportador_informes.py 07_seguridad_blindaje.py /app/

RUN mkdir -p /app/logs && chown -R appuser:appgroup /app

USER appuser

EXPOSE 8080

CMD ["sh", "-c", "python -m streamlit run 05_app_marketwatch.py --server.port=${PORT:-8080} --server.address=0.0.0.0"]
