import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail.backends.base import BaseEmailBackend


class EmailJSBackend(BaseEmailBackend):
    endpoint = "https://api.emailjs.com/api/v1.0/email/send"

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.service_id = settings.EMAILJS_SERVICE_ID
        self.template_id = settings.EMAILJS_TEMPLATE_ID
        self.public_key = settings.EMAILJS_PUBLIC_KEY
        self.private_key = settings.EMAILJS_PRIVATE_KEY
        if not all(
            (self.service_id, self.template_id, self.public_key, self.private_key)
        ):
            raise ImproperlyConfigured(
                "EmailJS requires service, template, public, and private keys."
            )

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages:
            if not message.recipients():
                continue
            try:
                self._send(message)
            except OSError:
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent

    def _send(self, message):
        if message.attachments or getattr(message, "alternatives", ()):
            raise ValueError("EmailJS backend supports plain-text messages only.")

        payload = {
            "service_id": self.service_id,
            "template_id": self.template_id,
            "user_id": self.public_key,
            "accessToken": self.private_key,
            "template_params": {
                "to_email": ", ".join(message.to),
                "cc_email": ", ".join(message.cc),
                "bcc_email": ", ".join(message.bcc),
                "subject": message.subject,
                "message_body": message.body,
            },
        }
        request = Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    raise OSError(
                        f"EmailJS returned unexpected HTTP status {response.status}."
                    )
        except HTTPError as exc:
            raise OSError(
                f"EmailJS rejected the message with HTTP status {exc.code}."
            ) from exc
