"""AES-256-GCM with PBKDF2-SHA256 (600k iterations). Browser decrypts with WebCrypto using the same parameters."""
import base64, json, os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

ITER = 600_000
# Fixed per-bundle salts (public). A fixed salt lets a browser remember the derived key across builds instead of the
# passphrase. It does not weaken a strong passphrase: PBKDF2 600k still applies to every guess.
SALTS = {"shared": bytes.fromhex("6a2f9c41d8e07b53a1c6f0e94d27b8a3"), "personal": bytes.fromhex("e13b7d05c9a4f2681db0e5c73a9f4b26")}


def encrypt(obj, passphrase, bundle="shared"):
    salt, iv = SALTS[bundle], os.urandom(12)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITER).derive(passphrase.encode())
    ct = AESGCM(key).encrypt(iv, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode(), None)
    b = lambda x: base64.b64encode(x).decode()
    return {"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITER, "salt": b(salt), "iv": b(iv), "ct": b(ct)}
