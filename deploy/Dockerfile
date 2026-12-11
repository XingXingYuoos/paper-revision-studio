FROM python:3.12-slim

WORKDIR /app
COPY . /app

# SECURITY NOTICE:
# HOST=0.0.0.0 is required inside the container namespace so Docker port forwarding works.
# By default, server.py still restricts HTTP Host headers strictly to loopback hosts
# (127.0.0.1, localhost, [::1]) to defend against DNS rebinding.
# This app has NO built-in authentication. ALWAYS bind the host side to loopback:
#   docker run -p 127.0.0.1:18092:18092 ... (or use deploy/docker-compose.yml).
# If accessed through an authenticated reverse proxy, explicitly set ALLOWED_HOSTS=<your-domain>.
ENV PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=18092

EXPOSE 18092

CMD ["python3", "-u", "server.py"]
