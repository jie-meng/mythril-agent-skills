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
