import hashlib
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from app.localization import current_language, translate


INVITATION_TOKEN_LENGTH = 43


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
        tls = os.getenv("SMTP_USE_TLS", "true").strip().lower() in {"1", "true", "yes"}
        if tls and port == 465:
            connection = smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context())
        else:
            connection = smtplib.SMTP(host, port, timeout=15)
        with connection as client:
            if tls and port != 465:
                client.starttls(context=ssl.create_default_context())
            username = os.getenv("SMTP_USERNAME", "").strip()
            password = os.getenv("SMTP_PASSWORD", "")
            if username:
                client.login(username, password)
            client.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError("The invitation email could not be delivered.") from exc


def send_dossier_notification(recipient: str, dossier_id: str, subject: str, *, language: str = "en") -> None:
    link = localized_link(f"dossiers/{dossier_id}", language)
    _send_email(recipient, translate(subject, language=language),
                translate("Open the dossier in RH Flow: {link}", language=language, link=link))


def send_signature_invitation(recipient: str, token: str, *, language: str = "en") -> None:
    _send_invitation(recipient, "sign", token, "Signature requested in RH Flow",
                     "Open your personal link to review the dossier and sign or refuse:", language)


def send_request_invitation(recipient: str, token: str, *, language: str = "en") -> None:
    _send_invitation(recipient, "fill", token, "Form to complete in RH Flow",
                     "Open your personal link to fill in and submit the form:", language)


def _send_invitation(recipient: str, path: str, token: str, subject: str, greeting: str, language: str) -> None:
    link = f"{localized_link(path, language)}#{token}"
    instructions = "On the page, request a one-time email code to verify your access."
    _send_email(recipient, translate(subject, language=language), "\n\n".join((
        translate(greeting, language=language), link, translate(instructions, language=language),
    )))


def localized_link(path: str, language: str) -> str:
    query = "?lang=fr" if language == "fr" else ""
    return f"{public_app_url()}/{path}{query}"


def public_app_url() -> str:
    app_url = os.getenv("PUBLIC_APP_URL", "http://localhost:8080").rstrip("/")
    try:
        origin = urlsplit(app_url)
    except ValueError as exc:
        raise EmailConfigurationError("Configure a valid application URL for email invitations.") from exc
    if not origin.hostname or origin.query or origin.fragment or origin.scheme not in {"https", "http"} or (
        origin.scheme != "https" and os.getenv("CLERK_ENVIRONMENT") == "production"
    ):
        raise EmailConfigurationError("Configure a valid application URL for email invitations. Production requires HTTPS.")
    return app_url


def send_access_code(recipient: str, code: str) -> None:
    language = current_language.get()
    _send_email(
        recipient,
        translate("Your RH Flow verification code", language=language),
        "\n\n".join((
            translate("Your one-time verification code is {code}.", language=language, code=code),
            translate("Enter it on the page you opened from your invitation. It expires in 10 minutes.", language=language),
        )),
    )
