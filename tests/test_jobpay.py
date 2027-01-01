"""The Pay tab of the job search (jobsearch/pay.py, web/pay-math.js): the summary is read right from the state's raw
files, surveyed and advertised pay stay apart, and nothing but counts and pay leaves the archive."""

import gzip
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT

sys.path.insert(0, os.path.join(ROOT, 'hub'))
sys.path.insert(0, ROOT)
from outreach import Outreach

from jobsearch import cards, pay

EXAMPLE = os.path.join(ROOT, 'examples', 'job-search')
DEV = {'2512': 'Software developer'}
OLD = ['', '', 'medián', '1. decil', '1. kvartil', '3. kvartil', '9. decil']  # 2017-2024
NEW = ['', '', 'medián', 'meziroční \nindex', '1. decil', '1. kvartil', '3. kvartil', '9. decil']  # 2025 moved them


def xlsx(path, rows):
    """A workbook with one sheet the way the survey's files are built: shared strings, numbers as they are."""
    words = sorted({c for r in rows for c in r if isinstance(c, str) and c})

    def cell(x, y, v):
        where = f'{chr(65 + x)}{y + 1}'
        return f'<c r="{where}" t="s"><v>{words.index(v)}</v></c>' if isinstance(v, str) else f'<c r="{where}"><v>{v}</v></c>'

    sheet = ''.join(f'<row>{"".join(cell(x, y, v) for x, v in enumerate(r) if v != "")}</row>' for y, r in enumerate(rows))
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('xl/sharedStrings.xml', f'<sst {main}>{"".join(f"<si><t>{w}</t></si>" for w in words)}</sst>')
        z.writestr('xl/workbook.xml', f'<workbook {main} {rel}><sheets><sheet name="MZS-M8" r:id="r1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',
                   '<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {main}><sheetData>{sheet}</sheetData></worksheet>')


def ad(n, role='25120', region='132', town='1', low=80000, **more):
    address = {'kraj': region and {'id': f'Kraj/{region}'}, 'obec': {'id': f'Obec/{town}'}}
    where = {'pracoviste': [{'adresa': address, 'nazev': 'Secret Firm'}]}
    return {
        'id': n,
        'profeseCzIsco': {'id': f'CzIsco/{role}'},
        'mistoVykonuPrace': where,
        'mesicniMzdaOd': low,
        'typMzdy': {'id': 'TypMzdy/mesic'},
        'pocetHodinTydne': 40,
        'pocetMist': 2,
        'datumVlozeni': '2026-04-10T00:00:00.000Z',
        'zamestnavatel': {'nazev': 'Secret Firm'},
    } | more


def packed(path, rows):
    with gzip.open(path, 'wt', encoding='utf8') as f:
        json.dump(rows, f, ensure_ascii=False)


