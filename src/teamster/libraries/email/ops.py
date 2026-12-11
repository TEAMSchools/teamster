from itertools import batched
from pathlib import Path

from dagster import Config, OpExecutionContext, op

from teamster.libraries.email.resources import EmailResource


class SendEmailOpConfig(Config):
    subject: str
    text_body: str
    template_path: str | None = None


@op
def send_email_op(
    context: OpExecutionContext,
    config: SendEmailOpConfig,
    email: EmailResource,
    recipients,
):
    if config.template_path:
        alternative_args = (Path(config.template_path).read_text(), "html")
    else:
        alternative_args = None

    for i, batch in enumerate(batched(recipients, email.chunk_size, strict=False)):
        context.log.info(f"Processing batch {i} ({len(batch)} recipients)")

        email.send_message(
            subject=config.subject,
            from_email=email.user,
            bcc_emails=",".join([r["email"] for r in batch]),
            content_args=(config.text_body,),
            alternative_args=alternative_args,
        )
