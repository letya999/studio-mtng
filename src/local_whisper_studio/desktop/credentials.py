import contextlib

SERVICE = "studio-mtng"
# Web runs in a separate process without an OS login session.
server_store = None


def secret(key: str) -> str:
    if server_store is not None:
        return server_store.get(key)
    import keyring

    return keyring.get_password(SERVICE, key) or ""


def save_secret(key: str, value: str) -> None:
    if server_store is not None:
        return server_store.save(key, value)
    import keyring

    keyring.set_password(SERVICE, key, value)


def remove_secret(key: str) -> None:
    if server_store is not None:
        return server_store.remove(key)
    import keyring
    from keyring.errors import PasswordDeleteError

    with contextlib.suppress(PasswordDeleteError):
        keyring.delete_password(SERVICE, key)
