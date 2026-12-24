"""Dates, times, numbers and money have one source: shared.js. Every page writes them through it, so the same
moment or cost reads the same everywhere, in the hub's language and time zone (2026-12-01: Decisions wrote clock
times in the browser's language, Machines its ends-at in the browser's zone, Power Czech dates in the English look,
and one cost read 50¢ on AI jobs but $0.50 on Usage)."""
import json
import re
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / 'web'
# Formatting a date or number by hand: the browser's own language or zone leaks in, or a page grows its own style.
BY_HAND = re.compile(r'\bIntl\.(DateTimeFormat|NumberFormat)\b|\.toLocale(Date|Time)?String\(')


def by_hand(src):
    """The lines of a script that format a date or number themselves."""
    return [line.strip() for line in src.splitlines() if BY_HAND.search(line) and not line.lstrip().startswith('//')]


class Scripts(HTMLParser):
    """The text of a page's inline scripts (an HTML parser, so any spelling of the tag counts)."""

    def __init__(self):
        super().__init__()
        self.inside, self.text = False, []

    def handle_starttag(self, tag, attrs):
        self.inside = tag == 'script'

    def handle_endtag(self, tag):
        self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.text.append(data)


def scripts_in(html):
    parser = Scripts()
    parser.feed(html)
    return '\n'.join(parser.text)


class OneSource(unittest.TestCase):
    def test_only_shared_formats_dates_and_numbers(self):
        found = {p.name: by_hand(p.read_text()) for p in sorted(WEB.glob('*.js')) if p.name != 'shared.js'}
        inline = {p.name: by_hand(scripts_in(p.read_text())) for p in sorted(WEB.glob('*.html'))}
        self.assertEqual({k: v for k, v in {**found, **inline}.items() if v}, {},
                         'format dates, times, numbers and money with shared.js (clock, dayMonth, date, num, usd …)')

    def test_the_rule_sees_each_way_of_formatting_by_hand(self):
        """A canary for the rule above: each spelling it must catch, and what it must leave alone."""
        for bad in ["new Intl.DateTimeFormat('en-GB', {})", "new Intl.NumberFormat('en-US')", 'd.toLocaleDateString()',
                    "d.toLocaleTimeString([], {})", 'v.toLocaleString("en")']:
            self.assertTrue(by_hand(bad), bad)
        self.assertTrue(by_hand(scripts_in('<SCRIPT type="x">d.toLocaleString()</SCRIPT >')))
        for fine in ["new Intl.PluralRules('cs')", '// once used d.toLocaleString()', 'clock(t)']:
            self.assertFalse(by_hand(fine), fine)


class Formats(unittest.TestCase):
    def run_js(self, calls):
        """Each call (a JS expression over the shared module `f`); the hub's zone is Prague. The window still says
        Czech, as a browser that switched before the switch was removed (2026-12-13): the hub reads English anyway."""
        js = r"""
const [shared, calls] = process.argv.slice(1);
global.window = { BEACON: { timezone: 'Europe/Prague' }, hubLocale: 'cs-CZ' };  // a browser left with Czech stored
global.document = { documentElement: {}, querySelector: () => null, getElementById: () => null };
global.addEventListener = () => {}; global.requestAnimationFrame = () => 0; global.MutationObserver = class { observe() {} };
const f = await import('file://' + shared);
console.log(JSON.stringify(JSON.parse(calls).map((c) => String(eval(c)))));
"""
        out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', js, str(WEB / 'shared.js'),
                              json.dumps(calls)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_a_moment_reads_in_the_hubs_zone(self):
        t = 1764600000  # 2025-12-01 14:40 UTC = 15:40 in Prague, a Monday
        en = self.run_js([f'f.clock({t})', f'f.dayName({t})', f'f.dayLong({t})', f'f.isoDay({t})',
                                "f.dayName('2025-12-01')", "f.date('2025-12-01', { day: 'numeric', month: 'short' })"])
        self.assertEqual(en, ['15:40', 'Mon', 'Mon 1 Dec', '2025-12-01', 'Mon', '1 Dec'])

    def test_a_day_late_at_night_stays_that_day(self):
        """23:30 in Prague is the next day in UTC-less browsers' eyes only if the zone leaks: it must stay the 1st."""
        t = 1764628200  # 2025-12-01 22:30 UTC = 23:30 Prague
        self.assertEqual(self.run_js([f'f.isoDay({t})', f'f.clock({t})']), ['2025-12-01', '23:30'])

    def test_the_year_shows_only_when_it_is_not_this_one(self):
        out = self.run_js(["f.dayMonth(f.pragueToday())", "f.dayMonth('2019-03-04')"])
        self.assertNotRegex(out[0], r'\d{4}')
        self.assertEqual(out[1], '4 Mar 2019')
        self.assertEqual(self.run_js(["f.dayShort('2019-03-04')"]), ['4 Mar'])  # axis labels never grow a year

    def test_a_value_that_is_not_a_date_shows_as_written(self):
        """A stray '2 weeks ago' in a data file must not throw and blank the whole page."""
        self.assertEqual(self.run_js(["f.dayMonth('2 weeks ago')", "f.clock(NaN)"]), ['2 weeks ago', 'NaN'])

    def test_money_reads_one_way_everywhere(self):
        calls = ['f.usd(0)', 'f.usd(0.001)', 'f.usd(0.5)', 'f.usd(9.994)', 'f.usd(9.996)', 'f.usd(57.8)', 'f.usd(1234.4)']
        want = ['$0', '<$0.01', '$0.50', '$9.99', '$10', '$58', '$1,234']
        self.assertEqual(self.run_js(calls), want)

    def test_numbers_read_one_way_everywhere(self):
        self.assertEqual(self.run_js(['f.num(1234.4)', 'f.num(1.25, 1)', 'f.num(2, 1, 0)']), ['1,234', '1.3', '2'])


if __name__ == '__main__':
    unittest.main()
