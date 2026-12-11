from __future__ import annotations

import hashlib
import secrets

from app.configurations.settings import get_settings


def generate_otp(length: int | None = None, alphanumeric: bool = False) -> str:
    settings = get_settings()
    dummy = str(settings.dummy_otp)
    if dummy and dummy != "0":
        return dummy
    
    # Use provided length or default to appropriate setting
    if length is None:
        if alphanumeric:
            length = max(int(settings.alphanumeric_otp_length), 4)
        else:
            length = max(int(settings.otp_length), 4)
    else:
        length = max(int(length), 4)
    
    # Generate OTP based on type
    if alphanumeric:
        # Alphanumeric OTP - ensure mix of letters and numbers
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        numbers = "0123456789"
        
        # Ensure at least one letter and one number
        if length >= 2:
            otp_chars = [
                secrets.choice(letters),
                secrets.choice(numbers)
            ]
            # Fill remaining characters with mix of letters and numbers
            for _ in range(length - 2):
                otp_chars.append(secrets.choice(letters + numbers))
            # Shuffle to randomize positions
            secrets.SystemRandom().shuffle(otp_chars)
            return "".join(otp_chars)
        else:
            # If length is 1, just pick from alphanumeric
            alphabet = letters + numbers
            return "".join(secrets.choice(alphabet) for _ in range(length))
    else:
        # Numeric OTP (digits only)
        alphabet = "0123456789"
        return "".join(secrets.choice(alphabet) for _ in range(length))


def hash_otp(otp: str) -> str:
    settings = get_settings()
    return hashlib.sha256(f"{settings.otp_hash_secret}:{otp}".encode("utf-8")).hexdigest()
