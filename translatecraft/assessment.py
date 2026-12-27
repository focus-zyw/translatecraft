"""Explicit, single-request pronunciation assessment for the desktop lab."""
import base64
import http.client
import io
import json
import threading
import wave

from .speech import SpeechError
from .speech_config import credentials

_slot = threading.BoundedSemaphore(1)


def assess(body):
    text, lang, audio = (body.get(k) for k in ("text", "lang", "pcm"))
    if (body.get("consent") is not True or lang not in ("en-US", "en-GB")
            or not isinstance(text, str) or not 0 < len(text.strip()) <= 500
            or not isinstance(audio, str) or len(audio) > 853336):
        raise SpeechError("请确认云端评测，并选择不超过 500 个字符的英文练习")
    try:
        pcm = base64.b64decode(audio, validate=True)
    except ValueError:
        raise SpeechError("录音格式无效") from None
    if not 6400 <= len(pcm) <= 640000 or len(pcm) % 2:
        raise SpeechError("请录制 0.2 至 20 秒的语音")
    if max(map(abs, memoryview(pcm).cast("h"))) < 200:
        raise SpeechError("录音音量过低，请靠近麦克风重新录音")
    key, region = credentials()
    if not key:
        raise SpeechError("请先运行 setup_azure_speech.cmd 配置 Azure Speech")
    if not _slot.acquire(blocking=False):
        raise SpeechError("上一段录音仍在评测中，请稍后再试")
    try:
        return _request(text, lang, pcm, key, region)
    finally:
        _slot.release()


def _validate_scores(item, *, overall=False):
    scores = item.get("PronunciationAssessment", item)
    if not isinstance(scores, dict):
        raise SpeechError("评测结果格式无效")
    fields = ("AccuracyScore",)
    if overall:
        fields += ("PronScore", "FluencyScore", "CompletenessScore")
    for field in fields:
        value = scores.get(field)
        # Omitted words may legitimately have no score. Zero is a valid grade.
        if value is None and not (overall and field == "AccuracyScore"):
            continue
        if type(value) not in (int, float) or not 0 <= value <= 100:
            raise SpeechError("未返回有效发音评分，请检查语音资源和语言设置")


def _validate_report(best):
    _validate_scores(best, overall=True)
    words = best.get("Words")
    if not isinstance(words, list) or not words:
        raise SpeechError("未返回单词评分，请检查语音资源和语言设置")
    for word in words:
        if not isinstance(word.get("Word"), str) or not word["Word"].strip():
            raise SpeechError("评测结果格式无效")
        _validate_scores(word)
        phones = word.get("Phonemes")
        if phones is None:
            continue
        if not isinstance(phones, list):
            raise SpeechError("评测结果格式无效")
        for phone in phones:
            if not isinstance(phone.get("Phoneme"), str) or not phone["Phoneme"].strip():
                raise SpeechError("评测结果格式无效")
            _validate_scores(phone)


def _request(text, lang, pcm, key, region):
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(pcm)
    options = dict(ReferenceText=text, GradingSystem="HundredMark",
                   Granularity="Phoneme", Dimension="Comprehensive",
                   EnableMiscue=True, PhonemeAlphabet="IPA")
    conn = http.client.HTTPSConnection(f"{region}.stt.speech.microsoft.com", timeout=25)
    try:
        conn.request("POST", "/speech/recognition/conversation/cognitiveservices/v1"
                     f"?language={lang}&format=detailed", body=data.getvalue(), headers={
                         "Ocp-Apim-Subscription-Key": key,
                         "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
                         "Accept": "application/json",
                         "Pronunciation-Assessment": base64.b64encode(json.dumps(options).encode()).decode(),
                     })
        response = conn.getresponse()
        if response.status in (401, 403):
            raise SpeechError("Azure 验证失败，请检查资源区域与密钥")
        if response.status == 429:
            raise SpeechError("Azure 语音额度不足或请求过多，请稍后再试")
        if response.status != 200:
            raise SpeechError(f"Azure 评测失败（HTTP {response.status}）")
        result = json.loads(response.read(2_000_000))
        if result.get("RecognitionStatus") != "Success" or not result.get("NBest"):
            raise SpeechError("未识别到清晰语音，请在安静环境下重录")
        best = result["NBest"][0]
        _validate_report(best)
        return best
    except (OSError, http.client.HTTPException):
        raise SpeechError("无法连接 Azure 评测服务，请检查网络与区域") from None
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):
        raise SpeechError("评测结果格式无效") from None
    finally:
        conn.close()
