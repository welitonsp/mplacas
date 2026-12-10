"""Public job error formatting; never expose third-party exception text."""

from __future__ import annotations

import re
import sys
from urllib.parse import urlsplit, urlunsplit

from pydantic import ValidationError

from mplacas.job_bootstrap import validation_error_summary


class OperatorError(RuntimeError):
    """Falha deliberada com texto escrito por este código, seguro para o log público.

    O repositório é público, então o stderr dos jobs (GitHub Actions) também é.
    Só o texto desta classe é impresso; qualquer outra exceção (asyncpg, OSError,
    httpx, pydantic, SQLAlchemy) mostra apenas o nome da classe. Nunca interpole
    texto de exceção de terceiros nem valores de configuração aqui.
    """


def _operator_reason(exc: BaseException) -> str:
    """Motivo de uma falha parcial para compor mensagem deliberada."""
    return str(exc) if isinstance(exc, OperatorError) else type(exc).__name__


def _single_line_public(value: object) -> str:
    """Texto de fonte externa (CSV da ANEEL) seguro para uma linha do log público.

    Sem caracteres de controle/quebras de linha e sem "::", para que nada vire
    comando de workflow do GitHub Actions.
    """
    return "".join(c for c in str(value) if c.isprintable()).replace("::", ":")


def _public_error_text(exc: BaseException, database_url: str) -> str:
    if isinstance(exc, OperatorError):
        # Uma linha só: quebra de linha seguida de "::" viraria comando do Actions.
        return " ".join(_sanitize(str(exc), database_url).split())
    if isinstance(exc, ValidationError):
        # Só os nomes dos campos: input/msg podem trazer fragmentos da URL do banco.
        return validation_error_summary(exc)
    return type(exc).__name__


def _print_public_error(exc: BaseException, database_url: str, request_id: str | None) -> None:
    line = f"error: {_public_error_text(exc, database_url)}"
    if request_id:
        line += f" [request_id={request_id}]"
    print(line, file=sys.stderr)


_EXCEPTION_NAME = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception))\b")


def _migration_failure_summary(stderr: str) -> str:
    """Só o tipo do erro do alembic: o texto dele traz SQL e o endereço do banco.

    O log do Actions é público. O nome da exceção (última linha do traceback)
    já diz ao operador por onde começar.
    """
    names: list[str] = []
    for line in stderr.strip().splitlines():
        match = _EXCEPTION_NAME.match(line.strip())
        if match and match.group(1) not in names:
            names.append(match.group(1))
    if not names:
        return "migration failed"
    # Em erro encadeado a última linha é o invólucro (ProgrammingError); a
    # primeira é a causa (DuplicateTableError), que é o que orienta o conserto.
    cause = f" (causa: {names[0]})" if len(names) > 1 else ""
    return f"migration failed: {names[-1]}{cause}"


def _sanitize(message: str, database_url: str) -> str:
    if not database_url:
        return message
    sanitized = message.replace(database_url, "<database-url>")
    try:
        parsed = urlsplit(database_url)
        if parsed.netloc:
            redacted = urlunsplit(parsed._replace(netloc="<redacted>"))
            sanitized = sanitized.replace(database_url, redacted)
            # Also replace un-normalized URL prefixes that normalize to this URL
            # (postgres:// / postgresql:// → postgresql+asyncpg://).
            for alt_prefix in ("postgres://", "postgresql://"):
                if database_url.startswith("postgresql+asyncpg://"):
                    alt = alt_prefix + database_url[len("postgresql+asyncpg://"):]
                    sanitized = sanitized.replace(alt, "<database-url>")
            # Redact the password directly as a final safety net.
            if parsed.password:
                sanitized = sanitized.replace(parsed.password, "<redacted>")
    except Exception:
        pass  # a redação nunca pode derrubar o job: devolve o que já foi substituído
    return sanitized
