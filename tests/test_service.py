"""Tests for pydmart.service.DmartService.

All HTTP calls are intercepted by aioresponses so no real network
traffic is generated.
"""

import io
import pytest
import aiohttp
from aioresponses import aioresponses
from yarl import URL

from pydmart.service import DmartService
from pydmart.models import (
    SemanticSearchRequest,
    ApiResponse,
    DmartException,
    QueryRequest,
    JoinQuery,
    ActionRequest,
    ActionRequestRecord,
    ResponseEntry,
)
from pydmart.enums import QueryType, JoinType, ResourceType, RequestType, ContentType, OtpPurpose

from helpers import (
    BASE_URL,
    make_success_response,
    make_failed_response,
    make_login_response,
    make_profile_response,
    make_entry_response,
)


# ---------------------------------------------------------------------------
# Construction / lifecycle
# ---------------------------------------------------------------------------
class TestServiceInit:
    def test_defaults(self):
        svc = DmartService("http://localhost:8282")
        assert svc.base_url == "http://localhost:8282"
        assert svc.auth_token == ""
        assert svc.current_user_roles == []
        assert svc.current_user_permissions == {}
        assert svc._session is None

    def test_device_id_defaults_to_none(self):
        assert DmartService("http://a").device_id is None
        assert DmartService("http://a", device_id="dev-1").device_id == "dev-1"

    def test_instance_isolation(self):
        """Mutable defaults must not be shared across instances."""
        a = DmartService("http://a")
        b = DmartService("http://b")
        a.current_user_roles.append("admin")
        assert b.current_user_roles == []

    @pytest.mark.asyncio
    async def test_context_manager(self):
        async with DmartService(BASE_URL) as svc:
            assert svc._session is not None
            assert not svc._session.closed
        # after exit session should be closed
        assert svc._session is None

    @pytest.mark.asyncio
    async def test_connect_close(self):
        svc = DmartService(BASE_URL)
        await svc.connect()
        assert svc._session is not None
        sess = svc._session
        await svc.connect()  # idempotent
        assert svc._session is sess
        await svc.close()
        assert svc._session is None

    @pytest.mark.asyncio
    async def test_close_when_not_connected(self):
        svc = DmartService(BASE_URL)
        await svc.close()  # should not raise


# ---------------------------------------------------------------------------
# Headers
# ---------------------------------------------------------------------------
class TestHeaders:
    def test_json_headers_no_token(self):
        svc = DmartService(BASE_URL)
        h = svc.json_headers
        assert h["Content-Type"] == "application/json"
        assert h["Authorization"] == ""

    def test_json_headers_with_token(self):
        svc = DmartService(BASE_URL)
        svc.auth_token = "tok123"
        assert svc.json_headers["Authorization"] == "Bearer tok123"

    def test_headers_no_token(self):
        svc = DmartService(BASE_URL)
        assert svc.headers["Authorization"] == ""

    def test_headers_with_token(self):
        svc = DmartService(BASE_URL)
        svc.auth_token = "tok123"
        assert svc.headers["Authorization"] == "Bearer tok123"


