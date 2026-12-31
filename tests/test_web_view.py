from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from mybible.ui.screens import web_view


def test_player_pages_are_served_to_this_computer_under_their_key() -> None:
    url = web_view._serve("some-key", "<title>낭독</title>")
    assert url.startswith("http://localhost:")
    with urlopen(url + "?n=1", timeout=10) as response:
        assert response.read().decode("utf-8") == "<title>낭독</title>"
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    with pytest.raises(HTTPError):
        urlopen(url.rsplit("/", 1)[0] + "/another-key", timeout=10)
