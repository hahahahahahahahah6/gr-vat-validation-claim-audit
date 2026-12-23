import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from gr_vat_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('Greek VAT', 'Greece VAT', 'Hellenic VAT', 'gr.vat', 'FPA', 'AFM number'):
            with self.subTest(subject=subject):
                self.assertEqual(claims('We validate ' + subject), (True, False))
                self.assertEqual(claims(subject + ' is verified'), (True, False))
                self.assertEqual(claims('We do not check ' + subject), (False, True))
        for text in ('We validate VAT number', 'We check VAT'):
            self.assertEqual(claims(text), (False, False))
        self.assertEqual(claims(prose('```python\nvalidate Greek VAT\n```\n~~~\ncheck AFM\n~~~')), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.gr.vat\nstdnum.gr.vat.validate(x)', 'import stdnum.gr.vat as c\nc.is_valid(x)', 'from stdnum.gr import vat as c\nc.validate(x)', 'from stdnum.gr.vat import validate as v\nv(x)', 'validate_greek_vat(x)', 'is_valid_gr_vat(x)', 'check_afm(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.gr.vat import validate as v\nv = other\nv(x)', 'from stdnum.gr import vat as c\nc = other\nc.validate(x)', 'validate_greek_vat = other\nvalidate_greek_vat(x)', 'broken !'):
            self.assertFalse(evidence(source), source)
        for module in ('stdnum.gr.amka', 'stdnum.gb.vat', 'stdnum.fr.tva', 'stdnum.ch.vat', 'stdnum.vatin'):
            package, name = module.rsplit('.', 1)
            for source in ('import %s\n%s.validate(x)' % (module, module), 'import %s as c\nc.is_valid(x)' % module, 'from %s import validate as validate_greek_vat\nvalidate_greek_vat(x)' % module, 'from %s import %s as c\nc.validate(x)' % (package, name)):
                self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate Greek VAT.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.gr.vat import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'gr_vat_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-gr-vat-validation-claim-false'
            self.assertEqual(run().returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'README.md').write_text('It does not validate Greek VAT.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            (root / 'app.py').write_text('from stdnum.gr.vat import is_valid\nis_valid(x)\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-gr-vat-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'README.md').write_text('We check Greek VAT.\n')
            self.assertFalse(audit(root)['findings'])
            self.assertEqual(run('--bad').returncode, 2)
            self.assertEqual(subprocess.run(cmd[:-1] + [str(root / 'missing')], env=env, capture_output=True).returncode, 2)

    def test_self_audit_and_version(self):
        self.assertFalse(audit(ROOT)['findings'])
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-m', 'gr_vat_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))
        for args in (['audit', str(ROOT)], [str(ROOT)]):
            result = subprocess.run([sys.executable, '-m', 'gr_vat_validation_claim_audit'] + args, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_interface(self):
        import pkgutil
        import stdnum.gr
        from stdnum.gr import vat
        self.assertTrue({'amka', 'vat'}.issubset({m.name for m in pkgutil.iter_modules(stdnum.gr.__path__)}))
        for name in ('compact', 'calc_check_digit', 'validate', 'is_valid'):
            self.assertTrue(callable(getattr(vat, name)))
        for name in ('format', 'checksum', 'calc_check_digits', 'info', 'split', 'mask', 'get_type'):
            self.assertFalse(hasattr(vat, name), name)

    def test_valid_and_errors(self):
        from stdnum.gr import vat
        from stdnum.exceptions import InvalidFormat, InvalidLength, InvalidChecksum
        for value in ('094259216', 'EL094259216', 'GR094259216', 'el094259216', 'gr094259216', '94259216', 'EL94259216', '094/259:216', ' 094259216 ', '０９４２５９２１６'):
            with self.subTest(value=value):
                self.assertEqual(vat.validate(value), '094259216')
                self.assertTrue(vat.is_valid(value))
        self.assertEqual(vat.validate('000000000'), '000000000')
        cases = ((InvalidFormat, ('', ' ', '09425921A', 'ABC', 'ELEL094259216', '094_259216', '+094259216')), (InvalidLength, ('12345', '1234567890')), (InvalidChecksum, ('123456781', '094259217', '23456783', 'EL09425921')))
        for error, values in cases:
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(error):
                        vat.validate(value)
                    self.assertFalse(vat.is_valid(value))

    def test_helpers(self):
        from stdnum.gr import vat
        for value, expected in (('GR 23456783', '023456783'), ('EL 094259216 ', '094259216'), ('94259216', '094259216'), ('ELEL094259216', 'EL094259216'), ('ABCDEFGH', '0ABCDEFGH'), ('', ''), ('EL', ''), ('094_259216', '094_259216')):
            self.assertEqual(vat.compact(value), expected)
        for value, expected in (('09425921', '6'), ('', '0'), ('123456789', '2')):
            self.assertEqual(vat.calc_check_digit(value), expected)
        with self.assertRaises(ValueError):
            vat.calc_check_digit('abc')
