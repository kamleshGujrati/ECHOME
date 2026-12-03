import os
from django.test import SimpleTestCase
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding, hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.backends import default_backend

from worker.utility_functions import utility_functions


def encrypt_aes256_cbc(plain_bytes: bytes, password: str) -> bytes:
    """Helper matching EchoMe's format: salt(16B) + iv(16B) + ciphertext."""
    salt = os.urandom(16)
    iv = os.urandom(16)

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
        backend=default_backend(),
    )
    key = kdf.derive(password.encode("utf-8"))

    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain_bytes) + padder.finalize()

    cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()

    return salt + iv + ciphertext


class EncryptionAndDecryptionTests(SimpleTestCase):
    def setUp(self):
        self.utils = utility_functions()

    def test_decrypt_plain_text_success(self):
        secret_msg = b"Hello from the past, future me!"
        encrypted = encrypt_aes256_cbc(secret_msg, "StrongPass!123")
        decrypted = self.utils.decrypt_aes256_cbc(encrypted, "StrongPass!123")
        self.assertEqual(decrypted, secret_msg)

    def test_decrypt_binary_data_and_empty_bytes(self):
        binary_data = bytes(range(256))
        encrypted_bin = encrypt_aes256_cbc(binary_data, "binpass")
        self.assertEqual(self.utils.decrypt_aes256_cbc(encrypted_bin, "binpass"), binary_data)

        encrypted_empty = encrypt_aes256_cbc(b"", "emptypass")
        self.assertEqual(self.utils.decrypt_aes256_cbc(encrypted_empty, "emptypass"), b"")

    def test_decrypt_large_payload_and_unicode_password(self):
        large_data = b"A" * 50000
        password = "p@ss-word-2026-नमस्ते"
        encrypted = encrypt_aes256_cbc(large_data, password)
        self.assertEqual(self.utils.decrypt_aes256_cbc(encrypted, password), large_data)

    def test_wrong_password_raises_value_error(self):
        encrypted = encrypt_aes256_cbc(b"Top secret", "right-password")
        with self.assertRaises(ValueError):
            self.utils.decrypt_aes256_cbc(encrypted, "wrong-password")

    def test_data_too_short_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.utils.decrypt_aes256_cbc(b"short-bytes", "any-pass")

    def test_corrupted_ciphertext_raises_value_error(self):
        encrypted = bytearray(encrypt_aes256_cbc(b"Important message", "my-pass"))
        encrypted[-1] ^= 0xFF  # Flip bits in the last byte
        with self.assertRaises(ValueError):
            self.utils.decrypt_aes256_cbc(bytes(encrypted), "my-pass")