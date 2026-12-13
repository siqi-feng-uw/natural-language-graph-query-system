import json
import unittest
from unittest.mock import Mock, patch

import journey_agent as agent
from core import Error
from journey_eval import CASES, context, score
from navigation import NavigationSession


def update(**values):
    return dict({field: None for field in agent.FIELDS}, clear=[], **values)


class JourneySpecification(unittest.TestCase):
    def test_recommendation_fixtures(self):
        scenarios = [
            ([2640], 2400, False, 'transit'), ([2700], 2400, False, 'transit'),
            ([2701], 2400, True, 'drive'), ([2760], 2400, True, 'drive'),
            ([], 2400, True, 'drive'), ([2640, 3000], 2400, False, 'transit'),
            ([2760], 3300, True, 'transit'), ([], None, True, None),
        ]
        for seconds, drive, should_query, best in scenarios:
            with self.subTest(seconds=seconds, drive=drive):
                provider = Mock()
                if drive is None:
                    provider.route.side_effect = Error('No route')
                else:
                    provider.route.return_value = dict(duration_s=drive, distance_m=5000)
                trips = [dict(duration_s=s, distance_m=6000, legs=[]) for s in seconds]
                plan = dict(agent.DEFAULT, fallback_drive_over_minutes=45)
                with patch.object(agent.TransitPlanner, 'plan', return_value=trips):
                    routes, _, _ = agent.execute(provider, {}, {}, plan)
                self.assertEqual(provider.route.called, should_query)
                self.assertEqual(routes[0]['travel_mode'] if routes else None, best)

    def test_multiturn_through_completion_and_session(self):
        provider = Mock()
        provider.route.return_value = dict(duration_s=1500, distance_m=5000)
        session = NavigationSession(provider)
        session.state.update(origin=dict(name='UW',lat=43.47,lon=-80.54),
                             destination=dict(name='Conestoga Mall', lat=43.49,lon=-80.52))
        def reply(n):
            return ({'tool_calls':[{'function': dict(name='update_journey',
                    arguments=json.dumps(update(fallback_drive_over_minutes=n)))}]}, {})
        with patch.object(agent, 'completion', side_effect=[reply(45), reply(30)]), patch.object(
                agent.TransitPlanner,'plan',side_effect=lambda *a,**kw: [dict(duration_s=2100,distance_m=6000,legs=[])]):
            for rev, text, best in [(0, 'Drive if transit exceeds 45 mins','transit'),
                                    (1,'算了，改成 30 分钟。','drive')]:
                response = session.handle(dict(action='message',revision=rev,text=text))
                self.assertEqual(response['routes'][0]['travel_mode'], best)
                self.assertEqual(response['destination']['name'], 'Conestoga Mall')

    def test_grader_rejects_invented_constraints_and_missing_endpoints(self):
        case = CASES[9]
        args = update(origin='University of Waterloo',destination='Conestoga Mall',
                      fallback_drive_over_minutes=45)
        self.assertEqual(score(case,context(case),args)[1],set())
        args.update(max_transfers=0,destination=None)
        self.assertEqual(score(case,context(case),args)[1],{'max_transfers','destination'})

    def test_future_clock_used_by_grader(self):
        case = CASES[4]
        self.assertFalse(score(case,context(case),update(time='2027-05-04T09:00',time_kind='arrive'))[1])


class EvaluationReporting(unittest.TestCase):
    def test_explicit_labels_and_unexpected_changes(self):
        from journey_eval import field_scores
        rows = [dict(case=1, errors=['max_transfers', 'origin']),
                dict(case=1, errors=[]), dict(case=1, error='TimeoutError')]
        fields, unexpected = field_scores(rows, CASES)
        self.assertEqual(unexpected, {'max_transfers': 1})
        self.assertEqual(fields['origin']['accuracy'], 1/3)
        self.assertEqual(fields['destination']['correct'], 2)
        self.assertEqual(fields['modes']['total'], 3)

    def test_unknown_cost_stays_unknown(self):
        from journey_eval import estimate_cost
        prices = dict(INPUT_USD_PER_M='2', OUTPUT_USD_PER_M='4', CACHED_USD_PER_M='1')
        usage = dict(prompt_tokens=100, completion_tokens=10, prompt_tokens_details={'cached_tokens': 20})
        rows = [dict(usage=usage)]
        self.assertIsNone(estimate_cost(rows, prices))
        prices['RATE_DATE'] = '2026-12-01'
        self.assertAlmostEqual(estimate_cost(rows, prices), 220 / 1e6)
        self.assertIsNone(estimate_cost(rows + [{}], prices))
        self.assertIsNone(estimate_cost(rows, dict(prices, INPUT_USD_PER_M='nan')))
        usage['prompt_tokens_details'] = None
        self.assertAlmostEqual(estimate_cost(rows, prices), 240 / 1e6)

    def test_gate_counts_all_trials_including_exceptions(self):
        import tempfile
        from pathlib import Path
        import journey_eval as ev

        valid = (update(origin='UW', destination='Conestoga Mall'), {'usage': {}})
        invalid = (update(origin='UW'), {'usage': {}})
        fixtures = [dict(CASES[0]) for _ in range(30)]
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'report.json'
            for hits in (81, 80):
                predictions = [valid] * hits + [invalid] * (89-hits) + [TimeoutError()]
                with self.subTest(hits=hits), patch.object(ev, 'CASES', fixtures), \
                     patch.object(ev, 'public', return_value={'configured': True}), \
                     patch.object(agent, 'extract', side_effect=predictions), \
                     patch('sys.argv', ['journey_eval.py', '--out', str(output)]):
                    self.assertEqual(ev.main(), int(hits < 81))
                    report = json.loads(output.read_text())
                    self.assertEqual(report['passed'], hits >= 81)
                    self.assertEqual(report['exceptions'], {'TimeoutError': 1})
                    self.assertEqual(report['mismatches'], 89-hits)
                    self.assertEqual(report['fields']['destination']['correct'], hits)


class ExtractionDiagnostics(unittest.TestCase):
    def test_equivalent_local_times(self):
        for suffix in ('', ':00', ':00-04:00'):
            self.assertEqual(agent.local_minute('2027-07-12T18:15' + suffix), '2027-07-12T18:15')
        for suffix in (':35', '-05:00', '+00:00'):
            with self.assertRaises(Error):
                agent.local_minute('2027-07-12T18:15' + suffix)

    def test_invalid_tool_response_keeps_usage(self):
        with patch.object(agent, 'completion', return_value=({'tool_calls': []}, {'prompt_tokens': 8})):
            with self.assertRaises(Error) as caught:
                agent.extract('Walk downtown', {})
        self.assertEqual(caught.exception.code, 'invalid_tool_output')
        self.assertEqual(caught.exception.usage['prompt_tokens'], 8)


class HoldoutIntegrity(unittest.TestCase):
    def test_frozen_inputs_and_expected_patches(self):
        from journey_eval import HOLDOUT
        self.assertEqual(len(HOLDOUT), 20)
        self.assertEqual(len({c['id'] for c in CASES + HOLDOUT}), 50)
        self.assertEqual(len({c['text'].casefold() for c in CASES + HOLDOUT}), 50)
        for c in HOLDOUT:
            with self.subTest(case=c['id']):
                state = context(c)
                self.assertEqual('agent_plan' in state, 'prior' in c)
                values = dict(c['expect'])
                if values.get('question'):
                    values['question'] = 'Please clarify.'
                args = update(**values)
                if c['id'] == 118:
                    args['clear'] = ['max_walk_minutes']
                agent.validate(args)
                self.assertEqual(score(c, state, args)[1], set())
