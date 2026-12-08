"""Create a password hash for ADMIN_PASSWORD_HASH so the plain password is never stored in .env."""
import getpass
from werkzeug.security import generate_password_hash

pw = getpass.getpass("New admin password (min 12 characters): ")
if len(pw) < 12:
    raise SystemExit("Too short. Use at least 12 characters.")
if pw != getpass.getpass("Repeat it: "):
    raise SystemExit("The two passwords do not match.")
print("\nPut this line in your .env file (and delete ADMIN_PASSWORD):\n")
print("ADMIN_PASSWORD_HASH=" + generate_password_hash(pw))
