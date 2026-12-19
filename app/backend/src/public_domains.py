"""Machine-local HTTPS host allowlist, independent of workspace data."""

import re
from pathlib import Path

from pydantic import Field, field_validator

from contracts import Contract
from db import Fault
from private_files import is_link, write_private

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class PublicDomains(Contract):
    domains: list[str] = Field(max_length=32)

    @field_validator("domains")
    @classmethod
    def validate_domains(cls, values: list[str]) -> list[str]:
        domains = []
        for raw in values:
            name = raw.strip().lower()
            labels = name.split(".")
            if (
                not raw.isascii()
                or len(name) > 253
                or len(labels) < 2
                or not all(_LABEL.fullmatch(part) for part in labels)
                or labels[-1] == "localhost"
                or re.fullmatch(r"[0-9]+|0x[0-9a-f]*", labels[-1])
                or name in domains
            ):
                raise ValueError("invalid or duplicate public domain")
            domains.append(name)
        return domains

    @classmethod
    def load(cls, path: Path):
        try:
            if not is_link(path):
                return cls.model_validate_json(path.read_bytes())
        except (OSError, ValueError):
            pass
        return cls(domains=[])

    def save(self, path: Path):
        try:
            write_private(path, self.model_dump())
        except OSError as exc:
            raise Fault("PUBLIC_DOMAINS_SAVE_FAILED", 503) from exc


class UpdatePublicDomains(PublicDomains):
    previous: list[str] = Field(max_length=32)
