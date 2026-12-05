"""Cloud Text-to-Speech fallback for phones without a voice for the language (LLD section 12.1)."""

from google.cloud import texttospeech

LANG = {"en": "en-IN", "hi": "hi-IN", "bn": "bn-IN"}
_client = None


def synthesize(text: str, lang: str) -> bytes:
    global _client
    if _client is None:
        _client = texttospeech.TextToSpeechClient()
    resp = _client.synthesize_speech(
        input=texttospeech.SynthesisInput(text=text[:1500]),
        voice=texttospeech.VoiceSelectionParams(language_code=LANG.get(lang, "en-IN")),
        audio_config=texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3, speaking_rate=0.95),
    )
    return resp.audio_content
