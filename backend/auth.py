"""Password hashing and credential validation for NetHelper.

Passwords are stored as pbkdf2_sha256 hashes. Nothing in this module needs a
database connection, so it stays importable from both main.py styles.
"""

import hashlib
import hmac
import re
import secrets

PBKDF2_ROUNDS = 120_000
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_]{3,20}")


def hash_password(password):
    """Return a self-describing hash: pbkdf2_sha256$rounds$salt$digest."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ROUNDS
    )
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt}${digest.hex()}"


def verify_password(password, stored):
    try:
        algo, rounds, salt, digest = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        calculated = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(rounds)
        )
    except (AttributeError, TypeError, ValueError):
        return False
    # compare_digest 保证比较时间恒定，避免按字节试探
    return hmac.compare_digest(calculated.hex(), digest)


def validate_username(username):
    """用户名只允许字母、数字、下划线，长度 3-20。"""
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
        raise ValueError("用户名需为 3-20 位字母、数字或下划线")
    return username


PASSWORD_POLICY_HINT = "密码需至少 8 位，且包含大写字母、小写字母和特殊符号"


def validate_password(password):
    """要求密码至少 8 位，且包含大写字母、小写字母和特殊符号。"""
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError(PASSWORD_POLICY_HINT)
    if len(password) > 128:
        raise ValueError("密码不能超过 128 位")
    if (
        not re.search(r"[A-Z]", password)
        or not re.search(r"[a-z]", password)
        or not re.search(r"[^A-Za-z0-9\s]", password)
    ):
        raise ValueError(PASSWORD_POLICY_HINT)
    return password
