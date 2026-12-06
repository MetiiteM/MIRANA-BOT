from dataclasses import dataclass

IDENTITY_SCHEMA = "mirana_installation"
MAX_STOREFRONTS = 8


@dataclass(frozen=True, slots=True)
class StorefrontScope:
    bot_id: int
    installation_schema: str

    @property
    def schema(self) -> str:
        return f"mirana_bot_{self.bot_id}"
