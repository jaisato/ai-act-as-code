"""Small bounded encrypted PostgreSQL dump, intended for the synthetic deployment."""

import argparse
import os
import sys
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"AAC-PGDUMP-AESGCM-v1\n"
MAX_DUMP = 64 * 1024 * 1024
NONCE_LENGTH = 12


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["encrypt", "decrypt"])
    parser.add_argument("--key-file", type=Path, required=True)
    args = parser.parse_args()
    try:
        key = args.key_file.read_bytes()
        if len(key) != 32:
            raise ValueError("invalid_backup_key")
        cipher = AESGCM(key)
        overhead = len(MAGIC) + NONCE_LENGTH + 16
        data = sys.stdin.buffer.read(MAX_DUMP + overhead + 1)
        if args.mode == "encrypt":
            if len(data) > MAX_DUMP or not data.startswith(b"PGDMP"):
                raise ValueError("backup_dump_invalid_or_too_large")
            nonce = os.urandom(NONCE_LENGTH)
            sys.stdout.buffer.write(MAGIC + nonce + cipher.encrypt(nonce, data, MAGIC))
        else:
            if len(data) > MAX_DUMP + overhead or not data.startswith(MAGIC):
                raise ValueError("backup_archive_invalid_or_too_large")
            nonce_offset = len(MAGIC) + NONCE_LENGTH
            plaintext = cipher.decrypt(data[len(MAGIC) : nonce_offset], data[nonce_offset:], MAGIC)
            if not plaintext.startswith(b"PGDMP"):
                raise ValueError("backup_plaintext_invalid")
            sys.stdout.buffer.write(plaintext)
    except (InvalidTag, ValueError, OSError):
        raise SystemExit("Backup stream rejected. Check key, format and integrity.") from None


if __name__ == "__main__":
    main()
