FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .
EXPOSE 9700
CMD ["sh", "-c", "test -n \"$AAP_A2A_BEARER_TOKEN\" || { echo \"Set AAP_A2A_BEARER_TOKEN before exposing AAP from a container.\" >&2; exit 1; }; exec aap serve --host 0.0.0.0 --port 9700 --allow-remote"]