class Summary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = os.path.join(tmp.name, 'raw')
        for d in ('ispv', 'mpsv/full', 'mpsv/daily', 'mpsv/other'):
            os.makedirs(os.path.join(self.raw, d))
        xlsx(self.p('ispv/Mos_244_mzs.xlsx'), [OLD, ['2512 Vývojáři', 0.9, 80000.4, 40000, 60000, 110000, 140000]])
        devs = ['2512 Vývojáři', 25.5, 100000, 104.1, 50000, 70000, 140000, 180000]
        xlsx(self.p('ispv/CR_254_MZS.xlsx'), [NEW, [' 25121 Part of it', 9, 1, 1, 1, 1, 1, 1], devs])
        xlsx(self.p('ispv/CR_252_MZS.xlsx'), [NEW])  # half a year: not read
        with open(self.p('mpsv/other/rscp-2026-06-05.json'), 'w') as f:
            row = {'sfera': 'MZDOVA', 'czIsco': 'CzIsco/2512', 'kraj': 'Kraj/132', 'obdobi': '2025', 'pocetZamestnancuMzda': 0.9,
                   'medianMzda': 82901, 'diferenciaceD1M': 40230, 'diferenciaceQ1M': 59510,
                   'diferenciaceQ3M': 111073, 'diferenciaceD9M': 143386}
            json.dump({'polozky': [row, row | {'sfera': 'PLATOVA', 'medianMzda': 1}]}, f)
        # the town of ad 2 names no region: ad 1, in the same town, does
        packed(self.p('mpsv/full/volna-mista-2026-12-26.json.gz'), {'polozky': [
            ad(1), ad(2, region='', low=90000, modraKarta=True), ad(3, region='19', town='2', low=200), ad(4, role='52230'),
            ad(5, region='19', town='2', pocetHodinTydne=20), ad(6, region='', town='9')]})
        packed(self.p('mpsv/daily/volna-mista-prirustek-2026-02-01.json.gz'), [ad(0, datumVlozeni='2026-02-01')])
        packed(self.p('mpsv/daily/volna-mista-prirustek-2026-04-11.json.gz'), {'polozky': [ad(1), ad(2, region='')]})
        packed(self.p('mpsv/daily/volna-mista-prirustek-2026-05-02.json.gz'), [
            ad(1), ad(7, region='19', datumVlozeni='2026-05-02')])

    def p(self, rel):
        return os.path.join(self.raw, rel)

    def test_surveyed_pay_by_region_and_year_whatever_the_columns_order(self):
        rows = pay.build(self.raw, DEV)['survey']['rows']['2512']
        self.assertEqual(rows['132'], {'2024': [900, 40000, 60000, 80000, 110000, 140000],
                                       '2025': [900, 40230, 59510, 82901, 111073, 143386]})
        self.assertEqual(rows[pay.ALL], {'2025': [25500, 50000, 70000, 100000, 140000, 180000]})

    def test_the_newest_regional_file_wins_and_the_finer_headcount_stays(self):
        xlsx(self.p('ispv/Mos_254_mzs.xlsx'), [NEW, ['2512 Vývojáři', 0.888, 82901, 104.1, 40230, 59510, 111073, 143386]])

        def rows():
            return pay.build(self.raw, DEV)['survey']['rows']['2512']['132']['2025']

        self.assertEqual(rows(), [888, 40230, 59510, 82901, 111073, 143386])  # the same pay: not the 900 of the regional file
        with open(self.p('mpsv/other/rscp-2026-06-05.json')) as f:
            body = json.load(f)
        body['polozky'][0]['medianMzda'] = 84000
        with open(self.p('mpsv/other/rscp-2026-09-05.json'), 'w') as f:
            json.dump(body, f)
        self.assertEqual(rows(), [900, 40230, 59510, 84000, 111073, 143386])

    def test_advertised_pay_counts_every_ad_but_only_a_full_months_pay(self):
        ads = pay.build(self.raw, DEV)['ads']
        self.assertEqual((ads['day'], ads['total']), ('2026-12-25', 6))
        self.assertEqual(ads['rows']['2512'], [
            ['', 2, 80000, 0], ['132', 2, 80000, 0], ['132', 2, 90000, 1], ['19', 2, 0, 0], ['19', 2, 0, 0]])

    def test_an_ad_is_filed_once_and_the_thin_months_are_left_out(self):
        got = pay.build(self.raw, DEV)['filed']
        self.assertEqual((got['months'], got['last'], got['kept']), (['2026-04', '2026-05'], '2026-05-02', 2))
        self.assertEqual(got['rows']['2512'], {pay.ALL: [2, 1], '132': [2, 0], '19': [0, 1]})

    def test_a_table_that_declares_entities_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'entity'):
            pay.xml_tree(b'<!DOCTYPE t [<!ENTITY a "aaaa">]><t>&a;</t>')

    def test_no_name_leaves_the_archive(self):
        self.assertNotIn('Secret', json.dumps(pay.build(self.raw, DEV)))

    def test_an_empty_archive_is_an_error_never_a_page_of_zeros(self):
        os.rename(self.p('ispv'), self.p('gone'))
        os.rename(self.p('mpsv/other'), self.p('gone2'))
        with self.assertRaises(RuntimeError):
            pay.build(self.raw, DEV)

    def test_a_cut_off_file_raises(self):
        with gzip.open(self.p('mpsv/full/volna-mista-2026-12-26.json.gz'), 'wt') as f:
            f.write('{"polozky": [{"id": 1}, {"id": ')
        with self.assertRaises(ValueError):
            pay.build(self.raw, DEV)

    def test_writes_into_the_data_folder_and_never_into_this_repo(self):
        home = os.path.join(os.path.dirname(self.raw), 'search')
        os.makedirs(home)
        with open(os.path.join(home, 'profile.toml'), 'w') as f:
            f.write('[market]\nroles = { 2512 = "Dev" }\n')
        with mock.patch.dict(os.environ, {'JOB_MARKET_DATA': os.path.dirname(self.raw)}):
            self.assertEqual(pay.write(home), '')
            self.assertIn('inside the code repo', pay.write(EXAMPLE))
        self.assertEqual(pay.load(home)['roles'], [['2512', 'Dev']])
        self.assertEqual(os.listdir(os.path.join(home, 'market')), ['summary.json'])


