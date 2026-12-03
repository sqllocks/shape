"""Connections to SQL Server, Azure SQL and Fabric SQL: SQL logins and Microsoft Entra tokens.

``pyodbc`` and ``azure-identity`` are imported only when a connection is made, so the plugin
loads (and ``shape plugins doctor`` is clean) on a machine that has neither.
"""

from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass
from typing import Any

from .sql import (
    SqlServerError,
    connection_secrets,
    normalize_connection_string,
    redact_connection_string,
    register_converters,
)

AUTH_METHODS = ("sql", "cli", "msi", "spn", "fabric", "token")
TOKEN_SCOPE = "https://database.windows.net/.default"
FABRIC_TOKEN_AUDIENCE = "https://database.windows.net/"
# ODBC connection attribute that carries an access token (SQL_COPT_SS_ACCESS_TOKEN).
ACCESS_TOKEN_ATTR = 1256
_LOGIN_KEYS = re.compile(
    r"(?:^|;)\s*(?:uid|pwd|user id|password|authentication|trusted_connection|"
    r"integrated security|access\s*token)\s*=",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True, repr=False)
class Credentials:
    """How to authenticate.

    ``sql``: the login is in the connection string. ``cli``: the Azure CLI's signed-in account.
    ``msi``: managed identity (or the default Azure credential chain). ``spn``: a service
    principal (``tenant_id``, ``client_id``, ``client_secret``). ``fabric``: the token of the
    running Fabric notebook. ``token``: a caller-supplied bearer or an ``env://NAME`` reference.
    """

    method: str = "cli"
    tenant_id: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    token: str | None = None

    def __repr__(self) -> str:  # never show the secret
        masked_token = ", token=***" if self.token is not None else ""
        return (
            f"Credentials(method={self.method!r}, tenant_id={self.tenant_id!r}, "
            f"client_id={self.client_id!r}, client_secret={'***' if self.client_secret else None}"
            f"{masked_token})"
        )

    def validate(self) -> None:
        if self.method not in AUTH_METHODS:
            raise SqlServerError(
                f"unsupported auth method {self.method!r}; use one of {', '.join(AUTH_METHODS)}"
            )
        if self.method == "spn" and not (self.tenant_id and self.client_id and self.client_secret):
            raise SqlServerError("auth 'spn' needs a tenant id, a client id and a client secret")
        if self.method == "token" and (not isinstance(self.token, str) or not self.token.strip()):
            raise SqlServerError("auth 'token' needs a non-empty token or env://NAME reference")


def _credential(creds: Credentials) -> Any:
    try:
        from azure import identity  # type: ignore[import-not-found,unused-ignore]
    except ImportError as exc:
        raise SqlServerError(
            "Entra authentication needs azure-identity: "
            "pip install 'sqllocks-shape-sqlserver[entra]'"
        ) from exc
    if creds.method == "cli":
        return identity.AzureCliCredential()
    if creds.method == "msi":
        return identity.DefaultAzureCredential(exclude_managed_identity_credential=False)
    return identity.ClientSecretCredential(
        tenant_id=creds.tenant_id, client_id=creds.client_id, client_secret=creds.client_secret
    )


def _fabric_token() -> str:
    try:
        try:
            from notebookutils import mssparkutils  # type: ignore[import-not-found,unused-ignore]
        except ImportError:
            import mssparkutils  # type: ignore[import-not-found,no-redef,unused-ignore]
        token: str = mssparkutils.credentials.getToken(FABRIC_TOKEN_AUDIENCE)
    except ImportError as exc:
        raise SqlServerError("auth 'fabric' only works inside a Fabric notebook") from exc
    return token


