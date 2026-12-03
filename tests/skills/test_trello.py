"""Tests for trello skill scripts.

Covers pure helpers and formatters only (no API/network calls) plus the
skills_check registration for the two Trello credentials.
"""

from __future__ import annotations

import pytest

from pathlib import Path

HEX_ID = "674455247963eacb6c884ff3"
SHORT_LINK = "DM9WKg6B"


class TestExtractId:
    """Tests for trello_api.extract_id."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from trello_api import extract_id

        self.fn = extract_id

    def test_bare_hex_id(self):
        assert self.fn(HEX_ID) == HEX_ID

    def test_bare_short_link(self):
        assert self.fn(SHORT_LINK) == SHORT_LINK

    def test_card_url(self):
        url = f"https://trello.com/c/{SHORT_LINK}/123-some-title"
        assert self.fn(url) == SHORT_LINK

    def test_board_url(self):
        url = f"https://trello.com/b/{SHORT_LINK}/some-board"
        assert self.fn(url) == SHORT_LINK

    def test_whitespace_trimmed(self):
        assert self.fn(f"  {HEX_ID}\n") == HEX_ID

    def test_invalid_returns_none(self):
        assert self.fn("not-an-id") is None
        assert self.fn("") is None


class TestParseId:
    """Tests for trello_api.parse_id."""

    def test_valid(self):
        from trello_api import parse_id

        assert parse_id(HEX_ID) == HEX_ID

    def test_missing_exits(self, capsys):
        from trello_api import parse_id

        with pytest.raises(SystemExit):
            parse_id("not-an-id")
        assert "cannot find a Trello ID" in capsys.readouterr().err


class TestParseCsv:
    """Tests for trello_api.parse_csv."""

    def test_comma_separated(self):
        from trello_api import parse_csv

        assert parse_csv(" a , b ,, c ") == ["a", "b", "c"]

    def test_empty(self):
        from trello_api import parse_csv

        assert parse_csv("") == []
        assert parse_csv(None) == []


class TestBuildAuthParams:
    """Tests for trello_api.build_auth_params."""

    def test_only_key_and_token(self):
        from trello_api import build_auth_params

        assert build_auth_params("mykey", "mytoken") == {
            "key": "mykey",
            "token": "mytoken",
        }


class TestCredentials:
    """Tests for trello_api credential handling."""

    def test_cred_help_has_url_and_both_vars(self):
        from trello_api import CRED_HELP, CRED_URL, KEY_ENV, TOKEN_ENV

        assert CRED_URL in CRED_HELP
        assert KEY_ENV in CRED_HELP
        assert TOKEN_ENV in CRED_HELP

    def test_get_credentials_returns_pair_in_order(self, monkeypatch):
        import trello_api

        monkeypatch.setenv(trello_api.KEY_ENV, "key-value-1234")
        monkeypatch.setenv(trello_api.TOKEN_ENV, "token-value-5678")
        assert trello_api.get_credentials() == ("key-value-1234", "token-value-5678")

    def test_missing_both_names_both(self, monkeypatch, capsys):
        import trello_api

        monkeypatch.delenv(trello_api.KEY_ENV, raising=False)
        monkeypatch.delenv(trello_api.TOKEN_ENV, raising=False)
        with pytest.raises(SystemExit):
            trello_api.get_credentials()
        err = capsys.readouterr().err
        assert trello_api.KEY_ENV in err
        assert trello_api.TOKEN_ENV in err
        assert trello_api.CRED_URL in err

    def test_missing_one_names_only_that_one(self, monkeypatch, capsys):
        import trello_api

        monkeypatch.setenv(trello_api.KEY_ENV, "key-value-1234")
        monkeypatch.delenv(trello_api.TOKEN_ENV, raising=False)
        with pytest.raises(SystemExit):
            trello_api.get_credentials()
        err = capsys.readouterr().err
        assert trello_api.TOKEN_ENV in err


class TestFormatters:
    """Tests for pure markdown formatters."""

    def test_format_boards(self):
        from trello_api import format_boards

        out = format_boards(
            [{"name": "My Board", "id": HEX_ID, "shortLink": SHORT_LINK, "url": "https://x"}]
        )
        assert "Boards (1)" in out
        assert "My Board" in out
        assert HEX_ID in out

    def test_format_boards_empty(self):
        from trello_api import format_boards

        assert "(none)" in format_boards([])

    def test_format_lists(self):
        from trello_api import format_lists

        out = format_lists([{"name": "To Do", "id": HEX_ID, "closed": False}])
        assert "Lists (1)" in out
        assert "To Do" in out
        assert "open" in out

    def test_format_cards(self):
        from trello_api import format_cards

        out = format_cards(
            [
                {
                    "name": "Fix | login",
                    "id": HEX_ID,
                    "shortLink": SHORT_LINK,
                    "due": None,
                    "labels": [{"name": "Bug"}],
                }
            ]
        )
        assert "Cards (1)" in out
        assert "Fix \\| login" in out
        assert "Bug" in out

    def test_format_card(self):
        from trello_api import format_card

        out = format_card(
            {
                "name": "Card",
                "id": HEX_ID,
                "shortLink": SHORT_LINK,
                "idBoard": "b" * 24,
                "idList": "l" * 24,
                "desc": "Body",
                "due": "2026-12-31",
                "closed": False,
                "labels": [{"name": "Bug"}],
                "idMembers": ["m" * 24],
            }
        )
        assert "## Card" in out
        assert "2026-12-31" in out
        assert "Body" in out
        assert "### Description" in out

    def test_format_comments(self):
        from trello_api import format_comments

        out = format_comments(
            [
                {
                    "id": "a" * 24,
                    "date": "2026-12-01T00:00:00Z",
                    "idMemberCreator": "m" * 24,
                    "data": {"text": "Looks good"},
                }
            ]
        )
        assert "Comments (1)" in out
        assert "Looks good" in out

    def test_format_labels(self):
        from trello_api import format_labels

        out = format_labels([{"name": "Bug", "id": HEX_ID, "color": "red"}])
        assert "Labels (1)" in out
        assert "Bug" in out
        assert "red" in out

    def test_format_members(self):
        from trello_api import format_members

        out = format_members([{"name": "Ada", "fullName": "Ada L", "id": HEX_ID, "username": "ada"}])
        assert "Members (1)" in out
        assert "Ada L" in out
        assert "ada" in out

    def test_format_search_results_accepts_plain_lists(self):
        from trello_api import format_search_results

        out = format_search_results({"cards": [{"name": "Found", "id": HEX_ID}]})
        assert "Cards (1)" in out
        assert "Found" in out
        assert "Boards (0)" in out

    def test_format_search_results_accepts_partial_wrapped(self):
        from trello_api import format_search_results

        out = format_search_results({"cards": {"results": [{"name": "Found", "id": HEX_ID}]}})
        assert "Cards (1)" in out
        assert "Found" in out

    def test_format_write_result(self):
        from trello_api import format_write_result

        out = format_write_result(
            "Created card",
            {"id": HEX_ID, "shortLink": SHORT_LINK, "url": "https://x"},
        )
        assert "Created card" in out
        assert SHORT_LINK in out
        assert "https://x" in out


EDGAR = {"id": "1" * 24, "username": "edgar57193889", "fullName": "Edgar"}
EDWARD = {"id": "2" * 24, "username": "edwardtan", "fullName": "Edward Tan"}
JIE = {"id": "3" * 24, "username": "jiemeng", "fullName": "Jie Meng"}
JOSE = {"id": "4" * 24, "username": "jose12", "fullName": "José García"}
WANG = {"id": "5" * 24, "username": "wangxm", "fullName": "王小明"}
BOARD = [EDGAR, EDWARD, JIE, JOSE, WANG]


class TestIsCardUrl:
    def test_card_url(self):
        from trello_api import is_card_url

        assert is_card_url(f"https://trello.com/c/{SHORT_LINK}/12-title")

    def test_board_url_and_bare_id(self):
        from trello_api import is_card_url

        assert not is_card_url(f"https://trello.com/b/{SHORT_LINK}/board")
        assert not is_card_url(SHORT_LINK)


class TestMemberMatching:
    @pytest.fixture(autouse=True)
    def _import(self):
        from trello_api import classify_matches, match_members, name_tokens, score_member

        self.match = match_members
        self.classify = classify_matches
        self.score = score_member
        self.tokens = name_tokens

    def top(self, query: str) -> tuple[str, str]:
        matches = self.match(query, BOARD)
        name = matches[0][1]["username"] if matches else ""
        return name, self.classify(matches)

    def test_name_tokens_strip_accents_keep_cjk(self):
        assert self.tokens("José  García-Ruiz") == ["jose", "garcia", "ruiz"]
        assert self.tokens("王小明") == ["王小明"]

    def test_display_name_resolves_to_generated_username(self):
        assert self.top("Edgar") == ("edgar57193889", "unique")
        assert self.top("edgar") == ("edgar57193889", "unique")

    def test_exact_username(self):
        assert self.top("edgar57193889") == ("edgar57193889", "unique")

    def test_first_or_last_name_and_reordered_full_name(self):
        assert self.top("Jie") == ("jiemeng", "unique")
        assert self.top("Meng Jie") == ("jiemeng", "unique")

    def test_accent_insensitive(self):
        assert self.top("jose") == ("jose12", "unique")
        assert self.top("Garcia") == ("jose12", "unique")

    def test_cjk_full_name(self):
        assert self.top("王小明") == ("wangxm", "unique")

    def test_shared_prefix_is_ambiguous(self):
        matches = self.match("Ed", BOARD)
        assert {m["username"] for _, m in matches} == {"edgar57193889", "edwardtan"}
        assert self.classify(matches) == "ambiguous"

    def test_typo_is_only_a_weak_candidate(self):
        name, verdict = self.top("Edgr")
        assert name == "edgar57193889"
        assert verdict == "ambiguous"

    def test_unknown_name_has_no_match(self):
        assert self.match("Bob", BOARD) == []
        assert self.classify([]) == "none"

    def test_empty_query_scores_zero(self):
        assert self.score("  ", EDGAR) == 0

    def test_same_first_name_is_ambiguous(self):
        board = [
            {"id": "a", "username": "edgarlee", "fullName": "Edgar Lee"},
            {"id": "b", "username": "edgarwong", "fullName": "Edgar Wong"},
        ]
        assert self.classify(self.match("Edgar", board)) == "ambiguous"
        assert self.match("Edgar Wong", board)[0][1]["username"] == "edgarwong"
        assert self.classify(self.match("Edgar Wong", board)) == "unique"


class TestFormatMemberMatches:
    def test_unique_prints_mention(self):
        from trello_api import format_member_matches, match_members

        out = format_member_matches("Edgar", match_members("Edgar", BOARD), len(BOARD))
        assert "@edgar57193889" in out
        assert "Verdict: UNIQUE" in out
        assert "1 of 5" in out

    def test_ambiguous_tells_agent_to_ask(self):
        from trello_api import format_member_matches, match_members

        out = format_member_matches("Ed", match_members("Ed", BOARD), len(BOARD))
        assert "Verdict: AMBIGUOUS" in out
        assert "ask the user" in out

    def test_no_match(self):
        from trello_api import format_member_matches

        out = format_member_matches("Bob", [], len(BOARD))
        assert "(none)" in out
        assert "Verdict: NO MATCH" in out


class TestSkillsCheckTrello:
    def test_registered_and_both_set_branch(self, monkeypatch, capsys):
        monkeypatch.setenv("TRELLO_API_KEY", "placeholder-key-1234")
        monkeypatch.setenv("TRELLO_API_TOKEN", "placeholder-token-5678")
        from mythril_agent_skills.cli import skills_check

        assert skills_check.SKILL_TRELLO == "trello"
        assert skills_check.SKILL_TRELLO in skills_check.CHECKABLE_SKILLS
        assert skills_check.check_trello(Path("/tmp/unused")) is True
        out = capsys.readouterr().out
        assert "TRELLO_API_KEY" in out
        assert "TRELLO_API_TOKEN" in out
        assert "placeholder-key-1234" not in out
        assert "placeholder-token-5678" not in out

    def test_missing_vars_prompt_and_print_link(self, monkeypatch, capsys):
        monkeypatch.delenv("TRELLO_API_KEY", raising=False)
        monkeypatch.delenv("TRELLO_API_TOKEN", raising=False)
        from mythril_agent_skills.cli import skills_check

        prompts: list[str] = []

        def fake_prompt(text: str, secret: bool = False) -> str | None:
            prompts.append(text)
            assert secret is True
            return None

        monkeypatch.setattr(skills_check, "_prompt_value", fake_prompt)
        assert skills_check.check_trello(Path("/tmp/unused")) is False
        out = capsys.readouterr().out
        assert "https://trello.com/app-key" in out
        assert "Token" in out
        assert len(prompts) == 2


LABELS = [
    {"id": "a" * 24, "name": "Bug", "color": "red"},
    {"id": "b" * 24, "name": "bug", "color": "orange"},
    {"id": "c" * 24, "name": "Feature", "color": "green"},
    {"id": "d" * 24, "name": "", "color": "blue"},
]


class TestResolveLabels:
    @pytest.fixture(autouse=True)
    def _import(self):
        from trello_api import resolve_labels

        self.func = resolve_labels

    def test_hex_id_passthrough(self):
        assert self.func([HEX_ID], LABELS) == [HEX_ID]

    def test_name_case_insensitive(self):
        assert self.func(["feature"], LABELS) == ["c" * 24]

    def test_unnamed_label_by_color(self):
        assert self.func(["Blue"], LABELS) == ["d" * 24]

    def test_ambiguous_name(self):
        with pytest.raises(ValueError, match="several"):
            self.func(["BUG"], LABELS)

    def test_unknown_lists_board_labels(self):
        with pytest.raises(ValueError, match="Feature \\[green\\]"):
            self.func(["Urgent"], LABELS)


class TestResolveMemberRefs:
    MEMBERS = [{"id": "e" * 24, "username": "edgar57193889", "fullName": "Edgar Lee"}]

    def test_username_and_at(self):
        from trello_api import resolve_member_refs

        assert resolve_member_refs(["@Edgar57193889", HEX_ID], self.MEMBERS) == ["e" * 24, HEX_ID]

    def test_display_name_refused(self):
        from trello_api import resolve_member_refs

        with pytest.raises(ValueError, match="find-member"):
            resolve_member_refs(["Edgar"], self.MEMBERS)


CHECKLISTS = [
    {
        "id": "1" * 24,
        "name": "Release",
        "pos": 2,
        "checkItems": [
            {"id": "11" * 12, "name": "Write changelog", "state": "complete", "pos": 1},
            {"id": "12" * 12, "name": "Tag release", "state": "incomplete", "pos": 2},
        ],
    },
    {
        "id": "2" * 24,
        "name": "QA",
        "pos": 1,
        "checkItems": [
            {"id": "21" * 12, "name": "Tag release notes reviewed", "state": "incomplete", "pos": 1},
        ],
    },
]


class TestChecklists:
    @pytest.fixture(autouse=True)
    def _import(self):
        import trello_api

        self.m = trello_api

    def test_progress(self):
        assert self.m.checklist_progress(CHECKLISTS[0]) == (1, 2)
        assert self.m.checklist_progress({"checkItems": []}) == (0, 0)

    def test_resolve_checklist_by_name_and_id(self):
        assert self.m.resolve_checklist(CHECKLISTS, "qa")["id"] == "2" * 24
        assert self.m.resolve_checklist(CHECKLISTS, "1" * 24)["name"] == "Release"

    def test_resolve_checklist_none_needs_single(self):
        with pytest.raises(ValueError, match="pass --checklist"):
            self.m.resolve_checklist(CHECKLISTS, None)
        assert self.m.resolve_checklist(CHECKLISTS[:1], None)["name"] == "Release"

    def test_item_exact_beats_substring(self):
        cl, item = self.m.resolve_check_item(CHECKLISTS, "tag release")
        assert item["id"] == "12" * 12 and cl["name"] == "Release"

    def test_item_unique_substring(self):
        _, item = self.m.resolve_check_item(CHECKLISTS, "changelog")
        assert item["id"] == "11" * 12

    def test_item_ambiguous_substring(self):
        with pytest.raises(ValueError, match="several items"):
            self.m.resolve_check_item(CHECKLISTS, "tag")

    def test_item_scoped_to_checklist(self):
        _, item = self.m.resolve_check_item(CHECKLISTS, "tag", "QA")
        assert item["id"] == "21" * 12

    def test_item_by_id_and_missing(self):
        _, item = self.m.resolve_check_item(CHECKLISTS, "21" * 12)
        assert item["name"].startswith("Tag release notes")
        with pytest.raises(ValueError, match="no check item"):
            self.m.resolve_check_item(CHECKLISTS, "deploy")

    def test_read_items(self):
        assert self.m.read_items([" a ", ""], "b\n\n c \n") == ["a", "b", "c"]
        assert self.m.read_items(None, None) == []

    def test_format_checklists_sorted_with_marks(self):
        out = self.m.format_checklists(CHECKLISTS)
        assert out.index("QA (0/1)") < out.index("Release (1/2)")
        assert "- [x] Write changelog" in out
        assert "- [ ] Tag release —" in out
        assert "(none)" in self.m.format_checklists([])


ATTACHMENTS = [
    {"id": "f1" * 12, "name": "shot.png", "isUpload": True, "mimeType": "image/png", "bytes": 2048,
     "url": "https://trello.com/1/cards/x/attachments/y/download/shot.png"},
    {"id": "f2" * 12, "name": "demo.mp4", "isUpload": True, "mimeType": "", "fileName": "demo.mp4",
     "bytes": 5 * 1024 * 1024, "url": "https://trello.com/1/cards/x/attachments/z/download/demo.mp4"},
    {"id": "f3" * 12, "name": "Spec", "isUpload": False, "url": "https://example.com/spec"},
]


class TestAttachments:
    @pytest.fixture(autouse=True)
    def _import(self):
        import trello_api

        self.m = trello_api

    def test_kind(self):
        kinds = [self.m.attachment_kind(a) for a in ATTACHMENTS]
        assert kinds == ["image", "video", "link"]
        assert self.m.attachment_kind({"isUpload": True, "mimeType": "application/pdf"}) == "pdf"
        assert self.m.attachment_kind({"isUpload": True, "name": "x.bin"}) == "other"

    def test_select_default_uploads_only(self):
        assert [a["name"] for a in self.m.select_attachments(ATTACHMENTS, [], None)] == ["shot.png", "demo.mp4"]

    def test_select_by_kind(self):
        assert [a["name"] for a in self.m.select_attachments(ATTACHMENTS, [], {"video"})] == ["demo.mp4"]

    def test_select_by_id_or_name(self):
        picked = self.m.select_attachments(ATTACHMENTS, ["SHOT.PNG", "f2" * 12], None)
        assert [a["name"] for a in picked] == ["shot.png", "demo.mp4"]

    def test_select_link_refused(self):
        with pytest.raises(ValueError, match="link attachment"):
            self.m.select_attachments(ATTACHMENTS, ["Spec"], None)
        with pytest.raises(ValueError, match="no attachment"):
            self.m.select_attachments(ATTACHMENTS, ["nope"], None)

    def test_format_attachments(self):
        out = self.m.format_attachments(ATTACHMENTS)
        assert "Attachments (3)" in out
        assert "image | image/png | 2.0 KB" in out
        assert "video" in out and "5.0 MB" in out
        assert "link | https://example.com/spec" in out

    def test_format_bytes(self):
        assert self.m.format_bytes(512) == "512 B"
        assert self.m.format_bytes(1536) == "1.5 KB"
        assert self.m.format_bytes(None) == "-"


class TestDownloadSafety:
    @pytest.fixture(autouse=True)
    def _import(self):
        import trello_api

        self.m = trello_api

    def test_trello_host(self):
        assert self.m.is_trello_host("trello.com")
        assert self.m.is_trello_host("API.Trello.com.")
        assert not self.m.is_trello_host("trello.com.evil.io")
        assert not self.m.is_trello_host("eviltrello.com")

    def test_check_download_url_accepts_attachment(self):
        self.m.check_download_url(ATTACHMENTS[0]["url"])

    @pytest.mark.parametrize(
        "url",
        [
            "http://trello.com/1/cards/x/attachments/y/download/a.png",
            "https://example.com/1/cards/x/attachments/y/download/a.png",
            "https://trello.com/1/members/me",
        ],
    )
    def test_check_download_url_refuses(self, url):
        with pytest.raises(ValueError, match="refusing download"):
            self.m.check_download_url(url)

    def test_oauth_header_shape(self):
        assert self.m.build_oauth_header("k", "t") == 'OAuth oauth_consumer_key="k", oauth_token="t"'

    def test_safe_filename(self):
        assert self.m.safe_filename("../../etc/passwd") == "passwd"
        assert self.m.safe_filename("a\\b\\c?.png") == "c_.png"
        assert self.m.safe_filename("..") == "attachment"
        assert self.m.safe_filename("", "fallback") == "fallback"
        assert self.m.safe_filename("截图 1.png") == "截图 1.png"

    def test_unique_path(self, tmp_path):
        taken: set[str] = set()
        assert self.m.unique_path(tmp_path, "a.png", taken).name == "a.png"
        assert self.m.unique_path(tmp_path, "A.png", taken).name == "A-2.png"
        assert self.m.unique_path(tmp_path, "README", taken).name == "README"
        assert self.m.unique_path(tmp_path, "README", taken).name == "README-2"

    def test_redirect_strips_auth_off_trello(self):
        import urllib.request

        handler = self.m._StripAuthOnForeignRedirect()
        for target, kept in (
            ("https://trello-attachments.s3.amazonaws.com/a.png", False),
            ("https://api.trello.com/1/x/download/a.png", True),
            ("http://trello.com/x", False),
        ):
            req = urllib.request.Request("https://trello.com/1/cards/x/attachments/y/download/a.png")
            req.add_header("Authorization", "OAuth secret")
            new = handler.redirect_request(req, None, 302, "Found", {}, target)
            assert new.has_header("Authorization") is kept, target


class TestMultipart:
    def test_body_layout(self):
        from trello_api import build_multipart

        body = build_multipart({"name": "Shot"}, "file", 'a"b.png', b"\x89PNG", "image/png", "BND")
        assert body.startswith(b"--BND\r\nContent-Disposition: form-data; name=\"name\"\r\n\r\nShot\r\n")
        assert b'name="file"; filename="a%22b.png"' in body
        assert b"Content-Type: image/png\r\n\r\n\x89PNG\r\n--BND--\r\n" in body

    def test_guess_mime(self):
        from trello_api import guess_mime_type

        assert guess_mime_type("x.png") == "image/png"
        assert guess_mime_type("x.unknownext") == "application/octet-stream"


class TestCardDetailFormatting:
    def test_full_card(self):
        from trello_api import format_card

        out = format_card(
            {
                "name": "Card",
                "start": "2026-12-01",
                "due": "2026-12-31",
                "dueReminder": 1440,
                "labels": [{"name": "Bug", "color": "red"}, {"name": "", "color": "blue"}],
                "members": [{"fullName": "Edgar Lee", "username": "edgar1"}],
                "idMembers": ["m" * 24],
                "checklists": CHECKLISTS,
                "attachments": ATTACHMENTS,
            }
        )
        assert "**Start**: 2026-12-01" in out
        assert "1 day(s) before" in out
        assert "Bug [red], (no name) [blue]" in out
        assert "Edgar Lee (@edgar1)" in out
        assert "m" * 24 not in out
        assert "### Checklists (2)" in out
        assert "### Attachments (3)" in out

    def test_reminder(self):
        from trello_api import format_reminder

        assert format_reminder(-1) == "none"
        assert format_reminder(0) == "at due time"
        assert format_reminder(120) == "2 hour(s) before"
        assert format_reminder(15) == "15 min before"


class TestCardComplete:
    def test_card_shows_complete_without_due(self):
        from trello_api import format_card

        out = format_card({"name": "Done", "dueComplete": True})
        assert "**Complete**: True" in out
        assert "**Due**" not in out

    def test_cards_list_marks_complete(self):
        from trello_api import format_cards

        out = format_cards([{"name": "A", "dueComplete": True}, {"name": "B", "dueComplete": False}])
        assert "- [x] **A**" in out
        assert "- **B**" in out


class TestAttachmentFilename:
    def test_decodes_trello_file_name(self):
        from trello_api import attachment_filename

        a = {"id": "x", "name": "截图 test.png", "fileName": "%E6%88%AA%E5%9B%BE_test.png"}
        assert attachment_filename(a) == "截图_test.png"

    def test_falls_back_to_name_then_id(self):
        from trello_api import attachment_filename

        assert attachment_filename({"id": "x", "name": "a/b.png"}) == "b.png"
        assert attachment_filename({"id": "x1"}) == "attachment-x1"
        assert attachment_filename({"id": "x", "fileName": "..%2F..%2Fevil.sh"}) == "evil.sh"
