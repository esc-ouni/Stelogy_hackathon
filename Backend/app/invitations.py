import hashlib
import hmac
import json
import os
import secrets
from urllib.parse import quote

from aiosmtplib.errors import SMTPException
from fastapi_mail import ConnectionConfig, FastMail, MessageSchema, MessageType
from fastapi_mail.errors import ConnectionErrors
from pydantic import ValidationError


class EmailConfigurationError(RuntimeError):
    pass


class EmailDeliveryError(RuntimeError):
    pass


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_verification_code(code: str) -> str:
    return _hash_invitation_data(code)


def hash_invitation_draft(invitation_id: str, draft: dict[str, object]) -> str:
    return _hash_invitation_data(f"draft:{invitation_id}:{json.dumps(draft, sort_keys=True)}")


def _hash_invitation_data(value: str) -> str:
    secret = os.getenv("INVITATION_CODE_SECRET", "").strip()
    if len(secret) < 32:
        raise EmailConfigurationError(
            "INVITATION_CODE_SECRET must contain at least 32 characters."
        )
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def new_invitation_token() -> str:
    return secrets.token_urlsafe(32)


def new_verification_code() -> str:
    return f"{secrets.randbelow(100_000_000):08d}"


def _mail_config() -> ConnectionConfig:
    server = os.getenv("MAIL_SERVER", "").strip()
    sender = os.getenv("MAIL_FROM", "").strip()
    username = os.getenv("MAIL_USERNAME", "").strip()
    password = os.getenv("MAIL_PASSWORD", "")
    if not server or not sender:
        raise EmailConfigurationError("Set MAIL_SERVER and MAIL_FROM to enable email delivery.")
    if bool(username) != bool(password):
        raise EmailConfigurationError("Set both MAIL_USERNAME and MAIL_PASSWORD for SMTP authentication.")
    try:
        config = ConnectionConfig(
            MAIL_SERVER=server,
            MAIL_PORT=os.getenv("MAIL_PORT", "587"),
            MAIL_FROM=sender,
            MAIL_FROM_NAME="Formcraft",
            MAIL_USERNAME=username,
            MAIL_PASSWORD=password,
            MAIL_STARTTLS=os.getenv("MAIL_STARTTLS", "true"),
            MAIL_SSL_TLS=os.getenv("MAIL_SSL_TLS", "false"),
            USE_CREDENTIALS=bool(username),
            VALIDATE_CERTS=True,
            MAIL_DEBUG=0,
            SUPPRESS_SEND=0,
            TIMEOUT=15,
        )
    except ValidationError as exc:
        fields = ", ".join(sorted({str(error["loc"][0]) for error in exc.errors(include_input=False)}))
        raise EmailConfigurationError(f"Check the FastAPI-Mail settings for {fields}.") from None
    if not 1 <= config.MAIL_PORT <= 65535:
        raise EmailConfigurationError("MAIL_PORT must be between 1 and 65535.")
    if config.MAIL_STARTTLS and config.MAIL_SSL_TLS:
        raise EmailConfigurationError("Enable either MAIL_STARTTLS or MAIL_SSL_TLS for your mail server.")
    return config


async def _send_email(recipient: str, subject: str, body: str) -> None:
    config = _mail_config()
    try:
        message = MessageSchema(
            recipients=[recipient],
            subject=" ".join(subject.splitlines()),
            body=body,
            subtype=MessageType.plain,
        )
        await FastMail(config).send_message(message)
    except ConnectionErrors:
        raise EmailDeliveryError("Could not connect or authenticate to the configured email server.") from None
    except (OSError, SMTPException, ValidationError):
        raise EmailDeliveryError("The email could not be delivered. Check the recipient and email server.") from None


async def send_form_invitation(recipient: str, form_title: str, token: str) -> None:
    app_url = os.getenv("PUBLIC_APP_URL", "http://localhost:8080").rstrip("/")
    link = f"{app_url}/respond/{quote(token)}"
    await _send_email(
        recipient,
        f"Form invitation: {form_title}",
        (
            f"You have been invited to complete '{form_title}'.\n\n"
            f"Open your private form link: {link}\n\n"
            "Fill in the form, then enter the verification code sent to this email address "
            "to submit your response."
        ),
    )


async def send_verification_code(recipient: str, form_title: str, code: str) -> None:
    await _send_email(
        recipient,
        f"Your verification code for {form_title}",
        (
            f"Your verification code is {code}.\n\n"
            "The code expires in 10 minutes and can be used only once."
        ),
    )


async def send_review_invitation(recipient: str, submission_id: str) -> None:
    app_url = os.getenv("PUBLIC_APP_URL", "http://localhost:8080").rstrip("/")
    await _send_email(
        recipient,
        "An HR response needs your review",
        f"Sign in to review the submitted response: {app_url}/reviews/{quote(submission_id)}",
    )


async def send_review_rejection(recipient: str) -> None:
    await _send_email(
        recipient,
        "Your HR response was declined",
        "A reviewer declined your submission. Open the response in Formcraft for its current status.",
    )
