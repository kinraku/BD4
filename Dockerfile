FROM ubuntu:26.10
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y python3-full python3-pip libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /work

COPY requirements.txt /work/
RUN pip3 install --no-cache-dir -r requirements.txt --break-system-packages

COPY app.py index.html /work/
COPY static /work/static/

CMD ["python3", "app.py"]