class View(unittest.TestCase):
    def test_a_stated_monthly_pay_and_nothing_else(self):
        for text, want in {
            '55 000 Kč': (55000, 55000), '80-100 tis. Kč': (80000, 100000), '70 000 \u2013 90 000 Kč': (70000, 90000),
            '45 tis. Kč + bonus': (45000, 45000),
            '55 000 - 65 000 Kč': (55000, 65000), '55 000 Kč - 65 000 Kč': (55000, 65000),
            '55 tis. - 65 tis. Kč': (55000, 65000),
            '55000 Kč': (55000, 55000), '80000-100000 Kč': (80000, 100000), '55 000 až 65 000 Kč': (55000, 65000),
            'od 55 000 do 65 000 Kč': (55000, 65000), '55 až 65 tis. Kč': (55000, 65000), '55 000 Kč do 14 dnů': (55000, 55000),
            'až 65 000 Kč': None, 'do 65 000 Kč': None,  # the most it pays says nothing about the least
            'nad 200 000 Kč': None, '9\u201312 mil. Kč/měs (asi chyba)': None,
            '60\u2013100 tis. (za hodinu)': None, '6 000 Kč/MD': None, '': None,
            '480 000 Kč ročně': None, '900 000 CZK per year': None,
            'náborový příspěvek 50 000 Kč': None, '50 000 Kč bonus': None,
        }.items():
            with self.subTest(text):
                self.assertEqual(pay.monthly(text), want)

    def test_a_pick_that_states_its_pay_is_read_with_it(self):
        """These lines were dropped whole: the pay stands between the place and the dash."""
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'scout'))
            with open(os.path.join(tmp, 'scout', 'found.md'), 'w') as f:
                f.write('## 2026-12-02\n\n- 4/5 Acme: Assistant (Ostrava | 2 weeks) 55 000 Kč - Fits https://jobs.example/1\n'
                        '- 4/5 Beta: Engineer (Node/React) - Remote (Praha | remote filter)  - Fits https://jobs.example/2\n'
                        '- 5/5 Webtrh poptávka: App (CZ) 90 000 Kč - Project https://jobs.example/3\n')
            picks = cards.Cards(tmp).scout()
        self.assertEqual([(x['title'], x['pay'], x['why'][:6]) for x in picks], [
            ('Assistant', '55 000 Kč', 'Fits'), ('Engineer', '', 'Remote'), ('App', '90 000 Kč', 'Projec')])
        got = pay.finds(picks, {'https://jobs.example/1': {'state': 'closed'}})
        self.assertEqual(got['of'], 2)
        self.assertEqual([(x['company'], x['from'], x['state']) for x in got['rows']], [('Acme', 55000, 'closed')])

    def test_a_pay_range_with_a_spaced_hyphen_is_read_whole(self):
        lines = {
            '(Ostrava) 55 000 - 65 000 Kč - Fits': ('55 000 - 65 000 Kč', 'Fits'),
            '(Ostrava) 55 000 Kč - 65 000 Kč - Fits - well': ('55 000 Kč - 65 000 Kč', 'Fits - well'),
            '(Ostrava) 55 000 Kč - 3 days at home': ('55 000 Kč', '3 days at home'),
            '(Ostrava) 50k - Fits': ('50k', 'Fits'),
            '(Ostrava) 80000-100000 Kč - Fits': ('80000-100000 Kč', 'Fits'),
            '(m/f) Senior (Ostrava) - Fits': ('', 'Fits'),
            '(m/f) Java 21 (Ostrava) 55 000 Kč - Fits': ('55 000 Kč', 'Fits'),
            '(Ostrava) - 45 tis. Kč + bonus': ('', '45 tis. Kč + bonus'),
        }
        for line, want in lines.items():
            with self.subTest(line), mock.patch.object(cards.Cards, 'read', return_value=f'- 4/5 Acme: Assistant {line}'):
                self.assertEqual([(x['pay'], x['why']) for x in cards.Cards('.').scout()], [want])

    def test_an_opening_is_compared_only_when_its_title_names_one_job(self):
        for title, want in {
            'Senior Software Engineer': '2512', 'Full-stack developer (React)': '2512', 'Front-end developer': '2513',
            'Asistent/ka vedení společnosti': '3343', 'Finanční analytik': '2413', 'IT Support Specialist': '3512',
            'Junior Project Manager': '', 'AI & Automatizace Specialista': '', 'Full-stack web developer': '',
            'Head of software developers': '', 'Software Engineering Manager': '',
        }.items():
            with self.subTest(title):
                self.assertEqual(pay.role_named(title), want)

    def test_an_opening_is_compared_in_its_own_region(self):
        for where, want in {'Ostrava-Zábřeh': '132', 'Praha, Česko | hybrid': '19', 'Ostrava / Praha': pay.ALL,
                            'Remote': pay.ALL}.items():
            with self.subTest(where):
                self.assertEqual(pay.region_named(where), want)

    def test_the_finds_say_how_fresh_they_are(self):
        old = {'company': 'Acme', 'title': 'Assistant', 'url': 'u', 'date': '2026-12-02', 'pay': '', 'why': '', 'where': ''}
        self.assertEqual(pay.finds([old, old | {'url': 'v', 'date': '2026-12-09'}], {})['last'], '2026-12-09')

    def test_a_remark_about_money_is_not_the_ads_pay(self):
        pick = {'company': 'Acme', 'title': 'Assistant', 'url': 'u', 'date': '2026-12-02', 'pay': '', 'where': ''}
        for why, want in {'under your 80 000 Kč floor': None, 'good team': None,
                          '55 000 Kč': 55000,
                          '45 tis. Kč + bonus až 20 tis. za projekt; near you': 45000, 'pay 55 000 Kč a month; near you': 55000,
                          'plat 55 000 Kč hrubého, blízko': 55000}.items():
            with self.subTest(why):
                rows = pay.finds([pick | {'why': why}], {})['rows']
                self.assertEqual(rows[0]['from'] if rows else None, want)

    def test_labs_names_the_survey_the_people_and_what_the_ads_median_covers(self):
        summary = {
            'roles': [['2512', 'Dev']], 'regions': {pay.ALL: ['Whole country', '']},
            'survey': {'year': '2025', 'rows': {'2512': {pay.ALL: {'2025': [25500, 1, 2, 100000, 4, 5]}}}},
            'ads': {'day': '2026-12-25', 'rows': {'2512': [[pay.ALL, 1, 50000, 0]] * 10 + [[pay.ALL, 1, 0, 0]] * 5}},
        }
        with mock.patch.object(pay, 'load', return_value=summary):
            sub = pay.labs(EXAMPLE)['items'][0]['sub']
        self.assertIn('state pay survey (ISPV) 2025, Whole country: half earn over 100,000 Kč a month, about 25,500 people', sub)
        self.assertIn('15 vacancies at the labour office on 2026-12-25; '
                      'of the 10 that state a full-time monthly pay, half offer', sub)

    def test_the_ask_is_for_him_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, 'profile.toml'), 'w') as f:
                f.write('[market]\nregion = "132"\nask = { 2512 = 100000 }\n')
            o = Outreach(tmp, tmp).use_job_search(tmp)
            self.assertEqual(o.pay(him=True)['ask'], {'2512': 100000})
            self.assertEqual(o.pay()['ask'], {})
            self.assertIsNone(o.pay()['summary'])

    def test_a_broken_summary_is_no_summary(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch('sys.stderr', io.StringIO()) as err:
            os.makedirs(os.path.join(tmp, 'market'))
            with open(os.path.join(tmp, pay.OUT), 'w') as f:
                f.write('{"made": ')
            self.assertIsNone(pay.load(tmp))
            self.assertIn('not read', err.getvalue())

    def test_labs_names_both_kinds_of_pay(self):
        got = Outreach(EXAMPLE, EXAMPLE).use_job_search(EXAMPLE).pay_rows()
        dev = next(x['sub'] for x in got['items'] if x['title'] == 'Software developer')
        self.assertRegex(dev, r'state pay survey \(ISPV\) 20\d\d, Moravia-Silesia: half earn over [\d,]+ Kč .*Whole country'
                              r'.* vacancies at the labour office on 20\d\d-.*half offer at least')
        self.assertEqual(Outreach(EXAMPLE, EXAMPLE).pay_rows()['items'], [])


MATH = os.path.join(ROOT, 'web', 'pay-math.js')


class Page(unittest.TestCase):
    JS = '''const { against, earnLess, linePath, steps } = await import(process.argv[1]);
const row = [900, 40000, 60000, 80000, 110000, 140000];
console.log(JSON.stringify({ less: [30000, 40000, 50000, 80000, 110000, 150000].map((x) => earnLess(row, x).words),
  steps: steps([['132', 1, 25000, 0], ['19', 1, 29999, 0], ['19', 1, 300000, 0], ['19', 1, 0, 0]], '132')
    .filter((x) => x.all), low: steps([['132', 1, 16000, 0]], '132')[0],
  line: linePath([[0, 5], [1, 6], null, [3, 7], null, [5, 8], [6, 9]]),
  against: [[80000, 100000], [20000, 40000], [50000, 70000]].map(([a, b]) => against(a, b, 60000)) }));'''

    def test_where_a_pay_sits_and_the_steps_of_the_ads(self):
        out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', self.JS, MATH],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertEqual(got['less'], ['Fewer than 10 of 100', 'About 10 of 100', 'About 18 of 100', 'About 50 of 100',
                                       'About 75 of 100', 'More than 90 of 100'])
        self.assertEqual([(x['from'], x['all'], x['here'], x['last']) for x in got['steps']], [
            (20000, 2, 1, False), (140000, 1, 0, True)])
        self.assertEqual([(x['words'], x['tick']) for x in got['steps']], [
            ('Under 30,000 Kč', '<30k'), ('140,000 Kč or more', '140k+')])
        self.assertEqual((got['low']['words'], got['low']['all']), ('Under 30,000 Kč', 1))  # 16,000 Kč is not "20,000 to 29,999"
        self.assertEqual(got['line'], 'M0 5L1 6M3 7h0M5 8L6 9')  # a year without a figure breaks the line
        self.assertEqual(got['against'], ['Above the middle', 'Below the middle', 'Around the middle'])


if __name__ == '__main__':
    unittest.main()
