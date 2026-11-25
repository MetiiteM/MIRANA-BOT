"""Stream a passphrase-protected Mirana transfer archive."""

import base64
import binascii
import sys
from secrets import token_bytes
from tempfile import TemporaryFile
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from app.core.errors import InvalidOperation

MAGIC = b"MIRANA-MOVE\x01"
SALT_SIZE = 16
NONCE_SIZE = 12
TAG_SIZE = 16
CHUNK_SIZE = 1024 * 1024


def _key(passphrase: bytes, salt: bytes) -> bytes:
    if not 12 <= len(passphrase) <= 1024:
        raise InvalidOperation("Enter a transfer passphrase of at least 12 bytes.")
    return Scrypt(salt=salt, length=32, n=2**16, r=8, p=1).derive(passphrase)


def seal(source: BinaryIO, target: BinaryIO, passphrase: bytes) -> None:
    salt, nonce = token_bytes(SALT_SIZE), token_bytes(NONCE_SIZE)
    header = MAGIC + salt + nonce
    cipher = Cipher(algorithms.AES(_key(passphrase, salt)), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(header)
    target.write(header)
    while data := source.read(CHUNK_SIZE):
        target.write(cipher.update(data))
    target.write(cipher.finalize() + cipher.tag)


def unseal(source: BinaryIO, target: BinaryIO, passphrase: bytes) -> None:
    header = source.read(len(MAGIC) + SALT_SIZE + NONCE_SIZE)
    if len(header) != len(MAGIC) + SALT_SIZE + NONCE_SIZE or not header.startswith(MAGIC):
        raise InvalidOperation("This is not a Mirana move archive.")
    salt, nonce = header[len(MAGIC) : -NONCE_SIZE], header[-NONCE_SIZE:]
    cipher = Cipher(algorithms.AES(_key(passphrase, salt)), modes.GCM(nonce)).decryptor()
    cipher.authenticate_additional_data(header)
    # Authenticate the entire archive before passing any plaintext to the host.
    with TemporaryFile() as verified:
        tail = b""
        while chunk := source.read(CHUNK_SIZE):
            data = tail + chunk
            if len(data) > TAG_SIZE:
                verified.write(cipher.update(data[:-TAG_SIZE]))
                tail = data[-TAG_SIZE:]
            else:
                tail = data
        if len(tail) != TAG_SIZE:
            raise InvalidOperation("The Mirana move archive is incomplete.")
        try:
            verified.write(cipher.finalize_with_tag(tail))
        except InvalidTag:
            raise InvalidOperation(
                "The archive passphrase is incorrect or the file has changed."
            ) from None
        verified.seek(0)
        while data := verified.read(CHUNK_SIZE):
            target.write(data)


def main() -> int:
    try:
        if sys.argv[1:] not in (["seal"], ["unseal"]):
            raise InvalidOperation("Select seal or unseal.")
        line = sys.stdin.buffer.readline(2049)
        if not line.endswith(b"\n"):
            raise InvalidOperation("The transfer passphrase is missing.")
        passphrase = base64.b64decode(line.rstrip(b"\n"), validate=True)
        operation = seal if sys.argv[1] == "seal" else unseal
        operation(sys.stdin.buffer, sys.stdout.buffer, passphrase)
    except (InvalidOperation, binascii.Error) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
