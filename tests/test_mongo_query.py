from types import SimpleNamespace
from unittest.mock import MagicMock

from utils.mongo_query import first_with_related


class TestFirstWithRelated:
    def test_returns_first_row(self):
        doc = SimpleNamespace(id="1")
        qs = MagicMock()
        qs.select_related.return_value = [doc, SimpleNamespace(id="2")]
        assert first_with_related(qs) is doc

    def test_returns_none_when_empty(self):
        qs = MagicMock()
        qs.select_related.return_value = []
        assert first_with_related(qs) is None
