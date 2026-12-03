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
