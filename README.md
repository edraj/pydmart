# Pydmart

This is a Python Dmart client (v1.3.x) used to interact with a Dmart instance


## Installation

Pydmart is distributed via [PyPI](https://pypi.org/project/pydmart/):

```bash
pip install pydmart
```

## Example

The `DmartService` class provides methods to interact with a Dmart instance. Below is a detailed explanation of each method available in the class.

* Initialize the service by providing the base URL of the Dmart instance:
```
service = DmartService("http://localhost:8282")
```

* Perform a login action using the provided shortname and password:
```
login = await service.login("dmart", "Test1234")
```

* A service signs in with its own token instead of a bot's password (dmart >= 1.8.0).
  Its integration record in `management/integrations` is the OAuth client; the token
  is renewed shortly before it expires, so a long-running service needs nothing else:
```python
import os

service = DmartService("https://dmart.example.com")
await service.login_client_credentials(os.environ["DMART_CLIENT_ID"], os.environ["DMART_CLIENT_SECRET"])
spaces = await service.get_spaces()
```
  `token_url` defaults to `base_url + "/oidc/token"`; `resource=` asks for a token
  addressed to one service (dmart's own API refuses it). A refusal raises
  `DmartException` with the endpoint's OAuth error (`invalid_client: ...`). Setting
  `auth_token`, a password login or `logout()` ends the renewal.

* Sign in with a device id and the second step. Mobile accounts must name a device
  (dmart >= 1.7.2), and an admin or a new device gets `OTP_NEEDED` (115) and a code:
```python
from pydmart import DmartException, DmartErrorCode

service = DmartService("http://localhost:8282", device_id="phone-1")  # sent as X-DeviceId
try:
    await service.login("dmart", "Test1234")
except DmartException as e:
    step = e.second_factor  # dmart >= 1.8.1: an account with a key or an authenticator app
    if step and "totp" in step["factors"]:
        await service.login("dmart", "Test1234", totp=input("code from the app: "))
    elif e.error.code == DmartErrorCode.OTP_NEEDED:
        await service.login("dmart", "Test1234", otp=input("code: "))
    elif e.error.code == DmartErrorCode.USER_ISNT_VERIFIED:
        ...  # the address isn't verified: offer a code login or a password reset
    else:
        raise
```

* Fetch the profile of the current user:
```
me = await service.get_profile()
```

* Create a new space:
```
action_request_record = ActionRequestRecord(
    resource_type=ResourceType.space,
    shortname="myspace_test",
    subpath="/",
    attributes={
        "is_active": True
    }
)
action_request = ActionRequest(
    space_name="myspace_test",
    request_type=RequestType.create,
    records=[action_request_record]
)
space = await service.request(action_request)
```

* Remove a space:
```
action_request_record = ActionRequestRecord(
    resource_type=ResourceType.space,
    shortname="myspace_test",
    subpath="/",
    attributes={}
)
action_request = ActionRequest(
    space_name="myspace_test",
    request_type=RequestType.delete,
    records=[action_request_record]
)
space = await service.request(action_request)
```

* Query the spaces:
```
query_request = QueryRequest(
    type=QueryType.spaces,
    space_name="management",
    subpath="/",
    search=""
)
query = await service.query(query_request)
```

* Query with a join (attach related entries from another subpath):
```python
from pydmart import JoinQuery, JoinType

orders = QueryRequest(
    type=QueryType.subpath,
    space_name="shop",
    subpath="orders",
    search="",
    retrieve_json_payload=True,
    join=[
        JoinQuery(
            # left path is read from each order, right path from the joined records
            join_on="payload.body.customer:shortname",
            alias="customer",            # results land under record.attributes["join"]["customer"]
            type=JoinType.left,          # left (default) | right | inner | outer
            query=QueryRequest(          # the right side: which entries to join against
                type=QueryType.subpath,
                space_name="shop",
                subpath="customers",
                search="",
                retrieve_json_payload=True,
            ),
        ),
    ],
)
response = await service.query(orders)
for record in response.records:
    matched = record.attributes.get("join", {}).get("customer", [])
    # `matched` is the list of joined customer records for this order
```

## APIs

* `DmartService(base_url: str, device_id: Optional[str] = None)`
Creates the client. `device_id`, when set, is sent as the `X-DeviceId` header on sign-in.

* `login(shortname: str, password: Optional[str], otp: Optional[str] = None, device_id: Optional[str] = None, totp=None, recovery_code=None, webauthn=None) -> ApiResponse`
Performs a login with the shortname and password. When dmart answers `OTP_NEEDED` (115), call it
again with the same password and `device_id` plus the `otp`. Pass `password=None` and `otp` for a
code login. `USER_ISNT_VERIFIED` (11) means the address isn't verified yet. For an account with a
security key or an authenticator app (dmart >= 1.8.1), 115 carries the step it needs instead
(`DmartException.second_factor`): call again with the password and `totp`, `recovery_code`, or
`webauthn` (a key's answer, `{"challenge_id", "credential"}`).

* `login_by(credentials: dict, password: str) -> ApiResponse`
Performs a login action using custom credentials (`email`, `msisdn`, and optionally `otp`,
`device_id`, `totp`, `recovery_code`, `webauthn`) and password.

* `key_only_challenge(**account) -> dict`, `login_with_key_alone(webauthn: dict, **account) -> ApiResponse`
Key-only sign-in (dmart >= 1.8.1), for an account that turned it on: the challenge for
`shortname=`, `email=` or `msisdn=`, signed by the key (python-fido2, say) for `options["rpId"]`,
then the answer with no password.

* `get_second_factors()`, `passkey_proof_challenge()`, `new_recovery_codes(**proof)`, `set_key_only(enabled, **proof)`, `totp_begin(**proof)`, `totp_confirm(setup_id, code)`, `totp_remove(**proof)`
The signed-in account's second factors (dmart >= 1.8.1). A change carries `password=`, plus
`webauthn=` (the key's answer to `passkey_proof_challenge()`) once it has a key, or `totp=` with
an app and no key.

* `logout() -> ApiResponse`
Performs a logout action.

* `create_user(request: dict, shortname: Optional[str] = None) -> ActionResponse`
Registers a user via `/user/create` with `{"attributes": {...}}`. Open registration needs
`email_otp` / `msisdn_otp` codes from `otp_request(OtpPurpose.register, ...)` (dmart >= 1.7.10).
`shortname` is the chosen username, or `"auto"` (dmart >= 1.7.9).

* `update_user(request: dict) -> ActionResponse`
Updates an existing user with the provided request data. No longer accepts contact-change
fields (`email`, `new_email`, `email_otp`, `msisdn`, `new_msisdn`, `msisdn_otp`) — use
`otp_request` with `purpose="verify-contact"` followed by `confirm_otp` instead. Changing the
password needs `old_password`.

* `check_existing(prop: str, value: str) -> ResponseEntry`
Checks if a user exists based on the provided property and value.

* `otp_request(self, purpose: OtpPurpose, msisdn: Optional[str] = None, email: Optional[str] = None, shortname: Optional[str] = None, accept_language: Optional[str] = None)`
Requests an OTP (One Time Password) for the provided MSISDN, email, or shortname. `purpose` is
required and must be one of `login`, `reset`, `register`, `verify-contact` (see `OtpPurpose`).
Use `purpose="login"` in place of the old `otp_request_login`, and `purpose="reset"` in place of
the old `password_reset_request`.

* `confirm_otp(self, otp: str, msisdn: Optional[str] = None, email: Optional[str] = None, password: Optional[str] = None, current_code: Optional[str] = None)`
Verifies a contact's OTP code (sent via `otp_request`) using the given MSISDN or email. Changing
an address needs `password`, or `current_code` (a code sent to the existing address) on an account
without a password.

* `password_reset_confirm(self, otp: str, password: str, shortname: Optional[str] = None, email: Optional[str] = None, msisdn: Optional[str] = None)`
Sets a new password with a code from `otp_request(OtpPurpose.reset, ...)`. Name the account with
exactly one of `shortname`, `email` or `msisdn`.

* `get_client_config() -> ApiResponse`
Reads `GET /public/client-config` (no sign-in): OTP length and timings, upload and query limits,
and the password and username rules' hints, under `attributes`.

* `validate_password(self, password: str)`
Validates the provided password against the Dmart password policy.

* `get_profile() -> ProfileResponse`
Gets the profile of the current user. Its permission map is deprecated by dmart in favour of `get_permissions()`.

* `get_permissions() -> Dict[str, Any]`
Gets the current user's permission map from `GET /user/permissions`, keyed `"space:subpath:resource_type"`, and caches it in `current_user_permissions`. A server without that route is answered from the profile.

* `query(query: QueryRequest, scope: str = "managed") -> ApiResponse`
Performs a query action with the provided query request and scope. Leave `limit` unset to get the
server's default page size. `response.total_is_lower_bound` is True when the server capped the count.

* `csv(query: QueryRequest, preview: bool = False) -> str | ApiResponse`
Exports the entries as CSV and returns the CSV text. `preview=True` returns an `ApiResponse`
describing what the file would hold instead.

* `semantic_search(request: SemanticSearchRequest) -> ApiResponse`
Natural-language search (`POST /managed/semantic-search`; the server needs pgvector and an embedding provider): `query`, and optionally `space_name`, `subpath`, `resource_types`, `limit`, `mode` (`"vector"` or `"hybrid"`, csdmart 1.7.14+, which needs `space_name`), `search` (`@field:value` selectors every hit must meet) and `facets` (up to 10 fields whose values are counted over the matched entries, in `attributes["facets"]`); `search` and `facets` need csdmart 1.8.8+.

* `request(action: ActionRequest) -> ActionResponse`
Performs a request action with the provided action request. Spaces are created and deleted
here too, with `resource_type=ResourceType.space`.

* `append(space_name: str, subpath: str, shortname: str, resource_type: ResourceType, lines: list | None = None, rows: list[list] | None = None) -> ApiResponse` - Adds lines to a jsonl attachment or rows to a csv one (csdmart 1.8.3+).
* `retrieve_entry(resource_type: ResourceType, space_name: str, subpath: str, shortname: str, retrieve_json_payload: bool = False, retrieve_attachments: bool = False, scope: str = "managed") -> ResponseEntry`
Retrieves an entry based on the provided parameters.

* `upload_with_payload(space_name: str, subpath: str, shortname: str, resource_type: ResourceType, payload_file: Any, content_type: Optional[ContentType] = None, schema_shortname: Optional[str] = None) -> ApiResponse`
Uploads a file with payload to the specified space.

* `get_spaces() -> ApiResponse`
Gets the list of spaces.

* `get_children(space_name: str, subpath: str, limit: int = 20, offset: int = 0, restrict_types: Optional[List[ResourceType]] = None) -> ApiResponse`
Gets the children of a specified space.

* `get_attachment_url(resource_type: ResourceType, space_name: str, subpath: str, parent_shortname: str, shortname: str, ext: Optional[str] = None, scope: str = "managed") -> str`
Gets the URL of an attachment.

* `get_space_health(space_name: str, health_type: str = "soft") -> ApiResponse`
Gets the health status of a specified space (`soft`, `hard` or `all`). Global admins only.

* `get_attachment_content(resource_type: str, space_name: str, subpath: str, shortname: str, scope: str = "managed") -> Dict[str, Any]`
Gets the content of an attachment.

* `get_payload(resource_type: str, space_name: str, subpath: str, shortname: str, ext: str = ".json", scope: str = "managed") -> Dict[str, Any]`
Gets the payload of a specified resource.

* `get_payload_content(resource_type: str, space_name: str, subpath: str, shortname: str, ext: str = ".json", scope: str = "managed") -> Dict[str, Any]`
Gets the content of a payload.

* `progress_ticket(space_name: str, subpath: str, shortname: str, action: str, resolution: Optional[str] = None, comment: Optional[str] = None) -> Dict[str, Any]`
Progresses a ticket with the provided parameters.

* `submit(space_name: str, schema_shortname: str, subpath: str, record: Dict[str, Any]) -> Dict[str, Any]`
Submits a record to the specified space and schema.

* `get_manifest() -> Dict[str, Any]`
Gets the manifest information.

* `get_settings() -> Dict[str, Any]`
Gets the settings information.
