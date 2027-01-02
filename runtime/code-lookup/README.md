# Code lookup

One read-only service that answers symbol questions about `8iops/agent-gitops` and `re8ch/service-backend`
for every agent, in place of a language server per agent. It reads the public default branches, checks every
10 minutes, and each answer names the commit it came from. It does not see uncommitted work and runs no
builds or tests.

`server.py` exposes three operations: `find-symbol`, `find-references` and `list-symbols`. Each request needs
a Catalog invocation token whose signature, audience, owner, tool, binding, organization and scope match
`CODE_LOOKUP_AUTHORITY`. The language servers run behind [Serena](https://github.com/oraios/serena) on
loopback with `fixed_tools` set to the three matching tools. The service does not start answering if Serena
offers anything else.

Check it in the image, the way the workflow does:

    docker build -t code-lookup runtime/code-lookup
    docker run --rm --read-only --tmpfs /tmp:mode=1777 --tmpfs /data:mode=1777,exec --cap-drop ALL --entrypoint sh \
      -v "$PWD/runtime/code-lookup:/work:ro" -w /work code-lookup -c 'pip install -q --target /tmp/p pytest==8.4.2 &&
      PYTHONPATH=/tmp/p python -m pytest -q -p no:cacheprovider --basetemp /data/check check_server.py'

`revision.py` prints the document for the Catalog publisher.
