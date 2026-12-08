"""lib/omes/py/health/credential_ref.py - `secret_reference` resolution for
credentialed inference endpoints (issue #354, ADR-0029).

Standard library only (ADR-0012). Owner decision (issue #354, 2026-12-08): a
credentialed endpoint is referenced by a `secret_reference` that points to
EITHER an operator-owned regular file with no group/other permission bits OR
a file under `$CREDENTIALS_DIRECTORY` (systemd `LoadCredential=`). The
credential is read only at probe time and never logged, persisted or echoed.
No environment variable carries the secret or enables credential use: the
only environment variable consulted is systemd's own `CREDENTIALS_DIRECTORY`,
and only when the operator explicitly passed `--credential-ref systemd:<name>`.

Reference grammar (the only thing the operator passes; it is not a secret):

  file:<absolute path>      operator-owned regular file, mode 0600 or 0400
  systemd:<credential name> file `<name>` under $CREDENTIALS_DIRECTORY

Fail closed. Every refusal is a stable `credential_*` code (REFUSALS) and
never carries the file contents, the path, the token or exception text:

  credential_path_invalid           file form: not absolute/normalised, NUL, too long
  credential_name_invalid           systemd form: not a plain credential name (traversal)
  credentials_directory_unset       systemd form: $CREDENTIALS_DIRECTORY unset or empty
  credentials_directory_invalid     systemd form: $CREDENTIALS_DIRECTORY not an absolute, normalised path
  credential_missing                no such file
  credential_unreadable             open/read failed (permission or I/O)
  credential_symlink                final path component is a symlink (never followed)
  credential_not_regular            not a regular file (directory, FIFO, device, socket)
  credential_mode_too_open          any group/other, setuid/setgid or sticky bit
  credential_owner_mismatch         file form: owner is not the effective uid
  credential_empty                  empty, or only a trailing newline
  credential_too_large              over MAX_CREDENTIAL_BYTES
  credential_malformed              not a single printable-ASCII token (whitespace, control, non-ASCII)
  credential_changed                the file was replaced or changed while it was read
  credential_plaintext_non_loopback raised by the caller: the destination is not loopback and the scheme is http

The returned `Credential` object redacts itself in repr/str/format/pickle and
exposes the value only through `bearer_header()`, which pinned_http calls to
build the single `Authorization: Bearer` header.
"""

from __future__ import annotations

import errno
import os
import re
import stat
from typing import Callable, Mapping, Optional

KIND_FILE = "file"
KIND_SYSTEMD = "systemd"
KINDS = (KIND_FILE, KIND_SYSTEMD)

#: Credentials are API tokens: a small bound keeps a misdirected reference
#: (a log, a database, a key bundle) from being slurped into memory.
MAX_CREDENTIAL_BYTES = 4096
MAX_PATH_CHARS = 4096

REFUSALS = (
    "credential_path_invalid",
    "credential_name_invalid",
    "credentials_directory_unset",
    "credentials_directory_invalid",
    "credential_missing",
    "credential_unreadable",
    "credential_symlink",
    "credential_not_regular",
    "credential_mode_too_open",
    "credential_owner_mismatch",
    "credential_empty",
    "credential_too_large",
    "credential_malformed",
    "credential_changed",
    "credential_plaintext_non_loopback",
)

# A systemd credential name: no separators, no leading dot/dash, no "..".
_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
# Printable ASCII without space: the visible characters of an HTTP token.
_TOKEN_RE = re.compile(r"\A[\x21-\x7e]+\Z")
# Allowed permission bits: owner read/write only (0600) or owner read (0400).
_FORBIDDEN_MODE_BITS = 0o7177


