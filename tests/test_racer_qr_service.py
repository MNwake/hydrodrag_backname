from types import SimpleNamespace
from unittest.mock import MagicMock

from core.services.racer_qr_service import ensure_qr_code, regenerate_qr_code


class TestRacerQrService:
    def test_ensure_generates_when_missing(self):
        reg = SimpleNamespace(qr_code=None, save=MagicMock())
        code = ensure_qr_code(reg)
        assert len(code) == 32
        assert reg.qr_code == code
        reg.save.assert_called_once()

    def test_regenerate_new_code(self):
        reg = SimpleNamespace(qr_code="oldcode", qr_sent_at="2020-01-01", save=MagicMock())
        new_code = regenerate_qr_code(reg)
        assert new_code != "oldcode"
        assert reg.qr_sent_at is None
