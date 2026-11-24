import asyncio
import json
from typing import cast

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import parse_authentication_credential_json
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    UserVerificationRequirement,
)

from app.core.errors import AuthorizationError
from app.models import Admin, AdminPasskey


async def descriptors(session: AsyncSession, admin_id: int) -> list[PublicKeyCredentialDescriptor]:
    keys = await session.scalars(
        select(AdminPasskey.credential_id).where(AdminPasskey.admin_id == admin_id)
    )
    return [PublicKeyCredentialDescriptor(id=key) for key in keys]


def authentication_options(
    rp_id: str,
    challenge: bytes,
    keys: list[PublicKeyCredentialDescriptor],
) -> dict[str, JsonValue]:
    options = generate_authentication_options(
        rp_id=rp_id,
        challenge=challenge,
        allow_credentials=keys,
        timeout=120_000,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return cast(dict[str, JsonValue], json.loads(options_to_json(options)))


def registration_options(
    rp_id: str,
    challenge: bytes,
    admin: Admin,
    keys: list[PublicKeyCredentialDescriptor],
) -> dict[str, JsonValue]:
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name="Mirana Bot",
        user_id=admin.id.to_bytes(8, "big"),
        user_name=admin.username,
        challenge=challenge,
        timeout=120_000,
        exclude_credentials=keys,
        authenticator_selection=AuthenticatorSelectionCriteria(
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    return cast(dict[str, JsonValue], json.loads(options_to_json(options)))


async def verify(
    session: AsyncSession,
    admin_id: int,
    credential: dict[str, JsonValue],
    *,
    origin: str,
    rp_id: str,
    challenge: bytes,
) -> bool:
    try:
        parsed = parse_authentication_credential_json(credential)
        if (
            parsed.response.user_handle is not None
            and parsed.response.user_handle != admin_id.to_bytes(8, "big")
        ):
            return False
        key = await session.get(
            AdminPasskey, parsed.raw_id, with_for_update=True, populate_existing=True
        )
        if key is None or key.admin_id != admin_id:
            return False
        result = await asyncio.to_thread(
            verify_authentication_response,
            credential=parsed,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=key.public_key,
            credential_current_sign_count=key.sign_count,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, TypeError, KeyError):
        return False
    key.sign_count = result.new_sign_count
    return True


async def register(
    session: AsyncSession,
    admin_id: int,
    credential: dict[str, JsonValue],
    *,
    origin: str,
    rp_id: str,
    challenge: bytes,
    label: str,
) -> AdminPasskey:
    try:
        result = await asyncio.to_thread(
            verify_registration_response,
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, TypeError, KeyError):
        raise AuthorizationError("The passkey response could not be verified.") from None
    if await session.get(AdminPasskey, result.credential_id) is not None:
        raise AuthorizationError("This passkey is already registered.")
    key = AdminPasskey(
        credential_id=result.credential_id,
        admin_id=admin_id,
        public_key=result.credential_public_key,
        sign_count=result.sign_count,
        label=label,
    )
    session.add(key)
    await session.flush()
    return key
