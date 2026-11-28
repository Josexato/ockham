# Endpoint serverless de video2mesh. Parte de la imagen que ya se usa a mano en los Pods y le agrega el handler.
# Se arma desde la carpeta plataformas/runpod, en una máquina que pueda bajar la imagen privada:
#   docker build -f video2mesh/Dockerfile -t ghcr.io/josexato/video2mesh-ockham:0.1.3-1 .
#
# SIN PROBAR: no se pudo armar fuera de la máquina de su autor. Si la imagen base instala Python de otra forma
# (un entorno virtual, por ejemplo), hay que ajustar la línea de pip.
FROM ghcr.io/josexato/video2mesh:0.1.3
RUN python3 -m pip install --no-cache-dir --break-system-packages runpod
WORKDIR /ockham
COPY ockham_pod.py video2mesh/trabajo.py video2mesh/handler.py ./
# Reemplaza el arranque de la imagen base (SSH y esperar) por el handler.
ENTRYPOINT []
CMD ["python3", "-u", "handler.py"]
