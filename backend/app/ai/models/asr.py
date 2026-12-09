import asyncio
import json
from pathlib import Path
from subprocess import DEVNULL, STDOUT, CalledProcessError, TimeoutExpired, run
from tempfile import TemporaryDirectory
from uuid import uuid4

from imageio_ffmpeg import get_ffmpeg_exe
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

from app.core.config import get_settings
from app.modules.jobs.service import JobError


SAMPLE_RATE = 16_000
PCM_BYTES_PER_SECOND = SAMPLE_RATE * 2
CHUNK_SECONDS = 0.1
CHUNK_BYTES = int(PCM_BYTES_PER_SECOND * CHUNK_SECONDS)
MAX_SECONDS = 600


def _decode_pcm(source: Path, destination: Path) -> None:
    try:
        run([
            get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
            "-protocol_whitelist", "file,pipe", "-i", str(source), "-vn",
            "-t", str(MAX_SECONDS + 1), "-ac", "1", "-ar", str(SAMPLE_RATE),
            "-acodec", "pcm_s16le", "-f", "s16le", str(destination),
        ], check=True, timeout=30, stdout=DEVNULL, stderr=STDOUT)
    except TimeoutExpired:
        raise JobError("ASR_AUDIO_DECODE_TIMEOUT", "录音解码超时，请重试") from None
    except CalledProcessError:
        raise JobError("ASR_AUDIO_INVALID", "无法解码原始录音", retryable=False) from None
    except (OSError, RuntimeError):
        raise JobError("ASR_AUDIO_DECODER_UNAVAILABLE", "录音解码服务暂不可用") from None
    size = destination.stat().st_size
    if not size or size > MAX_SECONDS * PCM_BYTES_PER_SECOND:
        raise JobError("ASR_AUDIO_INVALID", "录音为空或超出转写时长", retryable=False)


def _message(action: str, task_id: str, payload: dict) -> str:
    return json.dumps({
        "header": {"action": action, "task_id": task_id, "streaming": "duplex"},
        "payload": payload,
    })


async def _read_event(socket, task_id: str) -> tuple[str, dict]:
    try:
        frame = json.loads(await socket.recv())
        header = frame["header"]
        if header["task_id"] != task_id:
            raise ValueError
        event = header["event"]
    except (KeyError, TypeError, ValueError):
        raise JobError("ASR_RESPONSE_INVALID", "语音识别服务返回了无效事件") from None
    if event == "task-failed":
        if header.get("error_code") == "CLIENT_ERROR":
            raise JobError("ASR_PROVIDER_REJECTED", "语音识别服务拒绝录音请求", retryable=False)
        raise JobError("ASR_PROVIDER_ERROR", "语音识别任务失败，请重试")
    return event, frame


async def _send_audio(socket, task_id: str, pcm_file: Path) -> None:
    with pcm_file.open("rb") as source:
        while chunk := source.read(CHUNK_BYTES):
            await socket.send(chunk)
            await asyncio.sleep(CHUNK_SECONDS)
    await socket.send(_message("finish-task", task_id, {"input": {}}))


async def _receive_transcript(socket, task_id: str) -> str:
    sentences: dict[int, str] = {}
    while True:
        event, frame = await _read_event(socket, task_id)
        if event == "task-finished":
            return "\n".join(sentences[index] for index in sorted(sentences))
        if event != "result-generated":
            continue
        try:
            sentence = frame["payload"]["output"]["sentence"]
            if sentence.get("heartbeat") or sentence["sentence_end"] is not True:
                continue
            sentence_id, text = sentence["sentence_id"], sentence["text"].strip()
            if not isinstance(sentence_id, int) or sentence_id < 1:
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError):
            raise JobError("ASR_RESPONSE_INVALID", "语音识别服务返回了无效文本") from None
        if text:
            sentences[sentence_id] = text


async def _recognize(pcm_file: Path, url: str, model: str, api_key: str) -> str:
    task_id = str(uuid4())
    duration = pcm_file.stat().st_size / PCM_BYTES_PER_SECOND
    async with asyncio.timeout(duration + 45):
        async with connect(url, additional_headers={"Authorization": f"Bearer {api_key}"}, open_timeout=10) as socket:
            await socket.send(_message("run-task", task_id, {
                "task_group": "audio", "task": "asr", "function": "recognition", "model": model,
                "parameters": {"format": "pcm", "sample_rate": SAMPLE_RATE}, "input": {},
            }))
            event, _ = await asyncio.wait_for(_read_event(socket, task_id), timeout=15)
            if event != "task-started":
                raise JobError("ASR_RESPONSE_INVALID", "语音识别服务未启动任务")
            sender = asyncio.create_task(_send_audio(socket, task_id, pcm_file))
            receiver = asyncio.create_task(_receive_transcript(socket, task_id))
            try:
                _, transcript = await asyncio.gather(sender, receiver)
            finally:
                sender.cancel()
                receiver.cancel()
                await asyncio.gather(sender, receiver, return_exceptions=True)
    return transcript


def transcribe_audio(source: Path) -> str:
    settings = get_settings()
    key = settings.dashscope_api_key
    if not key or not key.get_secret_value().strip():
        raise JobError("ASR_NOT_CONFIGURED", "未配置百炼语音识别 API Key")
    with TemporaryDirectory(prefix="zhiyu-asr-pcm-") as temp:
        pcm_file = Path(temp) / "recording.pcm"
        _decode_pcm(source, pcm_file)
        try:
            transcript = asyncio.run(_recognize(
                pcm_file, str(settings.dashscope_asr_ws_url), settings.dashscope_asr_model, key.get_secret_value(),
            ))
        except TimeoutError:
            raise JobError("ASR_TIMEOUT", "语音转写超时，请稍后重试") from None
        except InvalidStatus as error:
            if error.response.status_code == 429:
                raise JobError("ASR_RATE_LIMITED", "语音服务限流，请稍后重试") from None
            if error.response.status_code in {401, 403}:
                raise JobError("ASR_AUTH_FAILED", "语音服务鉴权失败，请检查配置") from None
            raise JobError("ASR_UNAVAILABLE", "语音服务暂不可用") from None
        except (OSError, WebSocketException):
            raise JobError("ASR_UNAVAILABLE", "语音服务暂不可用") from None
    if not transcript:
        raise JobError("ASR_NO_SPEECH", "录音未识别出文字，可手动修正", retryable=False)
    if len(transcript) > 30000 or "\0" in transcript:
        raise JobError("ASR_RESPONSE_INVALID", "语音识别服务返回了无效文本")
    return transcript
