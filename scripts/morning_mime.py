"""Create the same multipart body for no-send verification and SMTP delivery."""
import base64
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
import re

IMAGE_URL = re.compile(r'src="(data:image/png;base64,([A-Za-z0-9+/=]+))"')


def inline_parts(html, cid):
    """Replace the browser preview data URI with a message-local image reference."""
    images = IMAGE_URL.findall(html)
    if not images:
        if "data:image/" in html:
            raise ValueError("Invalid embedded image")
        return html, None
    if len(images)!=1 or html.count("data:image/")!=1:
        raise ValueError("Expected one inline risk chart")
    uri,encoded=images[0]
    png=base64.b64decode(encoded,validate=True)
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png)>300_000:
        raise ValueError("Unexpected beta image type or size")
    return html.replace(uri,"cid:"+cid),png


def compose(body,html,pdf,message_id):
    cid="beta-"+message_id.strip("<>")
    wire,png=inline_parts(html,cid)
    msg=EmailMessage()
    msg['Message-ID']=message_id
    msg.set_content(body)
    msg.add_alternative(wire,subtype='html')
    if png:
        msg.get_payload()[-1].add_related(png,maintype='image',subtype='png',
                                         disposition='inline',cid='<'+cid+'>')
    if pdf:
        msg.add_attachment(pdf,maintype='application',subtype='pdf',filename='Portfolio-review.pdf')
    return msg


def verify_message(body,html,pdf):
    """Round-trip the MIME structure without credentials, a recipient or a network call."""
    msg=compose(body,html,pdf,"<check@portfolio.invalid>")
    parsed=BytesParser(policy=policy.default).parsebytes(msg.as_bytes(policy=policy.SMTP))
    wire=parsed.get_body(('html',)).get_content()
    images=[p for p in parsed.walk() if p.get_content_type()=='image/png']
    assert len(images)==1 and images[0].get_content_disposition()=='inline'
    assert images[0]['Content-ID']=='<beta-check@portfolio.invalid>'
    assert wire.count('src="cid:beta-check@portfolio.invalid"')==1 and 'data:image/' not in wire
    assert images[0].get_payload(decode=True)==inline_parts(html,'check')[1]
    attachments=list(parsed.iter_attachments())
    assert len(attachments)==1 and attachments[0].get_content_type()=='application/pdf'
    assert attachments[0].get_payload(decode=True)==pdf
    assert parsed.get_body(('plain',)).get_content().splitlines()==body.splitlines()
