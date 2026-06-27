"""Supported government identification document types for event waivers."""


class GovernmentIdType:
    DRIVER_LICENSE = "driver_license"
    # Reserved for future expansion:
    # STATE_ID = "state_id"
    # PASSPORT = "passport"
    # MILITARY_ID = "military_id"

    ALL = frozenset({DRIVER_LICENSE})

    @classmethod
    def is_valid(cls, value: str) -> bool:
        return value in cls.ALL
