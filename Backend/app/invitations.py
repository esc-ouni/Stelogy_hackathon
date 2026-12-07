import hashlib
import hmac
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote


class EmailConfigurationError(RuntimeError):
    pass


class EmailDeliveryError(RuntimeError):
    pass


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_verification_code(code: str) -> str:
    secret = os.getenv("INVITATION_CODE_SECRET", "").strip()
    if len(secret) < 32:
        raise EmailConfigurationError(
            "INVITATION_CODE_SECRET must contain at least 32 characters."
        )
    return hmac.new(secret.encode(), code.encode(), hashlib.sha256).hexdigest()


def new_invitation_token() -> str:
    return secrets.token_urlsafe(32)


def new_verification_code() -> str:
    return f"{secrets.randbelow(100_000_000):08d}"


def _send_email(recipient: str, subject: str, body: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM_EMAIL", "").strip()
    if not host or not sender:
        raise EmailConfigurationError("SMTP_HOST and SMTP_FROM_EMAIL must be configured.")

    try:
        port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError as exc:
        raise EmailConfigurationError("SMTP_PORT must be a valid port number.") from exc
    if not 1 <= port <= 65535:
        raise EmailConfigurationError("SMTP_PORT must be between 1 and 65535.")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    message.set_content(body)

    try:
        with smtplib.SMTP(host, port, timeout=15) as client:
            if os.getenv("SMTP_USE_TLS", "true").strip().lower() in {"1", "true", "yes"}:
                client.starttls(context=ssl.create_default_context())
            username = os.getenv("SMTP_USERNAME", "").strip()
            password = os.getenv("SMTP_PASSWORD", "")
            if username:
                client.login(username, password)
            client.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError("The invitation email could not be delivered.") from exc


def send_form_invitation(recipient: str, form_title: str, token: str) -> None:
    app_url = os.getenv("PUBLIC_APP_URL", "http://localhost:8080").rstrip("/")
    link = f"{app_url}/respond/{quote(token)}"
    _send_email(
        recipient,
        f"Form invitation: {form_title}",
        (
            f"You have been invited to complete '{form_title}'.\n\n"
            f"Open your private form link: {link}\n\n"
            "For your security, opening the link is not enough to access the form. "
            "You will need to request an email verification code."
        ),
    )


def send_verification_code(recipient: str, form_title: str, code: str) -> None:
    _send_email(
        recipient,
        f"Your verification code for {form_title}",
        (
            f"Your verification code is {code}.\n\n"
            "The code expires in 10 minutes and can be used only once."
        ),
    )