class CredentialRefused(Exception):
    """A credential reference was refused. `reason` is a stable code from
    REFUSALS; the exception carries nothing else (no path, no contents)."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class Credential:
    """A bearer token that cannot be printed by accident. The value is held
    in one private attribute and exposed only by `bearer_header()`."""

    __slots__ = ("_value",)

    def __init__(self, value: str):
        object.__setattr__(self, "_value", value)

    def __setattr__(self, name, value):  # immutable
        raise AttributeError("Credential is immutable")

    def bearer_header(self) -> str:
        return "Bearer " + self._value

    def __repr__(self) -> str:
        return "Credential([REDACTED])"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return "[REDACTED]"

    def __reduce__(self):
        raise TypeError("Credential cannot be serialised")

    def __copy__(self):
        raise TypeError("Credential cannot be copied")

    def __deepcopy__(self, memo):
        raise TypeError("Credential cannot be copied")


def parse_ref(ref: str) -> Optional[str]:
    """Returns the reference kind (`file` or `systemd`) or None for an
    unsupported form. Only the kind prefix is checked here, so a token pasted
    by mistake is rejected without ever being echoed."""
    if not isinstance(ref, str):
        return None
    for kind in KINDS:
        if ref.startswith(kind + ":"):
            return kind
    return None


def _normalised_absolute(path: str) -> bool:
    return (
        bool(path)
        and len(path) <= MAX_PATH_CHARS
        and "\x00" not in path
        and path.startswith("/")
        and os.path.normpath(path) == path
        and not path.startswith("//")
    )


def _resolve_path(ref: str, kind: str, environ: Mapping[str, str]) -> str:
    value = ref[len(kind) + 1 :]
    if kind == KIND_FILE:
        if not _normalised_absolute(value):
            raise CredentialRefused("credential_path_invalid")
        return value
    if not _NAME_RE.match(value) or ".." in value:
        raise CredentialRefused("credential_name_invalid")
    directory = environ.get("CREDENTIALS_DIRECTORY", "")
    if not directory:
        raise CredentialRefused("credentials_directory_unset")
    if not _normalised_absolute(directory):
        raise CredentialRefused("credentials_directory_invalid")
    return os.path.join(directory, value)


def _check_mode(st: os.stat_result) -> None:
    if st.st_mode & _FORBIDDEN_MODE_BITS:
        raise CredentialRefused("credential_mode_too_open")


def read_credential(
    ref: str,
    environ: Optional[Mapping[str, str]] = None,
    euid: Optional[Callable[[], int]] = None,
) -> Credential:
    """Resolves and reads a reference, or raises CredentialRefused. This is
    the only place a credential file is opened, and it is called only
    immediately before the first probe request. `environ` and `euid` are
    injection points for tests."""
    kind = parse_ref(ref)
    if kind is None:
        raise CredentialRefused("credential_path_invalid")
    env = os.environ if environ is None else environ
    path = _resolve_path(ref, kind, env)

    # lstat first: classify without opening anything that could block or have
    # side effects (a FIFO or device), and detect a symlink explicitly.
    try:
        pre = os.lstat(path)
    except FileNotFoundError:
        raise CredentialRefused("credential_missing") from None
    except NotADirectoryError:
        raise CredentialRefused("credential_missing") from None
    except OSError:
        raise CredentialRefused("credential_unreadable") from None
    if stat.S_ISLNK(pre.st_mode):
        raise CredentialRefused("credential_symlink")
    if not stat.S_ISREG(pre.st_mode):
        raise CredentialRefused("credential_not_regular")

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise CredentialRefused("credential_symlink") from None
        if exc.errno == errno.ENOENT:
            raise CredentialRefused("credential_missing") from None
        raise CredentialRefused("credential_unreadable") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise CredentialRefused("credential_not_regular")
        # Same file as the one lstat classified (defeats a swap in between).
        if (st.st_dev, st.st_ino) != (pre.st_dev, pre.st_ino):
            raise CredentialRefused("credential_changed")
        _check_mode(st)
        if kind == KIND_FILE and st.st_uid != (euid or os.geteuid)():
            raise CredentialRefused("credential_owner_mismatch")
        if st.st_size == 0:
            raise CredentialRefused("credential_empty")
        if st.st_size > MAX_CREDENTIAL_BYTES:
            raise CredentialRefused("credential_too_large")
        try:
            raw = os.read(fd, MAX_CREDENTIAL_BYTES + 1)
        except OSError:
            raise CredentialRefused("credential_unreadable") from None
        # The file may have grown since fstat; never read past the bound.
        if len(raw) > MAX_CREDENTIAL_BYTES:
            raise CredentialRefused("credential_too_large")
        after = os.fstat(fd)
        if (after.st_size, after.st_mtime_ns) != (st.st_size, st.st_mtime_ns) or len(raw) != st.st_size:
            raise CredentialRefused("credential_changed")
    finally:
        os.close(fd)

    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        raise CredentialRefused("credential_malformed") from None
    # One trailing newline is what `echo`, editors and `systemd-creds` add.
    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith("\n"):
        text = text[:-1]
    if not text:
        raise CredentialRefused("credential_empty")
    if not _TOKEN_RE.match(text):
        raise CredentialRefused("credential_malformed")
    return Credential(text)
