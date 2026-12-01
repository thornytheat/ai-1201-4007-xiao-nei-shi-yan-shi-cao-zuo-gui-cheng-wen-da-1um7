from ..domain import InputError, object_value, rows, wording
from ..lab_followup.interpretation import split_questions


def _merged_context(base, override, label):
    if override is None:
        return dict(base)
    object_value(override, label)
    merged = dict(base)
    merged.update(override)
    return merged


def part_requests(envelope):
    """把一次咨询拆成逐子问的请求体，每个子问保留自己的文本与业务上下文。

    显式 ``parts`` 可逐问覆盖 ``context``（例如送件子问不带预约用途）；
    未提供时按问号/换行切分原文，子问共享整次咨询的上下文。
    """
    object_value(envelope, 'request')
    base_text = wording(envelope.get('text', ''), 'text', 600)
    base_context = object_value(envelope.get('context', {}), 'context')
    overrides = envelope.get('parts')
    if overrides is None:
        fragments = tuple(split_questions(base_text))
        declared = [{'text': fragment, 'context': None} for fragment in fragments]
    else:
        listed = rows(overrides, 'parts', 12)
        if any(not isinstance(row, dict) for row in listed):
            raise InputError('parts must contain request objects')
        declared = []
        for row in listed:
            text = wording(row.get('text', ''), 'part text', 600)
            if not text:
                raise InputError('part text required')
            declared.append({'text': text, 'context': row.get('context')})
        if len(declared) != len(tuple(split_questions(base_text))) and base_text:
            raise InputError('parts must match the question groups in text')
    if not declared:
        raise InputError('consultation requires at least one question')
    built = []
    for index, part in enumerate(declared):
        sub_request = {key: value for key, value in envelope.items()
                       if key not in ('text', 'context', 'parts')}
        sub_request['text'] = part['text']
        sub_request['context'] = _merged_context(base_context, part['context'], f'parts[{index}].context')
        built.append(sub_request)
    return tuple(built)
