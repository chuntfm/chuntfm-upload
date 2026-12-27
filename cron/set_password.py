"""Asks for the admin link and the password, and stores the approval secret that is derived from them."""

from getpass import getpass

from publisher import files, settings, signing


def main() -> None:
    target = settings.load().approval_secret_file
    admin_key = getpass("Admin link: ").strip().split("#")[-1]
    if not signing.ADMIN_KEY.fullmatch(admin_key):
        raise SystemExit("This is not an admin link.")
    password = getpass("Password: ")
    if len(password) < signing.MIN_PASSWORD:
        raise SystemExit(f"The password has at least {signing.MIN_PASSWORD} characters.")
    if getpass("Password again: ") != password:
        raise SystemExit("The two passwords are different. Nothing was changed.")
    files.write(target, f"{signing.approval_secret(password, admin_key).hex()}\n".encode(), 0o600)
    print("The approval secret was stored. It has to be the same link and password as on the web host.")


if __name__ == "__main__":
    main()
