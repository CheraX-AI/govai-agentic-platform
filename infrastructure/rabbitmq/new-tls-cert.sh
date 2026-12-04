#!/usr/bin/env bash
# Issues the broker's TLS certificate from an existing CA into ./tls.
set -euo pipefail

CA_CERT="${1:?CA certificate (ca.pem) required}"
CA_KEY="${2:?CA private key (ca-key.pem) required}"
OUT="${3:-$(cd "$(dirname "$0")" && pwd)/tls}"

mkdir -p "$OUT"
umask 077

openssl req -quiet -new -newkey rsa:3072 -nodes \
    -keyout "$OUT/rabbitmq-key.pem" \
    -subj "/CN=govai-rabbitmq" \
    -out "$OUT/rabbitmq.csr"

# Clients connect by loopback IP, localhost or the Compose service name.
printf '%s\n' \
    "subjectAltName=IP:127.0.0.1,DNS:localhost,DNS:rabbitmq,DNS:govai-rabbitmq" \
    "extendedKeyUsage=serverAuth" \
    "keyUsage=digitalSignature,keyEncipherment" \
    "basicConstraints=CA:FALSE" > "$OUT/rabbitmq.ext"

openssl x509 -req -in "$OUT/rabbitmq.csr" \
    -CA "$CA_CERT" -CAkey "$CA_KEY" \
    -set_serial "0x$(openssl rand -hex 16)" -days 825 -sha256 \
    -extfile "$OUT/rabbitmq.ext" \
    -out "$OUT/rabbitmq-cert.pem"

cp "$CA_CERT" "$OUT/ca.pem"
rm -f "$OUT/rabbitmq.csr" "$OUT/rabbitmq.ext"
chmod 644 "$OUT/rabbitmq-cert.pem" "$OUT/ca.pem"
openssl verify -CAfile "$OUT/ca.pem" "$OUT/rabbitmq-cert.pem"
echo "Certificate ready in $OUT. On Linux run: sudo chown -R 999:999 $OUT"
