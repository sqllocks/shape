"""Credential validation and output masking for bridge source options."""

from __future__ import annotations

import re
from typing import Any, TypeVar, cast

from shape.bridge.handlers.common import jsonable
from shape.bridge.protocol import BridgeError
from shape.security.credrefs import CredentialReferenceError, check_form, scheme_of
from shape.security.redact import MASK

_SECRET_KEY = re.compile(
    r"token|secret|passw|credential|connection[ _-]?string|"
    r"(?:api|access|account|private|shared[ _-]?access)[ _-]?key|"
    r"authorization|passphrase|passfile|shared[ _-]?access[ _-]?signature|"
    r"(?:^|[ ._-])(?:pwd|sas|sig|bearer)(?:$|[ ._-])",
    re.IGNORECASE,
)


def secret_key(key: str) -> bool:
    return _SECRET_KEY.search(key) is not None


def source_token(args: dict[str, Any]) -> str:
    options = args.get("source_options")
    token = options.get("token") if isinstance(options, dict) else None
    return token if isinstance(token, str) else ""


def _is_reference(value: Any) -> bool:
    if not isinstance(value, str) or scheme_of(value) not in ("env", "file", "kv"):
        return False
    try:
        check_form(value)
    except CredentialReferenceError:
        return False
    return bool(value.partition("://")[2].strip())


def sql_server_references(args: dict[str, Any]) -> dict[str, str]:
    """References the SQL Server source needs resolved before it receives its options."""
    scheme, sep, _ = args["source"].partition("://")
    if not sep or scheme.lower() != "mssql":
        return {}
    options = args.get("source_options", {})
    return {
        key: ref
        for key in ("password", "client_secret", "connection_string", "token")
        if isinstance(ref := options.get(key), str) and _is_reference(ref)
    }


def check_source_options(options: dict[str, Any]) -> None:
    """Reject literals under secret names before the source or any job is opened."""

    def check(value: Any, *, top_level: bool = False) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if top_level and key == "token":
                    if not isinstance(item, str) or not item.strip():
                        raise BridgeError(
                            "usage.invalid_argument",
                            "source_options.token must be a non-empty access token string",
                        )
                elif secret_key(key):
                    if not _is_reference(item):
                        raise BridgeError(
                            "usage.invalid_argument",
                            f"source_options key {key!r} requires an env://, file:// "
                            "or kv:// reference",
                        )
                else:
                    check(item)
        elif isinstance(value, list):
            for item in value:
                check(item)

    check(options, top_level=True)


_T = TypeVar("_T")


def mask_token(value: _T, token: str) -> _T:
    """Mask a supplied token even where it was echoed without a credential label."""
    if not token:
        return value
    if isinstance(value, str):
        return cast(_T, value.replace(token, MASK))
    if isinstance(value, dict):
        return cast(_T, {mask_token(k, token): mask_token(v, token) for k, v in value.items()})
    if isinstance(value, list):
        return cast(_T, [mask_token(v, token) for v in value])
    return value


def protected_json(value: Any, *secrets: str) -> Any:
    """Normalize plugin output and withhold echoed credentials, including binary values."""
    known = sorted({secret for secret in secrets if secret}, key=len, reverse=True)
    if not known:
        return jsonable(value)
    binary = [secret.encode("utf-8", "surrogatepass") for secret in known]

    def redact(item: Any) -> Any:
        for secret in known:
            item = mask_token(item, secret)
        return item

    def convert(item: Any) -> Any:
        if isinstance(item, dict):
            return {redact(str(k)): convert(v) for k, v in item.items()}
        if isinstance(item, list | tuple | set | frozenset):
            return [convert(v) for v in item]
        if isinstance(item, bytes | bytearray) and any(secret in item for secret in binary):
            return MASK
        return redact(jsonable(item))

    return convert(value)
