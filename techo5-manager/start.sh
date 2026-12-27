#!/command/with-contenv sh
# The S6 base image starts CMD with a minimal environment.
# with-contenv loads the container variables (SUPERVISOR_TOKEN, TZ) first.
exec python3 /app/server.py
