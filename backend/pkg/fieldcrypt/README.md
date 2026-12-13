# fieldcrypt

Shared Go package that seals small values with AES-256-GCM under a rotatable key ring.

- Sealed format: `key_id (1 byte) || nonce (12) || ciphertext || tag (16)`.
- `AAD(parts...)` binds a value to its place (table, column, owner), so a copied value does not open elsewhere.
- `ParseRing(currentKey, currentID, oldKeys)` reads base64 keys, IDs 1-255 and `id:base64` old keys; old keys still open values, new seals use the current key.
- Errors are generic and never hold values or key material.
