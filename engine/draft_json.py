"""Accept one redundant terminal brace, never multiple documents or free text."""
import json

def normalize(text):
    raw=text.strip()
    if raw.startswith('```json\n') and raw.endswith('\n```'):
        raw=raw[8:-4].strip()
    try:
        obj,end=json.JSONDecoder().raw_decode(raw)
    except ValueError:
        return text
    if isinstance(obj,dict) and raw[end:].strip()=='}':
        return raw[:end]
    return text
