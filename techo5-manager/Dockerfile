ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache python3

WORKDIR /app
COPY app /app
COPY start.sh /start.sh
RUN chmod a+x /start.sh

ENV PYTHONUNBUFFERED=1
CMD [ "/start.sh" ]
