import unittest
from unittest import mock

import dzsa_check
import public_ip


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class PublicIpTest(unittest.TestCase):
    def setUp(self):
        public_ip.forget()
        self.clock = Clock()

    def test_both_services_agree(self):
        self.assertEqual(public_ip.detect(lambda url: '8.8.4.4', self.clock), ('8.8.4.4', ''))

    def test_one_service_down_is_enough(self):
        def fetch(url):
            if 'ipify' in url:
                raise OSError('down')
            return '8.8.4.4'

        self.assertEqual(public_ip.detect(fetch, self.clock)[0], '8.8.4.4')

    def test_all_down_says_what_to_do(self):
        def fetch(url):
            raise OSError('down')

        with self.assertRaisesRegex(ValueError, 'enter the address'):
            public_ip.detect(fetch, self.clock)

    def test_different_answers_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'VPN'):
            public_ip.detect(lambda url: '8.8.4.4' if 'ipify' in url else '1.1.1.1', self.clock)

    def test_private_answer_is_not_accepted(self):
        with mock.patch('urllib.request.urlopen') as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'192.168.10.70\n'
            with self.assertRaises(ValueError):
                public_ip.ask('https://api.ipify.org')

    def test_cached_then_change_is_reported(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return '8.8.4.4' if len(calls) <= 2 else '9.9.9.9'

        public_ip.detect(fetch, self.clock)
        self.clock.t += 60
        self.assertEqual(public_ip.detect(fetch, self.clock), ('8.8.4.4', ''))
        self.assertEqual(len(calls), 2)
        self.clock.t += public_ip.KEEP
        self.assertEqual(public_ip.detect(fetch, self.clock), ('9.9.9.9', '8.8.4.4'))


class DzsaAddressTest(unittest.TestCase):
    def setUp(self):
        public_ip.forget()

    def test_entered_address_wins_and_nothing_is_asked(self):
        with mock.patch('public_ip.detect') as detect:
            self.assertEqual(dzsa_check.address({'dzsa_public_ip': '8.8.8.8'}), '8.8.8.8')
            detect.assert_not_called()

    def test_empty_field_detects_and_logs_a_change(self):
        lines = []
        with mock.patch('public_ip.detect', return_value=('9.9.9.9', '8.8.4.4')):
            self.assertEqual(dzsa_check.address({'dzsa_public_ip': ''}, lines.append), '9.9.9.9')
        self.assertIn('changed from 8.8.4.4 to 9.9.9.9', lines[0])

    def test_empty_field_no_longer_blocks_the_check(self):
        engine = mock.Mock()
        checks = dzsa_check.LauncherChecks(engine)
        p = dict(id='a', name='A', dzsa_public_ip='', root='.', config='missing.cfg')
        record = dict(pid=1, started_wall=1)
        checks.update(p, True, record, dict(responding=True, checked=2))
        self.assertNotEqual(checks.status('a')['state'], 'configure')


if __name__ == '__main__':
    unittest.main()
