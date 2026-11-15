FROM ollama/ollama:0.32.6@sha256:b88c73ace3e115f8ec53dc8761ae1c0aabfa675406e3681786b98757ce050f42
RUN useradd --uid 10001 --create-home --home-dir /home/ollama ollama
USER ollama