# ---------------------------------------------------------------------------
# _request (low-level)
# ---------------------------------------------------------------------------
class TestRequest:
    @pytest.mark.asyncio
    async def test_success(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/test", payload=make_success_response())
                resp = await svc._request("GET", f"{BASE_URL}/test")
                assert isinstance(resp, ApiResponse)
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_failed_status_raises(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/test", payload=make_failed_response())
                with pytest.raises(DmartException) as exc_info:
                    await svc._request("GET", f"{BASE_URL}/test")
                assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_malformed_json_raises(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                # Missing 'status' key triggers the inner except
                m.get(f"{BASE_URL}/test", payload={"unexpected": True})
                with pytest.raises(DmartException) as exc_info:
                    await svc._request("GET", f"{BASE_URL}/test")
                assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_client_error_raises(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/test", exception=aiohttp.ClientError("conn refused"))
                with pytest.raises(DmartException) as exc_info:
                    await svc._request("GET", f"{BASE_URL}/test")
                assert exc_info.value.status_code == 500
                assert "conn refused" in exc_info.value.error.message


# ---------------------------------------------------------------------------
# Login / Auth
# ---------------------------------------------------------------------------
class TestLogin:
    @pytest.mark.asyncio
    async def test_login_success_stores_token(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_login_response("my_token"))
                resp = await svc.login("admin", "pass")
                assert svc.auth_token == "my_token"
                assert isinstance(resp, ApiResponse)

    @pytest.mark.asyncio
    async def test_login_no_records_raises(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_success_response(records=[]))
                with pytest.raises(DmartException) as exc_info:
                    await svc.login("admin", "pass")
                assert "no records" in exc_info.value.error.message

    @pytest.mark.asyncio
    async def test_login_failed_raises(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_failed_response(message="bad creds"))
                with pytest.raises(DmartException):
                    await svc.login("admin", "wrong")

    @pytest.mark.asyncio
    async def test_login_sends_only_shortname_and_password_by_default(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_login_response())
                await svc.login("admin", "pass")
                call = m.requests[("POST", URL(f"{BASE_URL}/user/login"))][0]
                assert call.kwargs["json"] == {"shortname": "admin", "password": "pass"}
                assert "X-DeviceId" not in call.kwargs["headers"]

    @pytest.mark.asyncio
    async def test_login_second_step_sends_otp_and_device_id(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_login_response("t2"))
                await svc.login("admin", "pass", otp="123456", device_id="dev-9")
                sent = m.requests[("POST", URL(f"{BASE_URL}/user/login"))][0].kwargs["json"]
                assert sent == {"shortname": "admin", "password": "pass", "otp": "123456", "device_id": "dev-9"}
                assert svc.auth_token == "t2"

    @pytest.mark.asyncio
    async def test_code_login_omits_password(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_login_response())
                await svc.login("u1", None, otp="111111")
                sent = m.requests[("POST", URL(f"{BASE_URL}/user/login"))][0].kwargs["json"]
                assert sent == {"shortname": "u1", "otp": "111111"}

    @pytest.mark.asyncio
    async def test_service_device_id_goes_out_as_header(self):
        async with DmartService(BASE_URL, device_id="dev-1") as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_login_response())
                await svc.login("u1", "p")
                call = m.requests[("POST", URL(f"{BASE_URL}/user/login"))][0]
                assert call.kwargs["headers"]["X-DeviceId"] == "dev-1"
                assert "device_id" not in call.kwargs["json"]

    @pytest.mark.asyncio
    async def test_otp_needed_raises_with_code_115(self):
        from pydmart.enums import DmartErrorCode
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_failed_response(error_type="auth", code=115, message="otp needed"))
                with pytest.raises(DmartException) as exc_info:
                    await svc.login("admin", "pass", device_id="d")
                assert exc_info.value.error.code == DmartErrorCode.OTP_NEEDED

    @pytest.mark.asyncio
    async def test_login_empty_attributes_no_crash(self):
        """Login record with no access_token should not crash."""
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                payload = make_success_response(records=[{
                    "resource_type": "user",
                    "shortname": "u",
                    "subpath": "/",
                    "attributes": {},
                }])
                m.post(f"{BASE_URL}/user/login", payload=payload)
                await svc.login("u", "p")
                assert svc.auth_token == ""


class TestLoginBy:
    @pytest.mark.asyncio
    async def test_login_by_stores_token(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_login_response("by_tok"))
                resp = await svc.login_by({"email": "a@b.com"}, "pass")
                assert svc.auth_token == "by_tok"
                assert isinstance(resp, ApiResponse)

    @pytest.mark.asyncio
    async def test_login_by_passes_otp_and_device_header(self):
        async with DmartService(BASE_URL, device_id="dev-1") as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_login_response())
                await svc.login_by({"email": "a@b.com", "otp": "222222"}, "pass")
                call = m.requests[("POST", URL(f"{BASE_URL}/user/login"))][0]
                assert call.kwargs["json"] == {"email": "a@b.com", "otp": "222222", "password": "pass"}
                assert call.kwargs["headers"]["X-DeviceId"] == "dev-1"

    @pytest.mark.asyncio
    async def test_login_by_no_records(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/login", payload=make_success_response())
                resp = await svc.login_by({"email": "a@b.com"}, "pass")
                assert svc.auth_token == ""  # unchanged


class TestLogout:
    @pytest.mark.asyncio
    async def test_logout(self):
        async with DmartService(BASE_URL) as svc:
            svc.auth_token = "tok"
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/logout", payload=make_success_response())
                resp = await svc.logout()
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# User management
# ---------------------------------------------------------------------------
class TestUserManagement:
    @pytest.mark.asyncio
    async def test_create_user(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/create", payload=make_success_response())
                resp = await svc.create_user({"shortname": "new"})
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_create_user_with_chosen_shortname_and_codes(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/create", payload=make_success_response())
                attrs = {"email": "a@b.com", "password": "Str0ng!Pass", "email_otp": "123456"}
                await svc.create_user({"attributes": attrs}, shortname="auto")
                sent = m.requests[("POST", URL(f"{BASE_URL}/user/create"))][0].kwargs["json"]
                assert sent == {"shortname": "auto", "attributes": attrs}

    @pytest.mark.asyncio
    async def test_update_user(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/profile", payload=make_success_response())
                resp = await svc.update_user({"displayname": "New Name"})
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_check_existing(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/check-existing?email=a@b.com", payload=make_success_response())
                resp = await svc.check_existing("email", "a@b.com")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_validate_password(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/validate_password", payload=make_success_response())
                resp = await svc.validate_password("Str0ng!Pass")
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
class TestGetProfile:
    @pytest.mark.asyncio
    async def test_caches_roles_and_permissions(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/profile", payload=make_profile_response(
                    roles=["editor"], permissions={"s:/:content": {"allowed_actions": ["view"]}},
                ))
                resp = await svc.get_profile()
                assert svc.current_user_roles == ["editor"]
                assert svc.current_user_permissions == {"s:/:content": {"allowed_actions": ["view"]}}
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_failed_profile_does_not_cache(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/profile", payload=make_failed_response())
                with pytest.raises(DmartException):
                    await svc.get_profile()
                assert svc.current_user_roles == []
                assert svc.current_user_permissions == {}

    @pytest.mark.asyncio
    async def test_keeps_cached_permissions_when_profile_has_none(self):
        profile = make_profile_response(roles=["editor"])
        del profile["records"][0]["attributes"]["permissions"]
        async with DmartService(BASE_URL) as svc:
            svc.current_user_permissions = PERMISSIONS
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/profile", payload=profile)
                await svc.get_profile()
                assert svc.current_user_permissions == PERMISSIONS
                assert svc.current_user_roles == ["editor"]


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------
PERMISSIONS = {"demo:content:content": {"allowed_actions": ["view"]}}
# What a dmart without GET /user/permissions sends: the unmatched-route rewrite.
INVALID_ROUTE = make_failed_response(code=230, message="Route not found: GET /user/permissions")


class TestGetPermissions:
    @pytest.mark.asyncio
    async def test_reads_the_permissions_route(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/permissions", payload={
                    "status": "success", "attributes": {"permissions": PERMISSIONS},
                })
                assert await svc.get_permissions() == PERMISSIONS
                assert svc.current_user_permissions == PERMISSIONS

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [422, 404])
    async def test_older_server_is_answered_from_the_profile(self, status):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/permissions", status=status, payload=INVALID_ROUTE)
                m.get(f"{BASE_URL}/user/profile", payload=make_profile_response(permissions=PERMISSIONS))
                assert await svc.get_permissions() == PERMISSIONS
                assert svc.current_user_permissions == PERMISSIONS

    @pytest.mark.asyncio
    async def test_bare_404_is_answered_from_the_profile(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/permissions", status=404, body="Not Found", content_type="text/plain")
                m.get(f"{BASE_URL}/user/profile", payload=make_profile_response(permissions=PERMISSIONS))
                assert await svc.get_permissions() == PERMISSIONS

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status,code", [(401, 49), (422, 400)])
    async def test_other_failures_raise(self, status, code):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/user/permissions", status=status, payload=make_failed_response(code=code))
                with pytest.raises(DmartException):
                    await svc.get_permissions()
                assert svc.current_user_permissions == {}


# ---------------------------------------------------------------------------
# Query / CSV / Spaces / Children
# ---------------------------------------------------------------------------
class TestSemanticSearch:
    @pytest.mark.asyncio
    async def test_posts_the_request_and_keeps_the_facets(self):
        answer = {
            "status": "success",
            "records": [{"resource_type": "content", "shortname": "iphone", "subpath": "/products",
                         "attributes": {"similarity": 0.82, "uri": "dmart://shop/products/iphone"}}],
            "attributes": {"returned": 1, "matched": 3,
                           "facets": {"payload.body.brand": [{"value": "Apple", "count": 2}]}},
        }
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/semantic-search", payload=answer)
                resp = await svc.semantic_search(SemanticSearchRequest(
                    query="phone with a good camera", space_name="shop", mode="hybrid",
                    search="@payload.body.price:[100 500]", facets=["@payload.body.brand"], limit=5))
                sent = m.requests[("POST", URL(f"{BASE_URL}/managed/semantic-search"))][0].kwargs["json"]
                assert sent == {"query": "phone with a good camera", "space_name": "shop", "mode": "hybrid",
                                "search": "@payload.body.price:[100 500]", "facets": ["@payload.body.brand"],
                                "limit": 5}
                assert resp.records[0].attributes["similarity"] == 0.82
                assert resp.attributes["facets"]["payload.body.brand"] == [{"value": "Apple", "count": 2}]

    @pytest.mark.asyncio
    async def test_sends_only_what_was_given(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/semantic-search",
                       payload={"status": "success", "records": [], "attributes": {"returned": 0, "matched": 0}})
                await svc.semantic_search(SemanticSearchRequest(query="refunds"))
                sent = m.requests[("POST", URL(f"{BASE_URL}/managed/semantic-search"))][0].kwargs["json"]
                assert sent == {"query": "refunds"}


# ---------------------------------------------------------------------------
class TestQuery:
    @pytest.mark.asyncio
    async def test_query_managed(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/query", payload=make_success_response())
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                resp = await svc.query(q)
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_query_public_scope(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/public/query", payload=make_success_response())
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                resp = await svc.query(q, scope="public")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_query_with_join_serializes_body(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/query", payload=make_success_response())
                sub = QueryRequest(
                    type=QueryType.subpath, space_name="shop", subpath="customers",
                    search="", retrieve_json_payload=True,
                )
                q = QueryRequest(
                    type=QueryType.subpath, space_name="shop", subpath="orders",
                    search="", retrieve_json_payload=True,
                    join=[JoinQuery(
                        join_on="payload.body.customer:shortname", alias="customer",
                        query=sub, type=JoinType.left,
                    )],
                )
                resp = await svc.query(q)
                assert resp.status == "success"
                # the serialized request body must actually carry the join
                sent = m.requests[("POST", URL(f"{BASE_URL}/managed/query"))][0].kwargs["json"]
                assert isinstance(sent["join"], list)
                assert sent["join"][0]["join_on"] == "payload.body.customer:shortname"
                assert sent["join"][0]["alias"] == "customer"
                assert sent["join"][0]["type"] == "left"
                assert sent["join"][0]["query"]["subpath"] == "customers"

    @pytest.mark.asyncio
    async def test_query_join_results_in_attributes(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                joined_record = {
                    "resource_type": "content",
                    "shortname": "order1",
                    "subpath": "orders",
                    "attributes": {
                        "join": {
                            "customer": [{
                                "resource_type": "content",
                                "shortname": "cust1",
                                "subpath": "customers",
                                "attributes": {},
                            }],
                        },
                    },
                }
                m.post(
                    f"{BASE_URL}/managed/query",
                    payload=make_success_response(records=[joined_record]),
                )
                q = QueryRequest(type=QueryType.subpath, space_name="shop", subpath="orders", search="")
                resp = await svc.query(q)
                assert resp.status == "success"
                rec = resp.records[0]
                assert "join" in rec.attributes
                assert rec.attributes["join"]["customer"][0]["shortname"] == "cust1"

    @pytest.mark.asyncio
    async def test_query_right_join_origin_passthrough(self):
        # right/outer joins append unmatched right records carrying
        # attributes["join"]["_join_origin"] == "right". The client does not
        # model this specially; it must pass through intact (attributes is
        # Dict[str, Any] + extra="allow"). Covers a response variant a server
        # supporting right/outer joins emits.
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                appended_right = {
                    "resource_type": "content",
                    "shortname": "cust_unmatched",
                    "subpath": "customers",
                    "attributes": {"join": {"customer": [], "_join_origin": "right"}},
                }
                m.post(
                    f"{BASE_URL}/managed/query",
                    payload=make_success_response(records=[appended_right]),
                )
                q = QueryRequest(
                    type=QueryType.subpath, space_name="shop", subpath="orders", search="",
                    join=[JoinQuery(
                        join_on="payload.body.customer:shortname", alias="customer",
                        type=JoinType.right,
                    )],
                )
                resp = await svc.query(q)
                assert resp.status == "success"
                rec = resp.records[0]
                assert rec.attributes["join"]["_join_origin"] == "right"
                assert rec.attributes["join"]["customer"] == []

    @pytest.mark.asyncio
    async def test_csv_returns_the_csv_text(self):
        # dmart answers the file itself as text/csv, not a JSON envelope.
        csv_body = "shortname,uuid\nalpha,1\nbeta,2\n"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/csv", body=csv_body, content_type="text/csv")
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                text = await svc.csv(q)
                assert text == csv_body

    @pytest.mark.asyncio
    async def test_csv_refusal_raises_with_the_server_error(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/csv", status=400, payload={
                    "status": "failed",
                    "error": {"type": "request", "code": 202, "message": "empty body", "info": []},
                })
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                with pytest.raises(DmartException) as exc_info:
                    await svc.csv(q)
                assert exc_info.value.status_code == 400
                assert exc_info.value.error.code == 202

    @pytest.mark.asyncio
    async def test_csv_non_json_failure_raises(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/csv", status=502, body="Bad Gateway", content_type="text/html")
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                with pytest.raises(DmartException) as exc_info:
                    await svc.csv(q)
                assert exc_info.value.status_code == 502

    @pytest.mark.asyncio
    async def test_csv_preview(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/csv?preview=1", payload=make_success_response())
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                resp = await svc.csv(q, preview=True)
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_query_leaves_out_limit_validate_schema_and_unset_fields(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/query", payload=make_success_response())
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                await svc.query(q)
                sent = m.requests[("POST", URL(f"{BASE_URL}/managed/query"))][0].kwargs["json"]
                assert "limit" not in sent
                assert "validate_schema" not in sent
                assert "sort_by" not in sent and "join" not in sent
                assert sent["offset"] == 0

    @pytest.mark.asyncio
    async def test_query_sends_explicit_limit(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/query", payload=make_success_response())
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="", limit=-1)
                await svc.query(q)
                sent = m.requests[("POST", URL(f"{BASE_URL}/managed/query"))][0].kwargs["json"]
                assert sent["limit"] == -1

    @pytest.mark.asyncio
    async def test_query_total_is_lower_bound(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                body = make_success_response()
                body["attributes"] = {"total": 100000, "returned": 10, "total_is_lower_bound": True}
                m.post(f"{BASE_URL}/managed/query", payload=body)
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                resp = await svc.query(q)
                assert resp.total_is_lower_bound is True

    @pytest.mark.asyncio
    async def test_query_exact_total(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                body = make_success_response()
                body["attributes"] = {"total": 3, "returned": 3}
                m.post(f"{BASE_URL}/managed/query", payload=body)
                q = QueryRequest(type=QueryType.search, space_name="s", subpath="/", search="")
                resp = await svc.query(q)
                assert resp.total_is_lower_bound is False

    @pytest.mark.asyncio
    async def test_get_spaces(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/query", payload=make_success_response())
                resp = await svc.get_spaces()
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_get_children(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/query", payload=make_success_response())
                resp = await svc.get_children("myspace", "/docs", limit=5, offset=0)
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_get_children_with_types(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/query", payload=make_success_response())
                resp = await svc.get_children(
                    "myspace", "/", restrict_types=[ResourceType.content, ResourceType.folder],
                )
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# Space / Request (actions)
# ---------------------------------------------------------------------------
class TestActions:
    def _make_action(self) -> ActionRequest:
        return ActionRequest(
            space_name="myspace",
            request_type=RequestType.create,
            records=[ActionRequestRecord(
                resource_type=ResourceType.content,
                shortname="doc",
                subpath="/",
                attributes={"title": "New"},
            )],
        )

    @pytest.mark.asyncio
    async def test_request(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/request", payload=make_success_response())
                resp = await svc.request(self._make_action())
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# append
# ---------------------------------------------------------------------------
class TestAppend:
    @pytest.mark.asyncio
    async def test_lines_go_as_one_append_record(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/request", payload=make_success_response())
                resp = await svc.append("demo", "/logs", "events", ResourceType.data_asset,
                                        lines=[{"a": 1}, "two"])
                assert resp.status == "success"
                sent = m.requests[("POST", URL(f"{BASE_URL}/managed/request"))][0].kwargs["json"]
                assert sent["request_type"] == "append"
                assert sent["space_name"] == "demo"
                record = sent["records"][0]
                assert (record["resource_type"], record["subpath"], record["shortname"]) == \
                    ("data_asset", "/logs", "events")
                assert record["attributes"] == {"lines": [{"a": 1}, "two"]}

    @pytest.mark.asyncio
    async def test_rows_go_as_they_are(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/request", payload=make_success_response())
                await svc.append("demo", "/people", "list", ResourceType.csv, rows=[["sara", 2], ["omar", None]])
                sent = m.requests[("POST", URL(f"{BASE_URL}/managed/request"))][0].kwargs["json"]
                assert sent["records"][0]["attributes"] == {"rows": [["sara", 2], ["omar", None]]}

    @pytest.mark.asyncio
    async def test_one_of_lines_or_rows(self):
        async with DmartService(BASE_URL) as svc:
            with pytest.raises(ValueError):
                await svc.append("demo", "/logs", "events", ResourceType.data_asset)
            with pytest.raises(ValueError):
                await svc.append("demo", "/logs", "events", ResourceType.data_asset, lines=[1], rows=[[1]])


# ---------------------------------------------------------------------------
# retrieve_entry
# ---------------------------------------------------------------------------
class TestRetrieveEntry:
    @pytest.mark.asyncio
    async def test_success(self):
        url = f"{BASE_URL}/managed/entry/content/myspace/docs/doc1?retrieve_json_payload=False&retrieve_attachments=False"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(url, payload=make_entry_response())
                entry = await svc.retrieve_entry(
                    ResourceType.content, "myspace", "docs", "doc1",
                )
                assert isinstance(entry, ResponseEntry)
                assert entry.uuid == "abc-123"
                assert entry.shortname == "myentry"

    @pytest.mark.asyncio
    async def test_with_options(self):
        url = f"{BASE_URL}/public/entry/folder/sp/sub/sn?retrieve_json_payload=True&retrieve_attachments=True"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(url, payload=make_entry_response())
                entry = await svc.retrieve_entry(
                    ResourceType.folder, "sp", "sub", "sn",
                    retrieve_json_payload=True,
                    retrieve_attachments=True,
                    scope="public",
                )
                assert isinstance(entry, ResponseEntry)

    @pytest.mark.asyncio
    async def test_validate_schema_is_deprecated_and_not_sent(self):
        url = f"{BASE_URL}/managed/entry/content/s/p/n?retrieve_json_payload=False&retrieve_attachments=False"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(url, payload=make_entry_response())
                with pytest.warns(DeprecationWarning, match="validate_schema"):
                    await svc.retrieve_entry(ResourceType.content, "s", "p", "n", validate_schema=True)
                sent_url = str(list(m.requests.keys())[0][1])
                assert "validate_schema" not in sent_url

    def test_permissions_cache_is_a_dict_before_any_fetch(self):
        svc = DmartService(BASE_URL)
        assert svc.current_user_permissions.get("s:/:content") is None

    @pytest.mark.asyncio
    async def test_failed_raises(self):
        url = f"{BASE_URL}/managed/entry/content/s/p/n?retrieve_json_payload=False&retrieve_attachments=False"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(url, payload=make_failed_response())
                with pytest.raises(DmartException):
                    await svc.retrieve_entry(ResourceType.content, "s", "p", "n")

    @pytest.mark.asyncio
    async def test_client_error_raises(self):
        url = f"{BASE_URL}/managed/entry/content/s/p/n?retrieve_json_payload=False&retrieve_attachments=False"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(url, exception=aiohttp.ClientError("timeout"))
                with pytest.raises(DmartException) as exc_info:
                    await svc.retrieve_entry(ResourceType.content, "s", "p", "n")
                assert exc_info.value.status_code == 500


# ---------------------------------------------------------------------------
# upload_with_payload
# ---------------------------------------------------------------------------
class TestUploadWithPayload:
    @pytest.mark.asyncio
    async def test_basic_upload(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/resource_with_payload", payload=make_success_response())
                fake_file = io.BytesIO(b"file content")
                resp = await svc.upload_with_payload(
                    space_name="myspace",
                    subpath="/uploads",
                    shortname="file1",
                    resource_type=ResourceType.media,
                    payload_file=fake_file,
                )
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_upload_with_content_type_and_schema(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/managed/resource_with_payload", payload=make_success_response())
                resp = await svc.upload_with_payload(
                    space_name="s",
                    subpath="/",
                    shortname="f",
                    resource_type=ResourceType.json,
                    payload_file=io.BytesIO(b"{}"),
                    content_type=ContentType.json,
                    schema_shortname="myschema",
                )
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# get_attachment_url (sync, no HTTP)
# ---------------------------------------------------------------------------
class TestGetAttachmentUrl:
    def test_basic(self):
        svc = DmartService(BASE_URL)
        url = svc.get_attachment_url(
            ResourceType.media, "sp", "sub", "parent", "child",
        )
        assert url == f"{BASE_URL}/managed/payload/media/sp/sub/parent/child"

    def test_with_ext(self):
        svc = DmartService(BASE_URL)
        url = svc.get_attachment_url(
            ResourceType.media, "sp", "sub", "parent", "child", ext=".png",
        )
        assert url.endswith("/child.png")

    def test_custom_scope(self):
        svc = DmartService(BASE_URL)
        url = svc.get_attachment_url(
            ResourceType.media, "sp", "sub", "p", "c", scope="public",
        )
        assert "/public/payload/" in url


# ---------------------------------------------------------------------------
# get_space_health / get_payload
# ---------------------------------------------------------------------------
class TestMiscEndpoints:
    @pytest.mark.asyncio
    async def test_get_space_health(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/managed/health/soft/myspace", payload=make_success_response())
                resp = await svc.get_space_health("myspace")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_get_space_health_hard(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/managed/health/hard/myspace", payload=make_success_response())
                resp = await svc.get_space_health("myspace", health_type="hard")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_get_client_config(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                body = make_success_response()
                body["attributes"] = {"otp_length": 6, "default_query_limit": 10, "username_rule_custom": False}
                m.get(f"{BASE_URL}/public/client-config", payload=body)
                resp = await svc.get_client_config()
                assert resp.attributes["otp_length"] == 6  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_get_payload(self):
        url = f"{BASE_URL}/managed/payload/content/sp/sub/doc.json"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(url, payload=make_success_response())
                resp = await svc.get_payload("content", "sp", "sub", "doc")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_get_payload_with_schema(self):
        url = f"{BASE_URL}/managed/payload/content/sp/sub/doc_article.json"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(url, payload=make_success_response())
                resp = await svc.get_payload("content", "sp", "sub", "doc", schema_shortname="_article")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_get_manifest(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/info/manifest", payload=make_success_response())
                resp = await svc.get_manifest()
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_get_settings(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.get(f"{BASE_URL}/info/settings", payload=make_success_response())
                resp = await svc.get_settings()
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# progress_ticket
# ---------------------------------------------------------------------------
class TestProgressTicket:
    @pytest.mark.asyncio
    async def test_basic(self):
        url = f"{BASE_URL}/managed/progress-ticket/sp/sub/t1/approve"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.put(url, payload=make_success_response())
                resp = await svc.progress_ticket("sp", "sub", "t1", "approve")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_with_resolution_and_comment(self):
        url = f"{BASE_URL}/managed/progress-ticket/sp/sub/t1/resolve"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.put(url, payload=make_success_response())
                resp = await svc.progress_ticket(
                    "sp", "sub", "t1", "resolve",
                    resolution="fixed", comment="done",
                )
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# submit
# ---------------------------------------------------------------------------
class TestSubmit:
    @pytest.mark.asyncio
    async def test_basic(self):
        url = f"{BASE_URL}/public/submit/sp/article/sub"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(url, payload=make_success_response())
                resp = await svc.submit("sp", "article", "sub", {"title": "hi"})
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_with_resource_type(self):
        url = f"{BASE_URL}/public/submit/sp/content/article/sub"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(url, payload=make_success_response())
                resp = await svc.submit(
                    "sp", "article", "sub", {"title": "hi"},
                    resource_type=ResourceType.content,
                )
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_with_workflow(self):
        url = f"{BASE_URL}/public/submit/sp/content/review/article/sub"
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(url, payload=make_success_response())
                resp = await svc.submit(
                    "sp", "article", "sub", {},
                    resource_type=ResourceType.content,
                    workflow_shortname="review",
                )
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# OTP / Password endpoints
# ---------------------------------------------------------------------------
class TestOtp:
    @pytest.mark.asyncio
    async def test_otp_request_msisdn(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.register, msisdn="+123456789")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_otp_request_email(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.register, email="a@b.com")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_otp_request_with_language(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.register, email="a@b.com", accept_language="ar")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_otp_request_verify_contact(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.verify_contact, email="a@b.com")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_otp_request_login(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.login, msisdn="+123")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_otp_request_login_with_language(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.login, email="x@y.com", accept_language="en")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_confirm_otp(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/verify-contact", payload=make_success_response())
                resp = await svc.confirm_otp("123456", msisdn="+123")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_confirm_otp_email(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/verify-contact", payload=make_success_response())
                resp = await svc.confirm_otp("654321", email="a@b.com")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_confirm_otp_change_with_password(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/verify-contact", payload=make_success_response())
                await svc.confirm_otp("654321", email="new@b.com", password="pw")
                sent = m.requests[("POST", URL(f"{BASE_URL}/user/verify-contact"))][0].kwargs["json"]
                assert sent == {"code": "654321", "email": "new@b.com", "password": "pw"}

    @pytest.mark.asyncio
    async def test_confirm_otp_change_with_current_code(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/verify-contact", payload=make_success_response())
                await svc.confirm_otp("654321", msisdn="+9647", current_code="111111")
                sent = m.requests[("POST", URL(f"{BASE_URL}/user/verify-contact"))][0].kwargs["json"]
                assert sent == {"code": "654321", "msisdn": "+9647", "current_code": "111111"}

    @pytest.mark.asyncio
    async def test_password_reset_confirm(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/password-reset-confirm", payload=make_success_response())
                resp = await svc.password_reset_confirm("123456", "N3w!Pass", email="a@b.com")
                assert resp.status == "success"
                sent = m.requests[("POST", URL(f"{BASE_URL}/user/password-reset-confirm"))][0].kwargs["json"]
                assert sent == {"otp": "123456", "password": "N3w!Pass", "email": "a@b.com"}

    @pytest.mark.asyncio
    async def test_password_reset_confirm_expired_code(self):
        from pydmart.enums import DmartErrorCode
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/password-reset-confirm", payload=make_failed_response(code=308, message="expired"))
                with pytest.raises(DmartException) as exc_info:
                    await svc.password_reset_confirm("123456", "N3w!Pass", shortname="u1")
                assert exc_info.value.error.code == DmartErrorCode.OTP_EXPIRED

    @pytest.mark.asyncio
    async def test_password_reset_request(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.reset, email="a@b.com")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_password_reset_request_msisdn(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.reset, msisdn="+111")
                assert resp.status == "success"

    @pytest.mark.asyncio
    async def test_password_reset_request_shortname(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(f"{BASE_URL}/user/otp-request", payload=make_success_response())
                resp = await svc.otp_request(OtpPurpose.reset, shortname="user1")
                assert resp.status == "success"


# ---------------------------------------------------------------------------
# Lazy session creation via _get_session
# ---------------------------------------------------------------------------
class TestLazySession:
    @pytest.mark.asyncio
    async def test_request_creates_session_lazily(self):
        svc = DmartService(BASE_URL)
        assert svc._session is None
        with aioresponses() as m:
            m.get(f"{BASE_URL}/info/manifest", payload=make_success_response())
            await svc.get_manifest()
        assert svc._session is not None
        await svc.close()


# ---------------------------------------------------------------------------
# A service's own token (client_credentials, dmart >= 1.8.0)
# ---------------------------------------------------------------------------
TOKEN_URL = f"{BASE_URL}/oidc/token"


def make_token_response(token="svc_tok", expires_in=600):
    return {"access_token": token, "token_type": "Bearer", "expires_in": expires_in}


class TestClientCredentials:
    @pytest.mark.asyncio
    async def test_sign_in_sends_the_form_and_keeps_the_token(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(TOKEN_URL, payload=make_token_response("svc_tok"))
                answer = await svc.login_client_credentials("billing", "s3cret", resource="https://api.example.com")
                assert answer["access_token"] == "svc_tok"
                assert svc.auth_token == "svc_tok"
                form = m.requests[("POST", URL(TOKEN_URL))][0].kwargs["data"]
                assert form == {"grant_type": "client_credentials", "client_id": "billing",
                                "client_secret": "s3cret", "resource": "https://api.example.com"}

    @pytest.mark.asyncio
    async def test_a_due_token_is_renewed_before_the_request(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(TOKEN_URL, payload=make_token_response("first"))
                m.post(TOKEN_URL, payload=make_token_response("second"))
                m.get(f"{BASE_URL}/user/profile", payload=make_profile_response())
                await svc.login_client_credentials("billing", "s3cret")
                svc._renew_at = 0.0  # due now
                await svc.get_profile()
                assert svc.auth_token == "second"
                sent = m.requests[("GET", URL(f"{BASE_URL}/user/profile"))][0].kwargs["headers"]
                assert sent["Authorization"] == "Bearer second"
                assert len(m.requests[("POST", URL(TOKEN_URL))]) == 2

    @pytest.mark.asyncio
    async def test_a_token_not_yet_due_is_kept(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(TOKEN_URL, payload=make_token_response("first", expires_in=600))
                m.get(f"{BASE_URL}/user/profile", payload=make_profile_response())
                await svc.login_client_credentials("billing", "s3cret")
                await svc.get_profile()
                assert svc.auth_token == "first"
                assert len(m.requests[("POST", URL(TOKEN_URL))]) == 1

    @pytest.mark.asyncio
    async def test_concurrent_requests_share_one_renewal(self):
        import asyncio
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(TOKEN_URL, payload=make_token_response("first"))
                m.post(TOKEN_URL, payload=make_token_response("second"))
                m.get(f"{BASE_URL}/user/profile", payload=make_profile_response(), repeat=True)
                await svc.login_client_credentials("billing", "s3cret")
                svc._renew_at = 0.0
                await asyncio.gather(*(svc.get_profile() for _ in range(5)))
                assert len(m.requests[("POST", URL(TOKEN_URL))]) == 2

    @pytest.mark.asyncio
    async def test_a_refusal_carries_the_oauth_error(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(TOKEN_URL, status=401,
                       payload={"error": "invalid_client", "error_description": "unknown client or wrong secret"})
                with pytest.raises(DmartException) as exc_info:
                    await svc.login_client_credentials("billing", "wrong")
                assert exc_info.value.status_code == 401
                assert exc_info.value.error.message.startswith("invalid_client")
                assert svc.auth_token == ""

    @pytest.mark.asyncio
    async def test_setting_the_token_by_hand_ends_renewal(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post(TOKEN_URL, payload=make_token_response("first"))
                m.get(f"{BASE_URL}/user/profile", payload=make_profile_response())
                await svc.login_client_credentials("billing", "s3cret")
                svc.auth_token = "mine"
                svc._renew_at = 0.0
                await svc.get_profile()
                assert svc.auth_token == "mine"
                assert len(m.requests[("POST", URL(TOKEN_URL))]) == 1

    @pytest.mark.asyncio
    async def test_token_url_can_point_elsewhere(self):
        async with DmartService(BASE_URL) as svc:
            with aioresponses() as m:
                m.post("https://id.example.com/oidc/token", payload=make_token_response("elsewhere"))
                await svc.login_client_credentials("billing", "s3cret", token_url="https://id.example.com/oidc/token")
                assert svc.auth_token == "elsewhere"
