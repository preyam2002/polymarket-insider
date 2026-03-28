FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    cmake \
    g++ \
    git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN cmake -B build -DCMAKE_BUILD_TYPE=Release && \
    cmake --build build --config Release && \
    cp build/detector /usr/local/bin/

ENV PYTHONUNBUFFERED=1

CMD ["python", "main.py", "--help"]
