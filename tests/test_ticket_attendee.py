"""Attendee category defaults and admin-only rules."""

import pytest

from core.services.ticket_attendee import (
    category_for_mobile_ticket,
    normalize_admin_attendee_category,
    read_attendee_category,
)
from types import SimpleNamespace


class TestTicketAttendeeCategory:
    def test_mobile_always_spectator(self):
        assert category_for_mobile_ticket() == "spectator"

    def test_admin_defaults_to_spectator(self):
        assert normalize_admin_attendee_category(None) == "spectator"
        assert normalize_admin_attendee_category("") == "spectator"

    def test_admin_vendor_sponsor_vip(self):
        assert normalize_admin_attendee_category("vendor") == "vendor"
        assert normalize_admin_attendee_category("VIP") == "vip"

    def test_admin_invalid_rejected(self):
        with pytest.raises(ValueError):
            normalize_admin_attendee_category("racer")

    def test_read_legacy_document_without_field(self):
        doc = SimpleNamespace(attendee_category=None)
        assert read_attendee_category(doc) == "spectator"

    def test_read_existing_category(self):
        doc = SimpleNamespace(attendee_category="sponsor")
        assert read_attendee_category(doc) == "sponsor"
