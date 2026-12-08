import hashlib
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage


class EmailConfigurationError(RuntimeError):
    pass


class EmailDeliveryError(RuntimeError):
    pass


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_invitation_token() -> str:
    return secrets.token_urlsafe(32)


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


def send_dossier_notification(recipient: str, dossier_id: str, subject: str) -> None:
    app_url = os.getenv("PUBLIC_APP_URL", "http://localhost:8080").rstrip("/")
    _send_email(recipient, subject, f"Open the dossier in RH Flow: {app_url}/dossiers/{dossier_id}")


def send_signature_invitation(recipient: str, token: str) -> None:
    app_url = os.getenv("PUBLIC_APP_URL", "http://localhost:8080").rstrip("/")
    if not app_url.startswith("https://") and os.getenv("CLERK_ENVIRONMENT") == "production":
        raise EmailConfigurationError("Signature invitations require an HTTPS application URL.")
    _send_email(
        recipient,
        "Signature requested in RH Flow",
        f"Open your personal link to review the dossier and sign or refuse: {app_url}/sign#{token}",
    )
