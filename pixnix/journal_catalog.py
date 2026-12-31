"""Offline, exact-name reference snapshot. Reporting year is independent of paper year.

Journal artwork is generated separately in the browser, not fetched from publishers.
"""
import unicodedata

OPG = 'https://opg.optica.org/library/docs/catalog.pdf'
APS = 'https://journals.aps.org/metrics'


def key(name):
    return ' '.join(unicodedata.normalize('NFKC', name).casefold().split())


# (journal, two-year JIF, published by Optica Publishing Group)
_OPG = [
    ('Advances in Optics and Photonics', '30.1'),
    ('Applied Optics', '1.7'),
    ('Applied Spectroscopy', '2.2'),
    ('Biomedical Optics Express', '3.2'),
    ('Chinese Optics Letters', '2.5'),
    ('Current Optics and Photonics', '0.8'),
    ('Journal of Lightwave Technology', '5.2'),
    ('Journal of Near Infrared Spectroscopy', '1.8'),
    ('Journal of Optical Communications and Networking', '5.1'),
    ('Journal of Optical Technology', '0.4'),
    ('Journal of the Optical Society of America A', '1.5'),
    ('Journal of the Optical Society of America B', '1.9'),
    ('Optica', '8.8'),
    ('Optica Quantum', '5.1'),
    ('Optical Materials Express', '2.6'),
    ('Optics Continuum', '1.5'),
    ('Optics Express', '3.4'),
    ('Optics Letters', '3.3'),
    ('Photonics Research', '7.1'),
]


def _entry(name, factor, source):
    return {'name': name, 'factor': factor, 'year': '2025' if factor else '', 'source': source}


_ENTRIES = [
    *[_entry(name, factor, OPG+'#page=5') for name, factor in _OPG],
    _entry('Nature Photonics', '38.1', 'https://www.nature.com/nphoton/journal-impact'),
    _entry('Nature', '56.1', 'https://www.nature.com/nature/journal-impact'),
    _entry('Nature Communications', '18.1', 'https://www.nature.com/ncomms/journal-impact'),
    _entry('Communications Physics', '5.5', 'https://www.nature.com/commsphys/journal-impact'),
    _entry('Light: Science & Applications', '24.0', 'https://www.nature.com/lsa/journal-information'),
    _entry('Physical Review Letters', '9.4', APS),
    _entry('Physical Review Applied', '4.4', APS),
    _entry('APL Photonics', '5.7', 'https://pubs.aip.org/aip/app/pages/about'),
    _entry('IEEE Journal of Selected Topics in Quantum Electronics', '4.5',
           'https://open.ieee.org/wp-content/uploads/IEEE-Title-List-December-2026.xlsx'),
]
CATALOG = {key(entry['name']): entry for entry in _ENTRIES}
