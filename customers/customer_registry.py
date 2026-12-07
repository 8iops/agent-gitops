"""Disclosure consent and separately reviewed collection activation."""
import json
from pathlib import Path
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parent

def validate(value):
    Draft202012Validator(json.loads((ROOT/'schema.json').read_text())).validate(value)
    if len({c['id'] for c in value['customers']})!=len(value['customers']):raise ValueError('duplicate customer')
    return value

def load():return validate(json.loads((ROOT/'customers.json').read_text()))

def targets(value):
    return [{'id':c['id'],'environment':c['reporting']['environment']} for c in validate(value)['customers'] if c['reporting']['enabled'] and c['reporting']['collectionEnabled']]
