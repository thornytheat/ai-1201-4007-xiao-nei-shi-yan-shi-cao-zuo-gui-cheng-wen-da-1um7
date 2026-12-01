from .contracts import part_requests


def follow_up(receipt):
    """把一份子问回执翻译成「还需要问清什么」的结构化提示。"""
    if receipt['status'] == 'answer-with-current-procedure':
        return {'needs_clarification': False, 'questions': [], 'reasons': []}
    reasons = list(receipt.get('checks', ()))
    questions = []
    for reason in reasons:
        if reason == 'ask-for-laboratory-procedure':
            questions.append('clarify which laboratory procedure the shorthand refers to')
        elif reason == 'no-authorized-current-paragraph':
            questions.append('provide an authorized in-force paragraph for this procedure')
        else:
            questions.append('route the procedure to a manual reviewer')
    return {'needs_clarification': True,
            'questions': questions,
            'reasons': reasons}


def part_view(index, request, receipt):
    """只暴露该子问自己链路里可见的证据；越权命中不会被借用为依据。"""
    return {'index': index,
            'text': request['text'],
            'status': receipt['status'],
            'items': receipt['items'],
            'exclusions': dict(receipt.get('exclusions', {})),
            'notes': list(receipt.get('notes', ())),
            'checks': list(receipt.get('checks', ())),
            'follow_up': follow_up(receipt),
            'receipt': receipt['receipt'] if receipt['status'] == 'answer-with-current-procedure' else ''}
