import sys
sys.path.insert(0, 'E:/virtusa-agent')
from cidan.services.rule_ir_service import extract_rules_from_existing_content

print("--- TESTING DOCUMENT EXTRACTION ---")

# 1. JSON
json_text = '{"rule_id": "JSON-001", "rule_name": "JSON AML Limit", "category": "AML"}'
r_json = extract_rules_from_existing_content(json_text, 'rule.json', 'json')
print(f"JSON: {len(r_json)} rules -> {[r.rule_name for r in r_json]}")

# 2. YAML
yaml_text = """
rule_id: YAML-001
rule_name: YAML PEP Rule
category: KYC
condition_tree:
  operator: AND
  conditions:
    - field: is_pep
      operator: eq
      value: true
"""
r_yaml = extract_rules_from_existing_content(yaml_text, 'rule.yaml', 'yaml')
print(f"YAML: {len(r_yaml)} rules -> {[r.rule_name for r in r_yaml]}")

# 3. XML
xml_text = '<rule id="XML-001"><name>XML Credit Rule</name><category>LENDING</category><conditions><condition field="cibil" operator="lt" value="650"/></conditions></rule>'
r_xml = extract_rules_from_existing_content(xml_text, 'rule.xml', 'xml')
print(f"XML: {len(r_xml)} rules -> {[r.rule_name for r in r_xml]}")

# 4. Unsupported format
try:
    r_unsupp = extract_rules_from_existing_content("MZ90000binarycontenthere", "prog.exe", "exe")
    print(f"EXE (unsupported): {len(r_unsupp)} rules -> {[r.rule_name for r in r_unsupp]}")
except Exception as e:
    print(f"EXE rejected with error: {e}")
