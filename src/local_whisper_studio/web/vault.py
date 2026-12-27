"""Private server credentials. Keep the key separate from exported profile files."""
import os
from pathlib import Path

from cryptography.fernet import Fernet


class Vault:
    def __init__(self, base: Path, store):
        key = base / ".studio-key"
        self.store = store
        with store.connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS secrets (name TEXT PRIMARY KEY, value BLOB)")
            if not key.exists():
                if db.execute("SELECT 1 FROM secrets LIMIT 1").fetchone():
                    raise RuntimeError("Restore the missing Studio server key.")
                fd = os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(Fernet.generate_key())
        self.cipher = Fernet(key.read_bytes())

    def get(self, key):
        with self.store.connection() as db:
            row = db.execute("SELECT value FROM secrets WHERE name=?", (key,)).fetchone()
        return self.cipher.decrypt(row[0]).decode() if row else ""

    def save(self, key, value):
        with self.store.connection() as db:
            db.execute("INSERT OR REPLACE INTO secrets VALUES (?, ?)",
                       (key, self.cipher.encrypt(value.encode())))

    def remove(self, key):
        with self.store.connection() as db:
            db.execute("DELETE FROM secrets WHERE name=?", (key,))
