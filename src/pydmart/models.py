from typing import Any, Dict, List, Literal, Optional, Set, Union
from pydantic import BaseModel, ConfigDict, Field

from .enums import ContentType, ResourceType, QueryType, JoinType, SortType, Status, RequestType


class Error(BaseModel):
    type: str
    code: int
    message: str
    info: list[dict] | None = None


class DmartException(Exception):
    status_code: int
    error: Error

    def __init__(self, status_code: int, error: Error):
        super().__init__(error)
        self.status_code = status_code
        self.error = error

    @property
    def second_factor(self) -> Optional[Dict[str, Any]]:
        """The second step a sign-in asks for (dmart >= 1.8.1), or None.

        ``error.info[0]`` of an ``OTP_NEEDED`` (115) or ``SECOND_FACTOR_REQUIRED``
        (116) answer: ``factors`` lists what the account may use (``passkey``,
        ``totp``, ``recovery``, ``passkey_setup``), and ``webauthn`` carries the
        key's challenge (``challenge_id``, ``options``).
        """
        info = self.error.info if self.error else None
        step = info[0] if isinstance(info, list) and info else None
        return step if isinstance(step, dict) and isinstance(step.get("factors"), list) else None


class ApiResponseRecord(BaseModel):
    resource_type: str
    shortname: str
    subpath: str
    attributes: Dict[str, Any]
    attachments: Optional[Dict[str, Any]] = None


class ApiResponse(BaseModel):
    """A dmart response. Extra top-level keys (e.g. ``attributes``) are kept.

    On a query, ``attributes`` carries ``total`` and ``returned``. Above the
    server's count cap ``total`` is the cap and ``attributes["total_is_lower_bound"]``
    is true; read it with ``total_is_lower_bound``.
    """
    model_config = ConfigDict(
        extra="allow",
    )
    status: Status
    error: Optional[Error] = None
    records: List[ApiResponseRecord] = Field(default=[])

    @property
    def total_is_lower_bound(self) -> bool:
        """True when a query's ``total`` is only a lower bound (the server capped the count)."""
        attributes = getattr(self, "attributes", None)
        return bool(isinstance(attributes, dict) and attributes.get("total_is_lower_bound"))


class Translation(BaseModel):
    """A displayname or description, keyed by language code.

    csdmart 1.9.0+ keeps every language it knows (the codes below); an earlier
    one keeps en, ar and ku and drops the rest.
    """
    en: str | None = None
    ar: str | None = None
    ku: str | None = None
    fr: str | None = None
    tr: str | None = None
    de: str | None = None
    es: str | None = None
    it: str | None = None
    pt: str | None = None
    nl: str | None = None
    ru: str | None = None
    uk: str | None = None
    pl: str | None = None
    el: str | None = None
    sv: str | None = None
    zh: str | None = None
    ja: str | None = None
    ko: str | None = None
    hi: str | None = None
    ur: str | None = None
    bn: str | None = None
    id: str | None = None
    ms: str | None = None
    fa: str | None = None
    he: str | None = None
    hy: str | None = None
    az: str | None = None
    syr: str | None = None


class LoginResponseRecord(ApiResponseRecord):
    attributes: Dict[str, Any]


class Permission(BaseModel):
    allowed_actions: List[str] = []
    conditions: List[str] = []
    restricted_fields: List[Any] = []
    allowed_fields_values: Dict[str, Any]


class ProfileResponseRecord(ApiResponseRecord):
    attributes: Dict[str, Any]


class AggregationReducer(BaseModel):
    name: str
    alias: str
    args: List[str] = []


class AggregationType(BaseModel):
    load: List[str] = []
    group_by: List[str] = []
    reducers: Union[List[AggregationReducer], List[str]]


class JoinQuery(BaseModel):
    """A client-side join applied by the server after the base query runs.

    Mirrors dmart's ``models/api.py::JoinQuery``. Matched right-side records are
    attached under each base record's ``attributes["join"][alias]``.
    """

    join_on: str
    """Comma-separated ``left:right`` path pairs (e.g. ``payload.body.customer:shortname``).
    The left path is read from the base record, the right path from the sub-query records.
    A trailing ``[]`` on either side is an array hint."""
    alias: str
    """Key under ``attributes["join"][alias]`` where matched right records land."""
    query: Optional["QueryRequest"] = None
    """The right-side sub-query. The server forces its ``limit`` to 1000 and strips
    its own ``join``/``jq_filter``."""
    type: Optional[JoinType] = None
    """Join kind. ``None``/absent is treated as ``left`` by the server. For
    ``right``/``outer`` joins the server appends unmatched right records, each
    carrying ``attributes["join"]["_join_origin"] == "right"``; the client passes
    this through untouched (no model change needed)."""


