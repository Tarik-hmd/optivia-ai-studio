"""Local, serialized Whisper inference with CPU fallback."""
import logging
from threading import Lock
from faster_whisper import WhisperModel

_lock = Lock()
_model = None
_key = None

def transcribe_fast(path, language=None, quality='fast'):
    global _model, _key
    with _lock:
        choices = [('cuda', 1), ('cpu', 1)] if quality == 'fast' else [('cpu', 5)]
        for device, beam in choices:
            try:
                key = (device, 'int8')
                if _key != key or _model is None:
                    _model = None
                    _key = None
                    _model = WhisperModel('small', device=device, compute_type='int8')
                    _key = key
                segments, info = _model.transcribe(path, language=language, task='transcribe', beam_size=beam, vad_filter=True, vad_parameters={'min_silence_duration_ms': 500}, condition_on_previous_text=False, temperature=0.0, word_timestamps=True)
                rows = [{'start': round(s.start, 2), 'end': round(s.end, 2), 'text': s.text.strip(), 'words': [{'start': w.start, 'end': w.end, 'text': w.word.strip()} for w in (s.words or []) if w.start is not None and w.end is not None and w.end > w.start]} for s in segments if s.text.strip()]
                return {'status':'completed','language':info.language,'text':' '.join(s['text'] for s in rows),'segments':rows,'device':device,'beam_size':beam}
            except (RuntimeError, OSError, ValueError):
                _model = None
                _key = None
                if device == 'cpu':
                    raise
                logging.exception('CUDA inference failed; retrying on CPU')
