from copy import deepcopy
from labclause.domain import BenchReader, InputError
from labclause.engine import BenchDesk, fixture_at, sample_actor
from tests.runtime_data import CaseData


class TestConsultation(CaseData):
    """同一次咨询包含多个子问：逐问核实、各自授权、可先签的先签。"""

    def consult(self, text, parts=None, session='counter-micro', turn=1, context=None, actor=None):
        body = {'text': text, 'context': context or {'purpose': 'reservations', 'language': 'en'},
                'session': session, 'turn': turn, 'limit': 4}
        if parts is not None:
            body['parts'] = parts
        return self.desk.consult(body, actor or self.actor)

    TWO_PARTS = [
        {'text': 'microscope intake', 'context': {'required_sections': ['IM-4']}},
        {'text': 'microscope courier receiving',
         'context': {'purpose': '', 'required_sections': ['SH-2']}},
    ]

    def test_multi_question_text_is_split_into_indexed_parts(self):
        result = self.consult('microscope intake? microscope courier receiving?')
        self.assertEqual(len(result['parts']), 2)
        self.assertEqual([part['index'] for part in result['parts']], [0, 1])
        self.assertEqual(result['parts'][0]['text'], 'microscope intake')
        self.assertEqual(result['parts'][1]['text'], 'microscope courier receiving')

    def test_supported_part_is_signed_while_unauthorized_part_waits(self):
        # lab-coordinator 可查预约册(scope-14)；送件册(scope-19)要求 courier，命中 scope-excluded。
        result = self.consult('microscope intake? microscope courier receiving?', parts=self.TWO_PARTS)
        reservation, delivery = result['parts']
        self.assertEqual(reservation['status'], 'answer-with-current-procedure')
        self.assertEqual([item['id'] for item in reservation['items']], ['scope-14'])
        self.assertTrue(reservation['receipt'])
        self.assertEqual(delivery['status'], 'manual-review')
        self.assertEqual(delivery['items'], [])
        self.assertFalse(delivery['receipt'])
        self.assertTrue(delivery['follow_up']['needs_clarification'])
        self.assertEqual(result['status'], 'manual-review')
        self.assertEqual(result['summary'],
                         {'parts': 2, 'signed': 1, 'manual_review': 1})

    def test_citation_only_uses_records_that_part_can_access(self):
        # 越权命中不算依据：送件子问不能借用预约册 scope-14，即便同一简称、同一咨询。
        result = self.consult('microscope intake? microscope courier receiving?', parts=self.TWO_PARTS)
        delivery = result['parts'][1]
        self.assertEqual(delivery['status'], 'manual-review')
        self.assertNotIn('scope-14', [item['id'] for item in delivery['items']])
        self.assertIn('scope-excluded', delivery['exclusions'])

    def test_granting_the_missing_role_allows_the_second_handbook(self):
        # 两册规程指不同设备：具备 courier 后，送件子问引用 SH-2，而预约子问仍只引用 IM-4。
        actor = BenchReader('bench-desk', frozenset(['lab-coordinator', 'courier']), True)
        result = self.consult('microscope intake? microscope courier receiving?',
                              parts=self.TWO_PARTS, actor=actor)
        reservation, delivery = result['parts']
        self.assertEqual([item['id'] for item in reservation['items']], ['scope-14'])
        self.assertEqual([item['id'] for item in delivery['items']], ['scope-19'])
        self.assertEqual(delivery['items'][0]['section'], 'SH-2')
        self.assertEqual(result['status'], 'answer-with-current-procedure')

    def test_retry_same_turn_returns_original_receipts_without_reissuing(self):
        body = {'text': 'microscope intake? microscope courier receiving?',
                'context': {'purpose': 'reservations', 'language': 'en'},
                'parts': deepcopy(self.TWO_PARTS),
                'session': 'counter-micro', 'turn': 1, 'limit': 4}
        first = self.desk.consult(deepcopy(body), self.actor)
        second = self.desk.consult(deepcopy(body), self.actor)
        self.assertEqual(first, second)
        self.assertEqual(first['parts'][0]['receipt'], second['parts'][0]['receipt'])
        rows = self.desk.store.consultation_parts('counter-micro', self.actor.key)
        self.assertEqual(len(rows), 2)

    def test_follow_up_turn_keeps_prior_answer_and_anchors_each_part(self):
        first = self.consult('microscope intake? microscope courier receiving?', parts=self.TWO_PARTS)
        signed_receipt = first['parts'][0]['receipt']
        # 第二轮：两子问都用代词承接上一轮锚点；先前签发的答复原样保留。
        followup_parts = [
            {'text': 'that', 'context': {'required_sections': ['IM-4']}},
            {'text': 'that', 'context': {'purpose': '', 'required_sections': ['SH-2']}},
        ]
        second = self.consult('that? that?', turn=2, parts=followup_parts)
        self.assertEqual(second['turn'], 2)
        reservation = second['parts'][0]
        self.assertIn('conversation-anchor', reservation['notes'])
        self.assertEqual([item['id'] for item in reservation['items']], ['scope-14'])
        # 首轮已签发内容不被重发覆盖：通过持久层仍可查到原回执。
        stored = self.desk.store.consultation_parts('counter-micro', self.actor.key)
        turn_one = [row for row in stored if row['turn'] == 1]
        self.assertIn(signed_receipt, [row['receipt'] for row in turn_one])

    def test_revocation_invalidates_followup_but_keeps_earlier_receipt(self):
        first = self.consult('microscope intake? microscope courier receiving?', parts=self.TWO_PARTS)
        signed_receipt = first['parts'][0]['receipt']
        self.desk.publish(self.demo['incident'])  # scope-14 改为 facilities-admin 专用
        followup_parts = [
            {'text': 'that', 'context': {'required_sections': ['IM-4']}},
            {'text': 'that', 'context': {'purpose': '', 'required_sections': ['SH-2']}},
        ]
        second = self.consult('that? that?', turn=3, parts=followup_parts)
        self.assertEqual(second['parts'][0]['status'], 'manual-review')
        self.assertNotIn('conversation-anchor', second['parts'][0]['notes'])
        stored = self.desk.store.consultation_parts('counter-micro', self.actor.key)
        self.assertIn(signed_receipt, [row['receipt'] for row in stored if row['turn'] == 1])

    def test_consultation_rejects_session_without_turn_and_batches(self):
        bad = {'text': 'microscope intake? microscope courier receiving?',
               'context': {'purpose': 'reservations'}, 'session': 'counter-micro', 'limit': 4}
        with self.assertRaisesRegex(InputError, 'session and positive turn'):
            self.desk.consult(bad, self.actor)
        with self.assertRaisesRegex(InputError, 'consultation'):
            self.desk.batch([{'text': 'a? b?', 'session': 's', 'turn': 1}], self.actor)

    def test_question_budget_is_enforced_per_consultation(self):
        oversized = {'text': 'one? two? three? four?',
                     'context': {'purpose': 'reservations', 'language': 'en'},
                     'session': 'counter-micro', 'turn': 1, 'limit': 4}
        with self.assertRaisesRegex(InputError, 'topic groups'):
            self.desk.consult(oversized, self.actor)
