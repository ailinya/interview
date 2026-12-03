from codecs import getincrementaldecoder
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile

from app.core.errors import Problem, validation_problem


SUPPORTED_TYPES = {
    ".pdf": ("pdf", "application/pdf"),
    ".doc": ("word", "application/msword"),
    ".docx": (
        "word",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    ".ppt": ("powerpoint", "application/vnd.ms-powerpoint"),
    ".pptx": (
        "powerpoint",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ),
    ".md": ("markdown", "text/markdown; charset=utf-8"),
    ".markdown": ("markdown", "text/markdown; charset=utf-8"),
    ".txt": ("text", "text/plain; charset=utf-8"),
    ".mp4": ("video", "video/mp4"),
    ".mov": ("video", "video/quicktime"),
    ".webm": ("video", "video/webm"),
}
COMPOUND_FILE_SIGNATURE = bytes.fromhex("D0 CF 11 E0 A1 B1 1A E1")


@dataclass(frozen=True)
class UploadMetadata:
    name: str
    kind: str
    media_type: str
    size: int
    digest: str


def _office_type_matches(stream: BinaryIO, entry: str) -> bool:
    try:
        with ZipFile(stream) as package:
            return entry in package.namelist()
    except BadZipFile:
        return False


def validate_upload(
    stream: BinaryIO, filename: str, *, max_bytes: int
) -> UploadMetadata:
    name = PurePosixPath(filename.replace("\\", "/")).name
    if (
        not name.strip()
        or len(name) > 255
        or any(ord(character) < 32 for character in name)
    ):
        raise validation_problem(
            [{"location": "body", "field": "file", "message": "文件名无效"}]
        )
    extension = PurePosixPath(name).suffix.lower()
    file_type = SUPPORTED_TYPES.get(extension)
    if file_type is None:
        raise Problem(415, "UNSUPPORTED_FILE_TYPE", "文件类型不受支持")

    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    if size > max_bytes:
        raise Problem(413, "FILE_TOO_LARGE", "文件超过上传大小上限")
    if size == 0:
        raise validation_problem(
            [{"location": "body", "field": "file", "message": "文件为空"}]
        )

    header = stream.read(1024)
    valid = {
        ".pdf": lambda: b"%PDF-" in header,
        ".doc": lambda: header.startswith(COMPOUND_FILE_SIGNATURE),
        ".docx": lambda: _office_type_matches(stream, "word/document.xml"),
        ".ppt": lambda: header.startswith(COMPOUND_FILE_SIGNATURE),
        ".pptx": lambda: _office_type_matches(stream, "ppt/presentation.xml"),
        ".mp4": lambda: header[4:8] == b"ftyp",
        ".mov": lambda: header[4:8] in (b"ftyp", b"moov", b"wide", b"mdat"),
        ".webm": lambda: header.startswith(b"\x1a\x45\xdf\xa3"),
    }.get(extension, lambda: b"\0" not in header)
    if not valid():
        raise Problem(415, "UNSUPPORTED_FILE_TYPE", "文件内容与所选类型不符")

    stream.seek(0)
    digest = sha256()
    decoder = getincrementaldecoder("utf-8-sig")() if extension == ".txt" else None
    try:
        while block := stream.read(1024 * 1024):
            digest.update(block)
            if decoder is not None:
                if b"\0" in block:
                    raise Problem(415, "UNSUPPORTED_FILE_TYPE", "TXT 文件必须是 UTF-8 纯文本")
                decoder.decode(block)
        if decoder is not None:
            decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        raise Problem(415, "UNSUPPORTED_FILE_TYPE", "TXT 文件必须是 UTF-8 纯文本") from None
    finally:
        stream.seek(0)
    return UploadMetadata(name, *file_type, size, digest.hexdigest())
