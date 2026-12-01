"""学习通登录参数加密。

对照 passport2 的 login.js 反推：
  AES-128-CBC，key = iv = "u2oh6Vu^HWe4_AES"，PKCS7 填充，
  输出 = Base64(ciphertext)（不含 IV，CryptoJS 的 ciphertext.toString(Base64) 等价物）。
"""
from __future__ import annotations

import base64

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

TRANSFER_KEY = b"u2oh6Vu^HWe4_AES"


def aes_encrypt(message: str, key: bytes = TRANSFER_KEY) -> str:
    padder = padding.PKCS7(128).padder()
    data = padder.update(message.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(key)).encryptor()
    out = enc.update(data) + enc.finalize()
    return base64.b64encode(out).decode("ascii")


def aes_decrypt(cipher_b64: str, key: bytes = TRANSFER_KEY) -> str:
    raw = base64.b64decode(cipher_b64)
    dec = Cipher(algorithms.AES(key), modes.CBC(key)).decryptor()
    data = dec.update(raw) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return (unpadder.update(data) + unpadder.finalize()).decode("utf-8")


if __name__ == "__main__":
    import sys

    for arg in sys.argv[1:]:
        print(f"{arg} -> {aes_encrypt(arg)}")
