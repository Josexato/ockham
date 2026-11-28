# El servicio Ockham. Imagen chica, sin compilar nada, y corriendo como un usuario sin privilegios.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY pyproject.toml ./
COPY ockham ./ockham
# El «secreto» opcional ca es un certificado raíz adicional, para armar la imagen detrás de un proxy que inspecciona
# el tráfico. En un servidor normal no se pasa y no cambia nada.
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install . && useradd --system --no-create-home ockham

COPY recetas /recetas
USER ockham
EXPOSE 8080
# La bandera --factory hace que el servidor llame a ockham.app.crear() al arrancar.
CMD ["uvicorn", "--factory", "ockham.app:crear", "--host", "0.0.0.0", "--port", "8080", "--no-server-header"]
