"""Run with operator-supplied authenticated AgentTown session adapters."""
import argparse
import importlib
import json

from product.tool_handoff import handoff


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('adapter', help='Trusted local module exposing sessions()')
    args = parser.parse_args()
    try:
        with importlib.import_module(args.adapter).sessions() as bindings:
            report = handoff(*bindings)
    except Exception:
        parser.exit(1, 'Tool handoff failed. Check private operator evidence and cleanup.\n')
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
