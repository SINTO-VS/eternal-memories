"""Create a secret for the optional authenticator-app code. Add it to .env as ADMIN_TOTP_SECRET."""
import base64
import secrets

s = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
print("ADMIN_TOTP_SECRET=" + s)
print("\nIn your authenticator app choose 'Enter a setup key' and type the secret above")
print("(account: Eternal Memories, type: time-based). Or add this link as a QR code:")
print(f"otpauth://totp/Eternal%20Memories:admin?secret={s}&issuer=Eternal%20Memories")
