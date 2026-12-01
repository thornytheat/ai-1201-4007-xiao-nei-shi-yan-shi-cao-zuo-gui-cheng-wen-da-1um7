from pathlib import Path
import json
import time

from .domain import BenchReader, InputError, RevisionConflict, fingerprint, integer, object_value, rows, wording
from .ledger import ProcedureHistory
from .lab_followup import service as intake
from .handbook_revisions import service as sources
from .clause_windows import service as recall
from .bench_roles import service as gate
from .answer_sources import service as order
from .cited_response import service as dispatch
from .consultation import service as consultation
from .consultation.contracts import part_requests


class BenchDesk:
    def __init__(self, storage, clock=None):
        self.store = ProcedureHistory(storage)
        self.clock = clock or (lambda: int(time.time()))

    def publish(self, envelope):
        submitted = object_value(envelope, 'publication')
        at = integer(submitted.get('effective', self.clock()), 'effective')
        expected = integer(submitted.get('expected_cursor'), 'expected_cursor')
        changes = object_value(submitted.get('patch'), 'patch')
        frame = self.store.publish(expected,at, lambda state: sources.assemble(state,changes,at))
        return {'cursor':frame.manual_release.cursor,'generation':frame.manual_release.generation, 'digest':frame.manual_release.digest,
                'quarantined':sources.quarantine_summary(frame)}

    def seed(self, fixture):
        if not self.store.status()['cursor']:
            initial = {'expected_cursor':0,'effective':fixture['effective'],'patch':fixture['initial']}
            try:
                self.publish(initial)
            except RevisionConflict:
                if not self.store.status()['cursor']:
                    raise
        return self.store.status()

    def rollback(self, envelope):
        request = object_value(envelope, 'rollback')
        frame = self.store.rollback(request.get('expected_cursor'),request.get('effective',self.clock()),
                                    request.get('generation'))
        return {'cursor':frame.manual_release.cursor,'digest':frame.manual_release.digest,'generation':frame.manual_release.generation}

    def _read(self, raw, actor):
        envelope = object_value(raw, 'request')
        now = self.clock()
        at = integer(envelope.get('at', now), 'as-of time')
        if not actor.operator and at != now:
            raise InputError('only operators can replay a historical or future view')
        frame, head = self.store.frame(at)
        visibility = fingerprint((actor.key, sorted(actor.roles), actor.operator))
        session = wording(envelope.get('session', ''),'session',80)
        turn = integer(envelope.get('turn',0),'turn')
        anchor = ''
        if frame.manual_release.cursor == head and session and turn:
            anchor = self.store.contextual_hint(actor.key,session,turn,head,visibility)
        query = intake.preflight(envelope,actor,frame,now,anchor)
        entry = sources.resolve(frame,query)
        admitted, denials = gate.filter_records(query,entry,frame)
        offers = recall.retrieve(query,entry,admitted,frame)
        return query, frame, entry, admitted, denials, offers, visibility

    def decide(self, raw, actor):
        query, frame, entry, admitted, denials, offers, visibility = self._read(raw, actor)
        choice = order.rank(query,offers,entry,frame)
        overview = recall.compare_recall(query,offers)
        overview['index_digest'] = recall.index_identity(entry,admitted)
        payload, next_anchor = dispatch.finalize(query,choice,entry,frame,overview,denials)
        request_id = dispatch.receipt_identity(raw,query,entry.manual_release)
        receipt = dispatch.seal_receipt(payload,request_id)
        next_turn = (query.session,query.turn,visibility,next_anchor) if query.session else None
        return self.store.record(actor.key,request_id,entry.manual_release,receipt,next_turn)

    def batch(self, body, actor):
        submitted = rows(body, 'queries', 30)
        if any(not isinstance(row, dict) or row.get('session') for row in submitted):
            raise InputError('batch requires independent query objects; use the consultation endpoint for session turns')
        # Pin the server clock once for the batch. Every row still computes its own
        # candidate features, permission set and term contributions.
        point = self.clock()
        fixed = BenchDesk.__new__(BenchDesk)
        fixed.store = self.store
        fixed.clock = lambda: point
        replies = [fixed.decide(request, actor) for request in submitted]
        return {'results':replies,'reconciliation':dispatch.replay_summary(replies)}

    def consult(self, envelope, actor):
        """同一次咨询逐问核实：各子问独立授权与检索，已具依据的先签，缺依据的转人工补问。"""
        object_value(envelope, 'request')
        session = wording(envelope.get('session', ''), 'session', 80)
        if not session or not envelope.get('turn'):
            raise InputError('session and positive turn must appear together')
        turn = integer(envelope.get('turn', 0), 'turn', 1, 100000)
        now = self.clock()
        frame, _ = self.store.frame(now)
        probe = intake.preflight(envelope, actor, frame, now)
        if not intake.diagnostics(probe, frame)['fits_question_budget']:
            raise InputError('too many topic groups')
        sub_requests = part_requests(envelope)
        views = []
        signed = manual = 0
        for index, sub_request in enumerate(sub_requests):
            cached = self.store.consultation_part(actor.key, session, turn, index)
            if cached is not None:
                view = cached
            else:
                receipt = self.decide(sub_request, actor)
                view = consultation.part_view(index, sub_request, receipt)
                self.store.record_consultation_part(
                    actor.key, session, turn, index, view['status'], view['receipt'], view)
            if view['status'] == 'answer-with-current-procedure':
                signed += 1
            else:
                manual += 1
            views.append(view)
        return {'status': 'answer-with-current-procedure' if manual == 0 else 'manual-review',
                'session': session, 'turn': turn, 'parts': views,
                'summary': {'parts': len(views), 'signed': signed, 'manual_review': manual}}

    def diagnostics(self, raw, actor):
        if not actor.operator:
            raise InputError('diagnostics require operator role')
        query, frame, state, allowed, denials, offers, _ = self._read(raw,actor)
        assigned = order.rank(query,offers,state,frame)
        gate_info = gate.inspect_gate(query,state,frame)
        gate_info['active_withdrawals'] = gate.hold_overview(frame,query.at)
        gate_info['totals'] = gate.exclusion_counts(state,allowed,denials)
        return {'intake':intake.inspect(raw,actor,frame,query.at),'source':sources.inventory(frame,query),
                'gate':gate_info,'recall':recall.diagnose(query,state,allowed,frame),
                'ranking':order.explain_order(offers,assigned,query.limit),
                'released_cursor':frame.manual_release.cursor}


def fixture_at(source):
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    return object_value(data, 'demonstration data')


def sample_actor(data):
    return BenchReader(data['actor'],frozenset(data['roles']),True)
