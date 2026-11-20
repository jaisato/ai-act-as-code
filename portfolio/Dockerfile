FROM nginx:1.31-alpine3.23@sha256:54f2a904c251d5a34adf545a72d32515a15e08418dae0266e23be2e18c66fefa
COPY portfolio/nginx.conf /etc/nginx/nginx.conf
COPY portfolio/index.html /portfolio/index.html
COPY docs/evaluations/reference-classifier.json /portfolio/evidence/reference.json
COPY docs/evaluations/phase4/layout.json /portfolio/evidence/layout.json
COPY docs/evaluations/phase3/native-docker-drill.json /portfolio/evidence/archive.json
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["/usr/sbin/nginx"]
CMD ["-g", "daemon off;"]
