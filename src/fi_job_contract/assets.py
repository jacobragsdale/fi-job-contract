"""Logical data-asset names, `fi://` URIs, and normalization helpers shared by every framework and orchestrator."""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

ASSET_URI_SCHEME = "fi"
ASSET_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
_ASSET_NAME_MAX_LEN = 128
_INVALID_NAME_CHARS_RE = re.compile(r"[^a-z0-9_.-]+")


def validate_asset_name(name: str) -> str:
    if not ASSET_NAME_RE.match(name):
        msg = f"asset name {name!r} must match {ASSET_NAME_RE.pattern}"
        raise ValueError(msg)
    return name


def validate_asset_uri(uri: str) -> str:
    if "{" in uri or "}" in uri or any(ch.isspace() for ch in uri):
        msg = f"asset URI {uri!r} must not contain whitespace or template placeholders"
        raise ValueError(msg)
    parsed = urlparse(uri)
    if not parsed.scheme or (not parsed.netloc and not parsed.path):
        msg = f"asset URI {uri!r} must be a valid RFC 3986 URI with a scheme and location"
        raise ValueError(msg)
    return uri


def normalize_asset_name(raw: str) -> str:
    """Lower-case `raw`, collapse runs of disallowed characters to `_`, and drop leading non-letters.

    Raises `ValueError` when nothing usable remains.
    """
    collapsed = _INVALID_NAME_CHARS_RE.sub("_", raw.strip().lower())
    start = next((index for index, ch in enumerate(collapsed) if "a" <= ch <= "z"), None)
    if start is None:
        msg = f"cannot derive an asset name from {raw!r}"
        raise ValueError(msg)
    return validate_asset_name(collapsed[start:][:_ASSET_NAME_MAX_LEN])


@dataclass(frozen=True)
class AssetRef:
    """Logical data asset produced by a job: consumers reference `name`; `uri` records the current location."""

    name: str
    uri: str

    def __post_init__(self) -> None:
        validate_asset_name(self.name)
        validate_asset_uri(self.uri)

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "uri": self.uri}


def parse_declared_asset(item: str) -> AssetRef:
    """Turn a declared asset (a bare name or a URI) into an `AssetRef`.

    A URI keeps its value and takes its name from the normalized last path segment (or host). A bare name must
    already be valid and maps to `fi://datasets/<name>`.
    """
    if "://" in item:
        validate_asset_uri(item)
        parsed = urlparse(item)
        segments = [segment for segment in parsed.path.split("/") if segment]
        tail = segments[-1] if segments else parsed.netloc
        return AssetRef(name=normalize_asset_name(tail), uri=item)
    name = validate_asset_name(item)
    return AssetRef(name=name, uri=f"{ASSET_URI_SCHEME}://datasets/{name}")


def table_asset_uri(database: str, table: str) -> str:
    return validate_asset_uri(f"{ASSET_URI_SCHEME}://table/{database}/{table}")


def model_asset_uri(model_name: str, output_name: str) -> str:
    return validate_asset_uri(f"{ASSET_URI_SCHEME}://trellis/{model_name}/{output_name}")
