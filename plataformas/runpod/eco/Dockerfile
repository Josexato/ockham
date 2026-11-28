# Imagen del endpoint de prueba «eco-gpu». Se arma desde la carpeta plataformas/runpod:
#   docker build -f eco/Dockerfile -t USUARIO/ockham-eco:1 .
# No necesita GPU: sirve un endpoint de CPU, el más barato.
FROM python:3.12-slim
RUN pip install --no-cache-dir runpod
WORKDIR /app
COPY ockham_pod.py eco/eco.py eco/handler.py ./
CMD ["python", "-u", "handler.py"]
