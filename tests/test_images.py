import os
import unittest
from unittest.mock import patch

import requests

from tibiawikisql import __version__
from tibiawikisql.tasks.images import IMAGE_COOKIE_VARIABLE, IMAGE_HOST, create_image_session


def get_sent_headers(url: str) -> dict[str, str]:
    """Get the headers an image session would send to a URL, without sending the request."""
    return create_image_session().prepare_request(requests.Request("GET", url)).headers


class TestCreateImageSession(unittest.TestCase):
    @patch.dict(os.environ)
    def test_identifies_as_tool_without_cookie(self):
        os.environ.pop(IMAGE_COOKIE_VARIABLE, None)

        headers = get_sent_headers(f"https://{IMAGE_HOST}/image.gif")

        self.assertEqual(f"tibiawikisql/{__version__}", headers["User-Agent"])
        self.assertNotIn("Cookie", headers)

    @patch.dict(os.environ, {IMAGE_COOKIE_VARIABLE: "example"})
    def test_cookie_is_only_sent_to_image_host(self):
        self.assertEqual("__cf_bm=example", get_sent_headers(f"https://{IMAGE_HOST}/image.gif")["Cookie"])
        self.assertNotIn("Cookie", get_sent_headers("https://tibia.fandom.com/api.php"))
        self.assertNotIn("Cookie", get_sent_headers(f"http://{IMAGE_HOST}/image.gif"))