class SemanticSearchRequest(BaseModel):
    """``POST /managed/semantic-search``: the entries nearest a natural-language query.

    The server needs pgvector and an embedding provider. ``mode="hybrid"``
    (csdmart 1.7.14+) also runs the word search on each typed word and needs
    ``space_name``. ``search`` takes ``@field:value`` selectors every hit must
    meet, as a listing's search does (no plain words), and ``facets`` up to 10
    fields whose values are counted over the matched entries (both csdmart
    1.8.8+); the counts come back in ``attributes["facets"]``.
    """
    query: str
    space_name: Optional[str] = None
    subpath: Optional[str] = None
    resource_types: Optional[List[ResourceType]] = None
    limit: Optional[int] = None
    mode: Optional[Literal["vector", "hybrid"]] = None
    search: Optional[str] = None
    facets: Optional[List[str]] = None


class QueryRequest(BaseModel):
    type: QueryType
    space_name: str
    subpath: str
    filter_types: Optional[List[ResourceType]] = []
    filter_schema_names: Optional[List[str]] = []
    filter_shortnames: Optional[List[str]] = []
    search: str
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    sort_by: Optional[str] = None
    sort_type: Optional[SortType] = SortType.ascending
    retrieve_json_payload: Optional[bool] = False
    retrieve_attachments: Optional[bool] = False
    validate_schema: Optional[bool] = Field(
        default=None,
        deprecated="dmart removed validate_schema from queries (1.5.0); it is never sent.",
    )
    jq_filter: Optional[str] = None
    exact_subpath: Optional[bool] = False
    limit: Optional[int] = None
    """Page size. Leave it unset to get the server's ``DEFAULT_QUERY_LIMIT``
    (normally 10); ``-1`` asks for ``MAX_QUERY_LIMIT``."""
    offset: Optional[int] = 0
    aggregation_data: Optional[AggregationType] = None
    join: Optional[List[JoinQuery]] = None


# Resolve the forward reference in JoinQuery.query (mutual recursion with QueryRequest).
JoinQuery.model_rebuild()


class Payload(BaseModel):
    content_type: ContentType
    schema_shortname: Optional[str] = None
    checksum: Optional[str] = None
    body: Optional[Union[str, Dict[str, Any], Any]] = None
    last_validated: Optional[str] = None
    validation_status: Optional[str] = None


class MetaExtended(BaseModel):
    email: Optional[str] = None
    msisdn: Optional[str] = None
    is_email_verified: Optional[bool] = None
    is_msisdn_verified: Optional[bool] = None
    force_password_change: Optional[bool] = None
    password: Optional[str] = None
    workflow_shortname: Optional[str] = None
    state: Optional[str] = None
    is_open: Optional[bool] = None


class ResponseEntry(MetaExtended):
    uuid: str
    shortname: Optional[str] = None
    subpath: Optional[str] = None
    is_active: bool
    displayname: Optional[Translation] = None
    description: Optional[Translation] = None
    tags: Optional[Set[str]] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    owner_shortname: Optional[str] = None
    payload: Optional[Payload] = None
    relationships: Optional[Any] = None
    attachments: Optional[Dict[str, Any]] = None
    # csdmart 1.9.0+: the record's revision. Send it back as
    # attributes["revision"] on an update, patch or delete, and the request is
    # refused with CONFLICT (409) when the record has changed since.
    revision: Optional[int] = None


class ResponseRecord(BaseModel):
    resource_type: ResourceType
    uuid: str
    shortname: str
    subpath: str
    attributes: Dict[str, Any]


class ActionResponse(BaseModel):
    status: Status
    error: Optional[Error] = None
    records: List[ResponseRecord] = []


class ActionRequestRecord(BaseModel):
    resource_type: ResourceType
    uuid: Optional[str] = None
    shortname: str
    subpath: str
    attributes: Dict[str, Any]
    attachments: Optional[Dict[ResourceType, List[Any]]] = None


class ActionRequest(BaseModel):
    space_name: str
    request_type: RequestType
    records: List[ActionRequestRecord] = []
