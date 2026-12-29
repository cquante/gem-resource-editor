# SPDX-License-Identifier: GPL-2.0-or-later
"""Every text of the user interface has an English version with the same placeholders."""
import ast
import re
import unittest

import common
from lang_en import EN


def keys():
    for path in sorted((common.ROOT / 'src').glob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('tr', 'N_')
                    and node.args and isinstance(node.args[0], ast.Constant)):
                yield path.name, node.args[0].value


class Translation(unittest.TestCase):
    def test_complete(self):
        missing = sorted({(f, k) for f, k in keys() if k not in EN})
        self.assertEqual(missing, [], '\n' + '\n'.join(map(repr, missing)))

    def test_placeholders(self):
        for _, k in keys():
            if k in EN:
                self.assertEqual(set(re.findall(r'\{\w+\}', k)), set(re.findall(r'\{\w+\}', EN[k])), k)


if __name__ == '__main__':
    unittest.main()
