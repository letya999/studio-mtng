import contextlib

SERVICE = "studio-mtng"


def secret(key: str) -> str:
    import keyring

    return keyring.get_password(SERVICE, key) or ""


def save_secret(key: str, value: str) -> None:
    import keyring

    keyring.set_password(SERVICE, key, value)


def remove_secret(key: str) -> None:
    import keyring
    from keyring.errors import PasswordDeleteError

    with contextlib.suppress(PasswordDeleteError):
        keyring.delete_password(SERVICE, key)
