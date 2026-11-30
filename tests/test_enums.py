"""Tests for pydmart.enums."""

import pytest
from pydmart.enums import (
    Status,
    Language,
    UserType,
    QueryType,
    SortType,
    RequestType,
    ResourceAttachmentType,
    ResourceType,
    ContentType,
    ContentTypeMedia,
)


class TestStatus:
    def test_values(self):
        assert Status.success == "success"
        assert Status.failed == "failed"

    def test_membership(self):
        assert len(Status) == 2

    def test_is_str(self):
        assert isinstance(Status.success, str)


class TestLanguage:
    def test_values(self):
        assert Language.arabic == "arabic"
        assert Language.english == "english"
        assert Language.kurdish == "kurdish"
        assert Language.french == "french"
        assert Language.turkish == "turkish"

    def test_count(self):
        assert len(Language) == 28

    def test_the_languages_csdmart_1_9_knows(self):
        assert [l.value for l in Language] == [
            "arabic",
            "english",
            "kurdish",
            "french",
            "turkish",
            "german",
            "spanish",
            "italian",
            "portuguese",
            "dutch",
            "russian",
            "ukrainian",
            "polish",
            "greek",
            "swedish",
            "chinese",
            "japanese",
            "korean",
            "hindi",
            "urdu",
            "bengali",
            "indonesian",
            "malay",
            "persian",
            "hebrew",
            "armenian",
            "azerbaijani",
            "syriac",
        ]


class TestUserType:
    def test_values(self):
        assert UserType.web == "web"
        assert UserType.mobile == "mobile"
        assert UserType.bot == "bot"
        assert UserType.admin == "admin"

    def test_count(self):
        assert len(UserType) == 4


class TestQueryType:
    EXPECTED = [
        "aggregation", "search", "subpath", "events", "history",
        "tags", "spaces", "counters", "reports", "attachments",
        "attachments_aggregation",
    ]

    def test_all_values_present(self):
        values = [e.value for e in QueryType]
        assert sorted(values) == sorted(self.EXPECTED)

    def test_count(self):
        assert len(QueryType) == 11

    def test_str_usage(self):
        assert f"type={QueryType.search}" == "type=search"


class TestSortType:
    def test_values(self):
        assert SortType.ascending == "ascending"
        assert SortType.descending == "descending"

    def test_count(self):
        assert len(SortType) == 2


class TestRequestType:
    EXPECTED = ["create", "update", "progress_ticket", "delete", "move", "update_acl", "assign", "append"]

    def test_all_values_present(self):
        values = [e.value for e in RequestType]
        assert sorted(values) == sorted(self.EXPECTED)

    def test_count(self):
        assert len(RequestType) == 8


class TestResourceAttachmentType:
    EXPECTED = ["json", "comment", "media", "relationship", "alteration", "csv", "parquet", "jsonl", "sqlite"]

    def test_all_values_present(self):
        values = [e.value for e in ResourceAttachmentType]
        assert sorted(values) == sorted(self.EXPECTED)

    def test_count(self):
        assert len(ResourceAttachmentType) == 9


class TestResourceType:
    def test_count(self):
        assert len(ResourceType) == 32

    @pytest.mark.parametrize("name,value", [
        ("user", "user"),
        ("group", "group"),
        ("folder", "folder"),
        ("schema", "schema"),
        ("content", "content"),
        ("ticket", "ticket"),
        ("space", "space"),
        ("post", "post"),
        ("notification", "notification"),
        ("data_asset", "data_asset"),
        ("lock", "lock"),
        ("log", "log"),
        ("reply", "reply"),
        ("share", "share"),
        ("integration", "integration"),
    ])
    def test_selected_values(self, name: str, value: str):
        assert ResourceType[name] == value


class TestContentType:
    EXPECTED = [
        "text", "html", "markdown", "json", "image", "python",
        "pdf", "audio", "video", "jsonl", "csv", "sqlite", "parquet", "binary",
    ]

    def test_all_values_present(self):
        values = [e.value for e in ContentType]
        assert sorted(values) == sorted(self.EXPECTED)

    def test_count(self):
        assert len(ContentType) == 14


class TestContentTypeMedia:
    EXPECTED = ["text", "html", "markdown", "image", "python", "pdf", "audio", "video"]

    def test_all_values_present(self):
        values = [e.value for e in ContentTypeMedia]
        assert sorted(values) == sorted(self.EXPECTED)

    def test_count(self):
        assert len(ContentTypeMedia) == 8

    def test_subset_of_content_type(self):
        """All ContentTypeMedia values should also appear in ContentType."""
        ct_values = {e.value for e in ContentType}
        for media in ContentTypeMedia:
            assert media.value in ct_values


class TestDmartErrorCode:
    def test_values_match_csdmart(self):
        from pydmart.enums import DmartErrorCode as C
        assert C.USER_ISNT_VERIFIED == 11
        assert C.PASSWORD_RESET_ERROR == 102
        assert C.USER_ACCOUNT_LOCKED == 110
        assert C.OTP_NEEDED == 115
        assert C.MISSING_DATA == 202
        assert C.INVALID_ROUTE == 230
        assert C.INVALID_TICKET_STATUS == 300
        assert C.OTP_INVALID == 307
        assert C.OTP_EXPIRED == 308
        assert C.NOT_ALLOWED == 401
        assert C.INVALID_DATA == 402
        assert C.CONFLICT == 409
        assert C.PASSWORD_HASHING_BUSY == 503
        assert C.REQUEST_TIMEOUT == 504
        assert C.INVALID_USERNAME_AND_PASS == 10
        assert C.SESSION == 50
        assert C.OTP_RESEND_BLOCKED == 103
        assert C.SHORTNAME_ALREADY_EXIST == 400
        assert C.DATA_SHOULD_BE_UNIQUE == 415

    def test_same_set_as_the_other_sdks(self):
        from pydmart.enums import DmartErrorCode as C
        assert len(C) == 21


class TestErrorType:
    def test_server(self):
        from pydmart.enums import ErrorType
        assert ErrorType.server == "server"
        assert ErrorType.request == "request"
