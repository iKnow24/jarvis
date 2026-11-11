"""Read secrets from the macOS Keychain. Values are never logged or printed."""
import subprocess


def read(service: str) -> str | None:
    r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", service, "-w"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    value = r.stdout.strip()
    return value or None


def first(services) -> tuple[str | None, str | None]:
    """Return (service, value) for the first service that has a value."""
    for s in services:
        v = read(s)
        if v:
            return s, v
    return None, None


def store_hint(service: str) -> str:
    return f'security add-generic-password -U -a "$USER" -s {service} -w'
