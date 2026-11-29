import glob
import os
import re

total = 0
for f in sorted(glob.glob('e:/cidan/cidan/test/*test.dart')):
    with open(f, 'r', encoding='utf-8') as fp:
        content = fp.read()
    tests = re.findall(r'(?:testWidgets|test)\s*\(\s*[\'"]([^\'"]+)[\'"]', content)
    fname = os.path.basename(f)
    print(f"{fname:35}: {len(tests)} tests")
    for t in tests:
        print(f"   - {t}")
    total += len(tests)
print(f"\nExact total test cases declared: {total}")
