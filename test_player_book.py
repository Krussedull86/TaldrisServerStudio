import json
import tempfile
import time
import unittest
from pathlib import Path

import player_book as pb

STEAM = '76561198000000001'
G1, G2 = 'a' * 32, 'b' * 32
RCON = """Players on server:
[#] [IP Address]:[Port] [Ping] [GUID] [Name]
--------------------------------------------------
0   10.0.0.5:2304     31   AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA(OK) Survivor One
1   10.0.0.6:2304     47   bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb(?) Two (Lobby)
2   10.0.0.7:2304     0    -(?) Joining
(3 players in total)"""


class Book(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.book = pb.PlayerBook(self.home)

    def test_ids_from_a_steam_id(self):
        self.assertEqual(len(pb.guid(STEAM)), 32)
        self.assertEqual(len(pb.dayz_id(STEAM)), 44)
        self.assertTrue(pb.dayz_id(STEAM).endswith('='))
        kinds = [pb.kind_of(x) for x in (STEAM, G1, pb.dayz_id(STEAM), '8.8.8.8')]
        self.assertEqual(kinds, ['steam64', 'guid', 'dayz_id', 'ip'])
        for bad in ('hello', '::1', '7656119800000000'):
            with self.assertRaises(ValueError):
                pb.kind_of(bad)

    def test_rcon_list_is_read_and_joining_players_wait(self):
        rows = pb.parse_players(RCON)
        self.assertEqual([(r['slot'], r['guid'], r['name']) for r in rows], [(0, G1, 'Survivor One'), (1, G2, 'Two')])
        self.assertEqual(rows[1]['ip'], '10.0.0.6')

    def test_sessions_time_names_and_addresses(self):
        rows = pb.parse_players(RCON)
        self.assertEqual(self.book.record('s1', rows, now=1000), ([G1, G2], []))
        self.book.record('s1', rows, now=1060)
        renamed = [dict(rows[0], name='New Name', ip='10.0.0.9')]
        self.assertEqual(self.book.record('s1', renamed, now=1120), ([], [G2]))
        self.book.stopped('s1')
        one = self.book.detail(G1)
        self.assertEqual((one['seconds'], one['sessions_count'], one['name']), (120, 1, 'New Name'))
        self.assertEqual({n['name'] for n in one['names']}, {'Survivor One', 'New Name'})
        self.assertEqual({a['ip'] for a in one['addresses']}, {'10.0.0.5', '10.0.0.9'})
        self.assertEqual(self.book.detail(G2)['seconds'], 60)
        self.book.record('s1', rows[:1], now=5000)
        self.assertEqual(self.book.detail(G1)['sessions_count'], 2)

    def test_search_by_name_address_guid_and_steam_id(self):
        self.book.record('s1', pb.parse_players(RCON), now=1000)
        self.assertEqual([p['guid'] for p in self.book.search('survivor')], [G1])
        self.assertEqual([p['guid'] for p in self.book.search('10.0.0.6')], [G2])
        self.assertEqual([p['guid'] for p in self.book.search(G2.upper())], [G2])
        self.book.record('s1', [dict(slot=3, ip='10.0.0.5', ping=1, guid=pb.guid(STEAM), name='Alt')], now=1100)
        self.assertEqual([p['name'] for p in self.book.search(STEAM)], ['Alt'])
        self.assertIn(pb.guid(STEAM), [x['guid'] for x in self.book.detail(G1)['same_address']])
        self.assertTrue(all(p['online'] for p in self.book.search(STEAM)))

    def test_bans_add_remove_expire_and_no_duplicates(self):
        self.book.record('s1', pb.parse_players(RCON), now=time.time())
        first = self.book.add_ban(G1.upper(), 'Cheating', 0)
        self.assertEqual(self.book.bans()[0]['name'], 'Survivor One')
        with self.assertRaises(ValueError):
            self.book.add_ban(G1, 'again')
        self.book.add_ban('8.8.8.8', 'Spam', 1, ['s1'], now=time.time() - 120)
        self.assertTrue(self.book.search('survivor')[0]['banned'])
        self.assertTrue(self.book.expire())
        self.assertEqual([b['value'] for b in self.book.bans()], [G1])
        self.book.remove_ban(first)
        self.assertEqual(self.book.bans(), [])
        self.assertEqual(len(self.book.bans(include_removed=True)), 2)
        with self.assertRaises(ValueError):
            self.book.remove_ban(first)

    def test_import_battleye_and_dayz_lists(self):
        future = int(time.time()) + 7200
        text = f"""// comment
{G1} -1 Cheating in town
{G2} {future} Toxic
cccccccccccccccccccccccccccccccc 1000 Old ban
1.2.3.4 -1 Bot
{pb.dayz_id(STEAM)}
{STEAM} Alt account
not-an-id"""
        added, skipped = self.book.import_text(text)
        self.assertEqual((added, skipped), (5, 2))
        bans = {b['value']: b for b in self.book.bans()}
        self.assertEqual(bans[G1]['reason'], 'Cheating in town')
        self.assertIsNone(bans[G1]['expires'])
        self.assertAlmostEqual(bans[G2]['expires'], future, delta=120)
        self.assertEqual(bans[STEAM]['reason'], 'Alt account')
        self.assertEqual(self.book.import_text(f'{G1} -1 again'), (0, 1))

    def test_export_formats(self):
        self.book.add_ban(STEAM, 'Cheat')
        self.book.add_ban('1.2.3.4', 'Bot', 60)
        data = json.loads(self.book.export('json'))
        self.assertEqual(len(data['bans']), 2)
        battleye = self.book.export('battleye')
        self.assertIn(pb.guid(STEAM) + ' -1 Cheat', battleye)
        self.assertRegex(battleye, r'1\.2\.3\.4 \d{10} Bot')
        self.assertEqual(self.book.export('dayz'), pb.dayz_id(STEAM) + '\n')

    def test_files_keep_foreign_lines_and_drop_removed_bans(self):
        battleye, root = self.home / 'BattlEye', self.home / 'server'
        battleye.mkdir()
        root.mkdir()
        (battleye / 'bans.txt').write_text(f'{"d" * 32} -1 Banned in game\n')
        (root / 'ban.txt').write_text(
            '//Players added to the ban.txt cannot connect.\nOTHERIDxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx=\n'
        )
        steam = self.book.add_ban(STEAM, 'Cheat')
        self.book.add_ban('1.2.3.4', 'Only elsewhere', 0, ['other'])
        self.assertEqual(self.book.write_files('s1', battleye, root), dict(battleye=1, dayz=1))
        be = (battleye / 'bans.txt').read_text()
        self.assertIn('d' * 32 + ' -1 Banned in game', be)
        self.assertIn(pb.guid(STEAM) + ' -1 Cheat (ServerLab #', be)
        self.assertNotIn('1.2.3.4', be)
        self.assertIn(pb.dayz_id(STEAM), (root / 'ban.txt').read_text())
        self.assertTrue((battleye / 'bans.txt.before-serverlab').exists())
        self.book.remove_ban(steam)
        self.book.write_files('s1', battleye, root)
        self.assertNotIn(pb.guid(STEAM), (battleye / 'bans.txt').read_text())
        dayz = (root / 'ban.txt').read_text()
        self.assertNotIn(pb.dayz_id(STEAM), dayz)
        self.assertIn('OTHERID', dayz)
        self.assertIn('//Players added', dayz)

    def test_banned_players_online_are_found_by_guid_steam_or_address(self):
        rows = pb.parse_players(RCON) + [dict(slot=5, ip='10.0.0.8', ping=1, guid=pb.guid(STEAM), name='S')]
        self.book.record('s1', rows, now=time.time())
        self.book.add_ban(STEAM, 'Cheat')
        self.book.add_ban('10.0.0.6', 'Bot')
        self.assertEqual(sorted(self.book.to_kick('s1')), [(1, 'Bot'), (5, 'Cheat')])
        self.assertEqual(self.book.to_kick('s2'), [])

    def test_old_history_is_pruned_but_banned_players_stay(self):
        rows = pb.parse_players(RCON)
        self.book.record('s1', rows, now=1000)
        self.book.stopped('s1')
        self.book.add_ban(G1, 'Cheat')
        self.book.prune(now=1000 + 200 * 86400)
        self.assertEqual([p['guid'] for p in self.book.search('')], [G1])


if __name__ == '__main__':
    unittest.main()
