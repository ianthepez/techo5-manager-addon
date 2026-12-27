ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache python3

WORKDIR /app
COPY app /app

ENV PYTHONUNBUFFERED=1
CMD [ "python3", "/app/server.py" ]