def access_token(creds: Credentials) -> bytes:
    """The Entra access token for ``creds``, UTF-16-LE encoded as the ODBC driver expects."""
    creds.validate()
    if creds.method == "sql":
        raise SqlServerError("auth 'sql' uses the login in the connection string, not a token")
    if creds.method == "fabric":
        return _fabric_token().encode("utf-16-le")
    if creds.method == "token":
        assert creds.token is not None
        value = creds.token
        if value.startswith("env://"):
            name = value.removeprefix("env://")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                raise SqlServerError("auth 'token' needs an environment reference like env://NAME")
            value = os.environ.get(name, "")
        if not value.strip():
            raise SqlServerError("auth 'token' needs a non-empty token in the environment variable")
        try:
            return value.encode("utf-16-le")
        except UnicodeEncodeError:
            pass
        raise SqlServerError("auth 'token' needs a valid Unicode access token")
    token: str = _credential(creds).get_token(TOKEN_SCOPE).token
    return token.encode("utf-16-le")


def token_struct(token: bytes) -> bytes:
    """``token`` packed as the ODBC ``SQL_COPT_SS_ACCESS_TOKEN`` structure."""
    return struct.pack(f"<I{len(token)}s", len(token), token)


def validate_token_connection_string(connection_string: str) -> None:
    """Check the original connection string for settings that conflict with token auth."""
    if _LOGIN_KEYS.search(connection_string):
        raise SqlServerError("a connection string used with auth 'token' must omit login settings")


def connect_with_access_token(
    driver: Any,
    connection_string: str,
    creds: Credentials,
    *,
    timeout: int,
    autocommit: bool,
) -> Any:
    """Connect with a supplied token and keep driver diagnostics out of the exception chain."""
    packed = token_struct(access_token(creds))
    try:
        return driver.connect(
            connection_string,
            attrs_before={ACCESS_TOKEN_ATTR: packed},
            timeout=timeout,
            autocommit=autocommit,
        )
    except driver.Error:
        pass
    # A driver diagnostic can contain the bearer in plain text or in encoded form.
    raise SqlServerError(
        "could not connect with the supplied Entra access token; if it is invalid or expired, "
        "supply a fresh token for Azure SQL"
    )


def connect(connection_string: str, creds: Credentials | None = None, *, timeout: int = 30) -> Any:
    """An open pyodbc connection.

    The connection is in autocommit mode: Shape only reads, and an implicit transaction left
    open on a pooled connection would block other sessions.

    With ``sql`` the connection string carries the login. With any other method an Entra
    token is fetched and passed to the driver; the connection string must then not hold a
    ``UID``, ``PWD`` or ``Authentication`` key.
    """
    creds = creds or Credentials()
    creds.validate()
    if creds.method == "token":
        validate_token_connection_string(connection_string)
    # The Fabric portal gives the ADO.NET form (Data Source=...;Initial Catalog=...): ODBC needs a
    # driver. Any other string (an ODBC one, with or without Driver=, or a DSN) passes through.
    if re.search(r"(^|;)\s*(data source|initial catalog)\s*=", connection_string, re.IGNORECASE):
        connection_string = normalize_connection_string(connection_string)
    try:
        import pyodbc  # type: ignore[import-not-found,unused-ignore]
    except ImportError as exc:
        raise SqlServerError(
            "pyodbc is not available. Install it and the Microsoft ODBC Driver 18 for SQL Server "
            "(on Linux also unixODBC)."
        ) from exc
    secrets = connection_secrets(connection_string)
    message = ""
    try:
        if creds.method == "sql":
            conn = pyodbc.connect(connection_string, timeout=timeout, autocommit=True)
        elif creds.method == "token":
            conn = connect_with_access_token(
                pyodbc, connection_string, creds, timeout=timeout, autocommit=True
            )
        else:
            try:
                raw_token = access_token(creds)
            except SqlServerError:
                raise
            except Exception:
                raise SqlServerError(
                    "could not obtain an Entra token for Azure SQL; check the configured identity"
                ) from None
            secrets.append(raw_token.decode("utf-16-le"))
            conn = pyodbc.connect(
                connection_string,
                attrs_before={ACCESS_TOKEN_ATTR: token_struct(raw_token)},
                timeout=timeout,
                autocommit=True,
            )
    except pyodbc.Error as exc:
        message = "could not connect: " + redact_connection_string(str(exc))
        for secret in sorted(set(secrets), key=len, reverse=True):
            if secret:
                message = message.replace(secret, "***")
    if message:
        raise SqlServerError(message)
    register_converters(conn)
    return conn
