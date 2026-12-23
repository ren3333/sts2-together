"""Offline checks. No active Steam client, network, or save data required."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import together as t


def state():
    return dict(mode='Host', controlled=dict(kind='ai', net_id=2, solo_climb=False),
                phase='ai_decision', actionable=True, token='snapshot',
                run=dict(room='Boss'), combat=dict(hand=[]),
                chat=dict(together=dict(v=1, session='demo'), pending=[], unread=0, capable=True),
                decision=dict(kind='combat', id='d1', net_id=2))


class Checks(unittest.TestCase):
    def test_ticket(self):
        self.assertEqual(t.ticket(state()), ['demo', 2, 'd1', 'combat', 'snapshot'])

    def test_wrong_seat(self):
        for change in (dict(kind='human'), dict(solo_climb=True), dict(net_id=3)):
            s = state()
            s['controlled'].update(change)
            with self.assertRaises(t.Refused):
                t.ticket(s)

    def test_transition(self):
        s = state()
        s['run']['room'] = 'Event'
        self.assertNotIn('ticket', t.view(s))
        with self.assertRaises(t.Refused):
            t.ticket(s)

    def test_stale_or_unread(self):
        a = object.__new__(t.Player)
        s = state()
        with patch.object(a, 'look', return_value=s), patch.object(a, '_rpc') as send:
            for field in ['token', 'unread']:
                s['token'] = 'new' if field == 'token' else 'snapshot'
                s['chat']['unread'] = int(field == 'unread')
                with self.assertRaises(t.Refused):
                    a.submit(t.ticket(state()), {})
            send.assert_not_called()

    def test_build(self):
        folder = Path(__file__).resolve().parents[1] / 'build'
        if not (folder/'local.json').exists():
            self.skipTest('Build first for binary checks')
        data = t.json.loads((folder/'local.json').read_text('utf8'))
        with patch.object(t, 'LINK_MANIFEST', {data['dll']: data['manifest']}, create=True):
            self.assertEqual(t.link_version(folder/'TogetherLink'), data['dll'])
            t.LINK_MANIFEST.clear()
            with self.assertRaises(t.Refused):
                t.link_version(folder/'TogetherLink')


if __name__ == '__main__':
    unittest.main()
