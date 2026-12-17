"""The signature archive stores bytes in Blackbox and reads them back without the Maestro token."""

import base64
import struct
import uuid

import pytest

from app.integrations.blackbox.client import BlackboxClient, _presigned_url_allowed
from app.integrations.blackbox.fake import FakeBlackbox
from app.services.signature_store import SignatureArchive, SignatureArchiveError
from app.utils.signature import ParsedSignature, parse_signature


def _png(width: int = 10) -> ParsedSignature:
    body = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, 10)
    body += b"\x08\x06\x00\x00\x00"
    return parse_signature("data:image/png;base64," + base64.b64encode(body).decode())


PNG = _png()
JPEG = parse_signature(
    "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 20).decode()
)


def _client(fake: FakeBlackbox) -> BlackboxClient:
    token = "bb_maestro_FAKE_NOT_A_SECRET"
    fake.add_token(token, company="aeronaves")
    return BlackboxClient("https://blackbox.fake.invalid", token, transport=fake.transport())


async def test_put_and_read_round_trip_without_sending_the_token():
    fake = FakeBlackbox()
    archive = SignatureArchive(_client(fake))
    user_id = uuid.uuid4()
    pointer = await archive.put(user_id, PNG)
    assert pointer.startswith("bb:")
    assert await archive.read(user_id, pointer) == PNG.data_url
    download = next(req for req in fake.requests if req.url.host == "storage.fake.invalid")
    assert "authorization" not in download.headers
    stored = fake.docs_of("aeronaves")
    assert len(stored) == 1
    assert stored[0].content == base64.b64decode(PNG.data_url.split(",", 1)[1])
    assert stored[0].external_client_id == f"firma-{user_id}"
    assert stored[0].filename == "firma.png"


async def test_the_same_bytes_keep_the_same_document():
    fake = FakeBlackbox()
    archive = SignatureArchive(_client(fake))
    user_id = uuid.uuid4()
    first = await archive.put(user_id, PNG)
    second = await archive.put(user_id, PNG)
    assert first == second
    assert len(fake.docs_of("aeronaves")) == 1


async def test_a_new_stroke_is_a_new_document_and_jpeg_uses_jpg():
    fake = FakeBlackbox()
    archive = SignatureArchive(_client(fake))
    user_id = uuid.uuid4()
    png = await archive.put(user_id, _png(width=12))
    jpeg = await archive.put(user_id, JPEG)
    assert png != jpeg
    names = {doc.filename for doc in fake.docs_of("aeronaves")}
    assert names == {"firma.png", "firma.jpg"}


async def test_drop_removes_the_document_and_a_missing_one_is_already_gone():
    fake = FakeBlackbox()
    archive = SignatureArchive(_client(fake))
    user_id = uuid.uuid4()
    pointer = await archive.put(user_id, PNG)
    await archive.drop(pointer)
    assert fake.docs_of("aeronaves") == []
    await archive.drop(pointer)
    await archive.drop("data:image/png;base64,aaaa")


async def test_a_foreign_pointer_is_not_served_from_this_folder():
    fake = FakeBlackbox()
    archive = SignatureArchive(_client(fake))
    owner = uuid.uuid4()
    pointer = await archive.put(owner, PNG)
    with pytest.raises(SignatureArchiveError):
        await archive.read(uuid.uuid4(), pointer)


async def test_a_private_or_local_download_url_is_refused():
    assert _presigned_url_allowed("https://storage.fake.invalid/abc?Expires=300")
    assert not _presigned_url_allowed("http://storage.fake.invalid/abc")
    assert not _presigned_url_allowed("https://127.0.0.1/abc")
    assert not _presigned_url_allowed("https://169.254.169.254/latest")
    assert not _presigned_url_allowed("https://user:pass@storage.fake.invalid/abc")
