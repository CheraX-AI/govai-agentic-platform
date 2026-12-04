#!/usr/bin/env bash
# Generates .env credentials and .env.definitions.json (bash port of setup.ps1).
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"

python3 - "$DIR" <<'PY'
import base64, hashlib, json, os, re, secrets, sys

root = sys.argv[1]
env_path = os.path.join(root, ".env")
defs_path = os.path.join(root, ".env.definitions.json")

# Preserve the credentials when setup is run again.
if not os.path.exists(env_path):
    lines = [
        "RABBITMQ_ADMIN_USER=govai_admin",
        f"RABBITMQ_ADMIN_PASSWORD={secrets.token_hex(32)}",
        "RABBITMQ_PUBLISHER_USER=govai_auth",
        f"RABBITMQ_PUBLISHER_PASSWORD={secrets.token_hex(32)}",
        "RABBITMQ_CONSUMER_USER=govai_notifications",
        f"RABBITMQ_CONSUMER_PASSWORD={secrets.token_hex(32)}",
        "RABBITMQ_VHOST=govai",
    ]
    fd = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

values = {}
with open(env_path, encoding="utf-8-sig") as f:
    for line in f:
        m = re.match(r"^([A-Z_]+)=(.*)$", line.rstrip("\r\n"))
        if m:
            values[m.group(1)] = m.group(2)

if values.get("RABBITMQ_VHOST") != "govai":
    sys.exit("This topology requires RABBITMQ_VHOST=govai.")

# RabbitMQ expects a four-byte salt followed by the SHA-256 digest.
def password_hash(password):
    salt = secrets.token_bytes(4)
    return base64.b64encode(salt + hashlib.sha256(salt + password.encode()).digest()).decode()

with open(os.path.join(root, "definitions.json"), encoding="utf-8-sig") as f:
    topology = json.load(f)

users, permissions = [], []
for role in ("ADMIN", "PUBLISHER", "CONSUMER"):
    name = values.get(f"RABBITMQ_{role}_USER")
    password = values.get(f"RABBITMQ_{role}_PASSWORD")
    if not name or not password or password == "generated_locally":
        sys.exit(f"Missing credentials for {role}.")
    tags, configure, write, read = [], "^$", "^notifications$", "^$"
    if role == "ADMIN":
        tags, configure, write, read = ["administrator"], ".*", ".*", ".*"
    elif role == "CONSUMER":
        write = r"^notifications(\.retry|\.dead)?$"
        read = r"^notifications\.(account|security)\.v1$"
    users.append({"name": name, "password_hash": password_hash(password),
                  "hashing_algorithm": "rabbit_password_hashing_sha256", "tags": tags})
    permissions.append({"user": name, "vhost": "govai",
                        "configure": configure, "write": write, "read": read})

topology["users"] = users
topology["permissions"] = permissions

# Salted hashes only; the broker (uid 999) must be able to read this file.
with open(defs_path, "w", newline="\n") as f:
    json.dump(topology, f, indent=2)
os.chmod(defs_path, 0o644)
print("RabbitMQ credentials and startup definitions are ready.")
PY
