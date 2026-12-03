
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication

from django.template.loader import render_to_string
from django.conf import settings

import smtplib
import logging

logger = logging.getLogger(__name__)


def send_email_with_attachment(
    file_info,
    to_email,
    time,
    time_difference,
    subject=None,
    template_name="mail.html",
    context_extra=None
):

    gmail_user = "echhouss@gmail.com"
    gmail_pass = settings.GMAIL_PASSWORD

    if not gmail_pass:
        raise ValueError("GMAIL_PASSWORD is not configured")

    subject = subject or "🔓 Your Decrypted File is Attached!"

    context = {
        "time": time,
        "time_difference": time_difference,
        "file_name": f"attachment{file_info['ext']}"
    }

    if context_extra:
        context.update(context_extra)

    body_html = render_to_string(template_name, context)

    msg = MIMEMultipart()

    msg["Subject"] = subject.replace("\n", " ").strip()
    msg["From"] = gmail_user
    msg["To"] = to_email

    msg.attach(MIMEText(body_html, "html"))

    attachment = MIMEApplication(
        file_info["bytes"],
        Name=f"attachment{file_info['ext']}"
    )

    attachment.add_header(
        "Content-Disposition",
        "attachment",
        filename=f"attachment{file_info['ext']}"
    )

    msg.attach(attachment)

    try:

        logger.info("Connecting to Gmail SMTP")

        with smtplib.SMTP_SSL(
            "smtp.gmail.com",
            465,
            timeout=30
        ) as smtp:

            logger.info("SMTP connection established")

            smtp.login(gmail_user, gmail_pass)

            logger.info("Gmail authentication successful")

            response = smtp.send_message(msg)

            if response:
                logger.error("SMTP rejected recipients: %s", response)
                return False

            logger.info("SMTP accepted message for %s", to_email)

        return True

    except Exception:

        logger.exception("Email delivery failed")

        return False
