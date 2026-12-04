"""Download names, the same rule as brand.js fileName: pegao-<slug of the title, max 40>-<id>[-<suffix>].<ext>.

The slug is lower-case ASCII with accents folded; runs of anything else become one dash. No usable title leaves pegao-<id>.<ext>.
tests/fixtures/download-names.json holds the sample cases both implementations are tested with."""
import re
import unicodedata

BRAND = 'pegao'


def slug(title):
    folded = re.sub('[̀-ͯ]', '', unicodedata.normalize('NFD', str(title or ''))).lower()
    return re.sub('[^a-z0-9]+', '-', folded).strip('-')[:40].rstrip('-')


def download_name(title, id, ext, suffix=None):
    return '-'.join(p for p in (BRAND, slug(title), id, suffix) if p) + '.' + ext
